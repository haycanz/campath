"""Campath Automático: escolha a demo e o round; o programa cria e grava os campaths no HLAE."""
import ctypes
import itertools
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
import unicodedata
import webbrowser
from dataclasses import replace
from pathlib import Path
from tkinter import Menu, colorchooser, filedialog, messagebox, ttk

import customtkinter as ctk

import ajustes
import baixar
import camera
import demos
import filtros
import game
import graphics
import mapgeo
import miras
import mudanca
import povs
import preparo
import transicao
import video
from demo import ACTIONS, DEFUSE, GRENADE, PICKUP, PLANT, SCOPE, SPRAY, Demo
from paths import ROOT
from player import Player
from visual import (ACCENT, BG, BLUE, BLUE_HOVER, CARD, FIELD, FONT, LINE, MUTED, NAV, SELECT, SOFT, SOFT_HOVER, TEXT, TOP,
                    Backdrop, CardGrid, CrossIcon, GradientButton, Opening, Pad, Timeline, dress, silhouette, stamp)

OUT = ROOT / "campaths"
ICONS = "Segoe MDL2 Assets"  # fonte de ícones que vem no Windows 10 e 11
PERIODS = {"Todas": 0, "Hoje": 1, "7 dias": 7, "30 dias": 30}
ORDERS = {"Mais recentes": True, "Mais antigas": False}  # pela data do download; True: a mais nova primeiro
ALL_MAPS = "Todos os mapas"
ALL_TAGS = "Todos os filtros"
TRASH = "excluir"  # as demos com este filtro são as que o botão da aba Demos apaga
DEMO_PAGE = 24  # cards por vez
FAINT = "#4d5b69"  # opções que não dá para escolher agora
DIM = "#6e7882"  # o mesmo nas listas: TEXT a 40% sobre FIELD
ICON = Path(__file__).resolve().parent / "icone.ico"  # no .exe vai junto do código, em _internal
CONFIG = ROOT / "config.json"
BUILT_AIMS = tuple(game.AIMS)  # as que vêm com o programa
AIM_COLUMNS = 4
PLACE_HELP = {camera.ORBIT: "De onde a câmera começa a girar. ", camera.FLY: "De onde a câmera vem voando. ",
              camera.POV: "De onde a câmera filma antes de entrar nos olhos. ", camera.SHOULDER: "Em qual ombro ela fica. "}
WARN = "#ffb36b"
ALL = "Todos os jogadores"
SAME = "Igual ao geral"
WHOLE = "A jogada inteira"
NO_PLAY = "Escolha a jogada primeiro"
SKIP = "Não gravar esta kill"
WHO = {camera.KILLER: "quem matou", camera.VICTIMS: "quem morreu", camera.BOTH: "ambos"}  # nomes curtos
SLUGS = {GRENADE: "granada", PICKUP: "pegouC4", PLANT: "plantou", DEFUSE: "defusou", SPRAY: "spray", SCOPE: "scope"}
SHORT = {GRENADE: "granada", PICKUP: "pegou C4", PLANT: "plantou", DEFUSE: "defusou", SPRAY: "spray", SCOPE: "scope"}
FPS = ["30", "60", "120", "240", "300", "480", "600"]


def safe_name(text):
    text = unicodedata.normalize("NFKD", text)
    return re.sub(r"[^A-Za-z0-9_-]+", "", text) or "jogador"


def free_path(path):
    """Não sobrescreve vídeos já gravados: acrescenta (2), (3)..."""
    n, out = 2, path
    while out.exists():
        out = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return out


class App(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=BG)
        self.title("Campath Automático - CS2 + HLAE")
        self.iconbitmap(ICON)
        scale = ctk.ScalingTracker.get_window_scaling(self)
        self.geometry(f"1080x{max(640, min(810, int(self.winfo_screenheight() / scale) - 110))}")
        self.compact = False
        self.bind("<Configure>", self._fit_height)
        self.minsize(960, 640)
        self.demo = self.geo = self.game = None
        self.hlae = None       # HLAE.exe em uso; ver prepare
        self.highlights, self.shown, self.clips = [], [], []
        self.first_clips = []  # os clipes como foram criados, para voltar ao padrão
        self.kill_options = {}  # (round, steamid) -> {tick da kill: {opção: valor}}, só o que muda; ver camera.build
        self.kill_rows = []    # (tick da kill, texto do estilo, engrenagem) das kills na tela
        self.kill_win = None   # janelinha aberta pela engrenagem
        self.kills_key = ""
        self.last_kill = None  # (jogada, tick) da última kill mudada na engrenagem: o clipe dela toca primeiro
        self.changes = {}      # número do clipe -> [(clipe, ajustes, texto)] antes de cada pedido escrito, para desfazer
        self.tweaks = {}       # número do clipe -> ajustes em vigor
        self.track_win = None  # opções gerais do Corpo caindo
        self.gallery = None    # janela com a prévia de todos os estilos
        self.sides = [None, None]  # transição: transicao.Pick de saída e de entrada
        self.side_demos = [None, None]  # de qual demo é cada lado, mesmo antes de a jogada ser escolhida
        self.sessions = {}  # caminho -> estado das duas últimas demos abertas, para voltar sem ler de novo; ver switch_demo
        self.transition = None     # (transição, arquivos, sides) depois de criada
        self.busy = False
        self.worker = None  # a tarefa em segundo plano; ver run
        self.cancel = threading.Event()
        self.jobs = queue.Queue()
        self.cfg = self.load_config()
        self.page = "DEMOS"
        self.for_transition = False  # escolhendo a outra demo de uma transição
        self.other_demos = self.cfg["other_demos"]  # abertas de fora da pasta do CS2
        self.demo_files, self.demo_count, self.demo_limit = [], 0, DEMO_PAGE
        self.demo_error, self.finding, self.find_again = "", False, None
        self.matches = baixar.Saved()  # partidas que já vieram e a chave do histórico
        self.getter, self.get_text = None, ""  # o download das demos novas e o que ele está fazendo
        self.get_cancel = threading.Event()
        self.history_win = None  # janelinha da chave do histórico
        self.demo_pick, self.demo_reveal = None, False  # demo procurada por um fake POV, e se falta rolar até ela
        self.pov_files, self.pov_limit, self.pov_tag, self.pov_look = [], DEMO_PAGE, ALL_TAGS, 0
        self.demo_tags, self.pov_tags = filtros.Tags(self.cfg["demo_tags"]), filtros.Tags(self.cfg["pov_tags"])
        self.tag_win = None    # janelinha dos filtros de um card
        self.pov_demos = self.cfg["pov_demos"]  # vídeo de fake POV -> demo de onde saiu
        self.pov_kills = self.cfg["pov_kills"]  # vídeo de fake POV -> [[segundo, quem morreu]]
        self.pov_win, self.pov_volume = None, 1.0  # player dos fake POVs
        self.track = camera.Track(*self.cfg["track"])
        self.spots = self.cfg["spots"]  # lugar da câmera nos outros estilos
        self._style_tables()

        self.withdraw()  # só aparece com a demo carregada
        dress(self, back=False)  # cada página tem o seu degradê
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._header()
        body = Backdrop(self)
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_propagate(False)
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)
        page = Backdrop(self)
        page.pack_propagate(False)
        self._demos_page(page).pack(fill="both", expand=True, padx=16, pady=16)
        videos = Backdrop(self)
        videos.pack_propagate(False)
        self._povs_page(videos).pack(fill="both", expand=True, padx=16, pady=16)
        self.pages = {"DEMOS": page, "POVS": videos, "JOGADAS": body}
        self._rounds_card(body).grid(row=0, column=0, rowspan=2, sticky="nsew", padx=(16, 0), pady=(16, 12))
        self._kills_card(body).grid(row=2, column=0, sticky="ew", padx=(16, 0), pady=(0, 16))
        self._options_window()
        self._transition_window()
        self._style_card(body).grid(row=0, column=1, sticky="new", padx=16, pady=(16, 12))
        self._record_card(body).grid(row=1, column=1, rowspan=2, sticky="nsew", padx=16, pady=(0, 16))
        body.bind("<Configure>", lambda e: self.fit_side(body, e.width), add="+")
        self.fill_kills()
        self.status = ctk.StringVar(value="")
        bar = self.status_bar = ctk.CTkFrame(self, fg_color=NAV, corner_radius=0)
        text = ctk.CTkLabel(bar, textvariable=self.status, text_color=ACCENT, font=(FONT, 12), anchor="w", justify="left", height=18)
        text.pack(fill="x", padx=16, pady=6)
        bar.bind("<Configure>", lambda e: text.configure(
            wraplength=e.width / ctk.ScalingTracker.get_widget_scaling(self) - 40), add="+")
        self.status.trace_add("write", lambda *_: self.show_status())
        self.opening = Opening(self, ICON, self.close, self.prepare)
        self.opening.show()

        self.set_busy(False)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(100, self.poll)
        self.prepare()

    # ---- aparência -------------------------------------------------------
    def _style_tables(self):
        scale = ctk.ScalingTracker.get_window_scaling(self)
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT, borderwidth=0,
                     rowheight=int(28 * scale), font=(FONT, 10))
        st.configure("Treeview.Heading", background=FIELD, foreground=MUTED, relief="flat", borderwidth=0,
                     padding=6, font=(FONT, 9, "bold"))
        st.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", "#ffffff")])
        st.map("Treeview.Heading", background=[("active", LINE)])
        st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])  # sem borda

    def _card(self, parent, title):
        card = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=3)
        ctk.CTkLabel(card, text=title.upper(), text_color=TEXT, font=(FONT, 12, "bold"), height=20).pack(
            anchor="w", padx=14, pady=(10, 4))
        ctk.CTkFrame(card, fg_color=SOFT, height=1, corner_radius=0).pack(fill="x", padx=14, pady=(0, 8))
        return card

    def _label(self, parent, text):
        ctk.CTkLabel(parent, text=text, text_color=MUTED, font=(FONT, 12), height=18).pack(
            anchor="w", padx=14, pady=(6, 2))

    def _button(self, parent, text, command, main=False, **kw):
        if main:
            return GradientButton(parent, text, command, "GO" if main == "GO" else "PRIMARY", **kw)
        return ctk.CTkButton(parent, text=text, command=command, corner_radius=2, text_color=ACCENT, fg_color=SOFT,
                             hover_color=SOFT_HOVER, text_color_disabled="#56636f", font=(FONT, 13), **kw)

    def _menu(self, parent, values, value, command=None, **kw):
        m = ctk.CTkOptionMenu(parent, values=values, command=command, corner_radius=2, fg_color=FIELD,
                              button_color=FIELD, button_hover_color=LINE, text_color=TEXT, font=(FONT, 13),
                              dropdown_fg_color=FIELD, dropdown_hover_color=BLUE, dropdown_text_color=TEXT,
                              dropdown_font=(FONT, 12), **kw)
        m.set(value)
        return m

    @staticmethod
    def _fade(menu, i, value, off):
        """Apaga um item da lista. Sem usar state="disabled", em que o Windows desenha as letras com relevo."""
        menu.entryconfigure(i, foreground=DIM if off else TEXT, activeforeground=DIM if off else TEXT,
                            activebackground=FIELD if off else BLUE,
                            command=(lambda: None) if off else lambda: menu._button_callback(value))

    def _switch(self, parent, text, on):
        s = ctk.CTkSwitch(parent, text=text, text_color=TEXT, font=(FONT, 13), progress_color=BLUE, fg_color=LINE,
                          text_color_disabled=FAINT)
        if on:
            s.select()
        s.pack(anchor="w", padx=14, pady=4)
        return s

    def _table(self, parent, height, **cols):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(fill="both", expand=True, padx=14, pady=(0, 10))
        t = ttk.Treeview(box, columns=list(cols), show="headings", height=height, selectmode="browse")
        for key, (label, width) in cols.items():
            t.heading(key, text=label, anchor="w")
            t.column(key, width=width, minwidth=40, stretch=width > 150)
        scroll = ctk.CTkScrollbar(box, command=t.yview, button_color=LINE, button_hover_color=MUTED)
        t.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        t.pack(fill="both", expand=True)
        return t

    # ---- partes da janela --------------------------------------------------
    def _header(self):
        top = ctk.CTkFrame(self, fg_color=TOP, corner_radius=0, height=64)
        top.grid(row=0, column=0, sticky="ew")
        self.tabs_nav = {}  # nome -> (ícone, texto, linha de baixo)
        for name, icon, command in (
                ("DEMOS", "\ue7c3", lambda: self.show_page("DEMOS")),
                ("POVS", "\ue8b2", lambda: self.show_page("POVS")), ("JOGADAS", "\ue7fc", lambda: self.show_page("JOGADAS")),
                ("ESTILOS", "\ue714", self.show_gallery), ("TRANSIÇÃO", "\ue8ab", self.show_transition),
                ("GRÁFICOS", "\ue7f4", lambda: self.show_options("Gráficos")),
                ("MIRA", None, lambda: self.show_options("Mira")),
                ("KILLFEED", "\ue790", lambda: self.show_options("Killfeed")), ("OPÇÕES", "\ue713", self.show_options)):
            item = ctk.CTkFrame(top, fg_color="transparent", cursor="hand2")
            item.pack(side="left", padx=(2 if self.tabs_nav else 10, 2), fill="y")
            sign = ctk.CTkLabel(item, text=icon, font=(ICONS, 20), width=74, height=26) if icon else CrossIcon(item, 74, 26)
            sign.pack(pady=(9, 0))
            label = ctk.CTkLabel(item, text=name, font=(FONT, 11, "bold"), height=16)
            label.pack(pady=(1, 5))
            line = ctk.CTkFrame(item, fg_color=TOP, height=3, corner_radius=0, width=10)
            line.pack(fill="x", side="bottom")
            self.tabs_nav[name] = sign, label, line
            for w in (item, sign, label):
                w.bind("<Button-1>", lambda _, command=command: command())
                w.bind("<Enter>", lambda _, name=name: self.paint_tab(name, True))
                w.bind("<Leave>", lambda _, name=name: self.paint_tab(name))
        self.demo_label = ctk.CTkLabel(top, text="", text_color="#b8bcbf", font=(FONT, 12), justify="right")
        self.demo_label.pack(side="right", padx=(10, 16))

    def windows_open(self):
        """As abas do alto cujas janelas estão abertas agora."""
        shown = lambda name: (win := getattr(self, name, None)) and win.winfo_exists() and win.state() == "normal"
        if shown("gallery"):
            yield "ESTILOS"
        if shown("trans_win"):
            yield "TRANSIÇÃO"
        if shown("options"):
            tab = self.tabs.get().upper()
            yield tab if tab in self.tabs_nav else "OPÇÕES"

    def watch(self, win):
        """Acende e apaga a aba do alto junto com a janela dela."""
        for event in ("<Map>", "<Unmap>", "<Destroy>"):
            win.bind(event, lambda e: e.widget is win and self.jobs.put(self.paint_tabs), add="+")

    def paint_tabs(self):
        for name in self.tabs_nav:
            self.paint_tab(name)

    def paint_tab(self, name, over=False):
        off = name == "JOGADAS" and not self.demo  # só existe com uma demo aberta
        on = name in (self.page, *self.windows_open())
        color = "#70879a" if off else ACCENT if on else "#ffffff" if over else "#b8bcbf"
        sign, label, line = self.tabs_nav[name]
        sign.paint(color) if isinstance(sign, CrossIcon) else sign.configure(text_color=color)
        label.configure(text_color=color)
        line.configure(fg_color=BLUE if on else TOP)

    def show_status(self, on=True):
        """A linha de baixo só ocupa espaço quando tem o que dizer."""
        if on and self.status.get():
            self.status_bar.grid(row=2, column=0, sticky="ew")
        else:
            self.status_bar.grid_remove()

    def show_page(self, name):
        """Troca entre as abas que ocupam a janela principal: Demos, POVs e Jogadas."""
        if name == "JOGADAS":
            if not self.demo:
                self.status.set("Escolha uma demo primeiro.")
                return
            self.for_transition = False
        self.page = name
        if name != "DEMOS":
            self.demo_pick, self.demo_reveal = None, False
        for page, frame in self.pages.items():
            frame.grid(row=1, column=0, sticky="nsew") if page == name else frame.grid_remove()
        self.paint_tabs()
        self.show_status(name == "JOGADAS" or self.busy)
        if name == "DEMOS":
            self.find_demos()
        elif name == "POVS":
            self.find_povs()

    # ---- aba Demos -------------------------------------------------------
    def _demos_page(self, parent):
        card = self._card(parent, "Escolha a demo")
        card.clear = True  # direto sobre o degradê, sem painel
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(2, 6))
        for i in range(4):  # os filtros dividem a largura; os botões ficam no fim
            row.grid_columnconfigure(i, weight=1, uniform="filtro")
        self.demo_period = ctk.CTkSegmentedButton(
            row, values=list(PERIODS), corner_radius=2, fg_color=FIELD, unselected_color=FIELD, unselected_hover_color=LINE,
            selected_color=SOFT_HOVER, selected_hover_color=SOFT_HOVER, text_color=TEXT, font=(FONT, 12, "bold"),
            height=32, width=200, dynamic_resizing=False, command=lambda _: self.fill_demos())
        self.demo_period.set(self.cfg["demo_period"])
        self.demo_order = self._menu(row, list(ORDERS), self.cfg["demo_order"], lambda _: self.fill_demos(), width=120, height=32)
        self.demo_map = self._menu(row, [ALL_MAPS], ALL_MAPS, lambda _: self.fill_demos(), width=120, height=32)
        self.demo_tag = self._menu(row, [ALL_TAGS], ALL_TAGS, lambda _: self.fill_demos(), width=120, height=32, dynamic_resizing=False)
        for i, item in enumerate((self.demo_period, self.demo_order, self.demo_map, self.demo_tag)):
            item.grid(row=0, column=i, sticky="ew", padx=(0, 10))
        for i, (icon, command, hint) in enumerate((("\ue72c", self.refresh_demos, "Procurar novas demos na pasta."),
                                                   ("\ued25", self.choose_demo, "Abrir uma demo de outra pasta."))):
            button = ctk.CTkButton(row, text=icon, command=command, width=40, height=32, corner_radius=2,
                                   font=(ICONS, 17), text_color=ACCENT, fg_color=FIELD, hover_color=SOFT_HOVER)
            button.grid(row=0, column=4 + i, padx=(0, 0 if i else 10))
            button.bind("<Enter>", lambda _, hint=hint: self.demo_note.configure(text=hint, text_color=TEXT), add="+")
            button.bind("<Leave>", lambda _: self.note_demos(), add="+")
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=(16, 24))
        self.erase_btn = self._button(row, "", self.erase_demos, height=28)
        self.erase_btn.configure(text_color="#ff7b7b")
        self.erase_btn.pack(side="right")
        gear = ctk.CTkButton(row, text="\ue713", command=self.edit_history, width=32, height=28, corner_radius=2, font=(ICONS, 14),
                             text_color=ACCENT, fg_color=SOFT, hover_color=SOFT_HOVER)
        gear.pack(side="right", padx=(2, 10))
        self.get_btn = self._button(row, "Baixar demos novas", self.get_demos, height=28, width=150)
        self.get_btn.pack(side="right")
        for button, hint in ((self.get_btn, "Baixar as demos das suas últimas partidas que ainda não vieram."),
                             (gear, "Buscar além das 9 últimas partidas.")):
            button.bind("<Enter>", lambda _, hint=hint: self.getter or self.demo_note.configure(text=hint, text_color=TEXT), add="+")
            button.bind("<Leave>", lambda _: self.note_demos(), add="+")
        self.demo_note = ctk.CTkLabel(row, text="", text_color=MUTED, font=(FONT, 12), anchor="w", justify="left", height=20)
        self.demo_note.pack(side="left", fill="x", expand=True)
        self.demo_grid = CardGrid(card, lambda d: d.map, self.demo_photo, self.jobs.put,
                                  lambda: self.fill_demos(self.demo_limit + DEMO_PAGE))
        self.demo_grid.pack(fill="both", expand=True, padx=(8, 0), pady=(2, 8))
        return card

    def demo_folder(self):
        cs2 = game.find_cs2()
        return cs2.parents[2] / "csgo" / "replays" if cs2 else None

    def ffmpeg(self):
        return game.ffmpeg_of(Path(self.hlae).parent) if self.hlae else None

    def demo_photo(self, name, width):
        folder = self.demo_folder()
        return demos.photo(name, folder and folder.parent, self.ffmpeg(), width)

    def refresh_demos(self):
        """Botão de atualizar: procura de novo na pasta e conta quantas demos chegaram."""
        before = {filtros.key(d.path) for d in self.demo_files}

        def tell():
            new = sum(filtros.key(d.path) not in before for d in self.demo_files)
            many = "s" * (new > 1)
            self.demo_note.configure(text=f"{new} demo{many} nova{many}." if new else "Nenhuma demo nova na pasta.", text_color=TEXT)
        self.demo_error = ""
        self.demo_note.configure(text="Procurando novas demos...", text_color=TEXT)
        self.find_demos(tell)

    def find_demos(self, then=None):
        """Procura as demos sem travar a janela; os cards aparecem quando a lista chega, e aí chama `then`."""
        if self.finding:  # a procura em andamento pode não ver o que acabou de chegar: repete no fim dela
            self.find_again = then or self.find_again or (lambda: None)
            return
        self.finding = True

        def look():
            try:
                found = demos.find(self.demo_folder(), self.other_demos)
            except Exception:  # a lista é só um atalho: ainda dá para abrir pelo arquivo
                traceback.print_exc()
                found = []
            self.jobs.put(lambda: show(found))

        def show(found):
            self.finding = False
            self.demo_files = found
            self.matches.add(baixar.id_of(d.path) for d in found)
            maps = [ALL_MAPS, *sorted({d.title for d in found})]
            self.demo_map.configure(values=maps)
            if self.demo_map.get() not in maps:
                self.demo_map.set(ALL_MAPS)
            self.fill_demos(self.demo_limit)
            if then:
                then()
            again, self.find_again = self.find_again, None
            if again:
                self.find_demos(again)
        threading.Thread(target=look, daemon=True).start()

    def fill_demos(self, limit=None):
        tags = [ALL_TAGS, *self.demo_tags.names(d.path for d in self.demo_files)]
        self.demo_tag.configure(values=tags)
        if self.demo_tag.get() not in tags:
            self.demo_tag.set(ALL_TAGS)
        tag = self.demo_tag.get()
        days = PERIODS[self.demo_period.get()]
        since = 0
        if days:  # "Hoje" começa à meia-noite; os outros contam dias inteiros
            today = time.localtime()
            since = time.mktime((*today[:2], today.tm_mday - days + 1, 0, 0, 0, 0, 0, -1))
        chosen = sorted((d for d in self.demo_files if d.downloaded >= since
                         and self.demo_map.get() in (ALL_MAPS, d.title)
                         and (tag == ALL_TAGS or tag in self.demo_tags.of(d.path))), key=lambda d: d.downloaded,
                        reverse=ORDERS[self.demo_order.get()])
        self.demo_limit = limit or DEMO_PAGE
        picked = next((i for i, d in enumerate(chosen) if filtros.key(d.path) == self.demo_pick), None)
        if self.demo_reveal and picked is not None:
            self.demo_limit = max(self.demo_limit, picked + 1)
        shown = chosen[:self.demo_limit]
        self.demo_grid.fill(
            shown, len(chosen) - len(shown), self.demo_files,
            lambda d: (d.title, "{} x {}".format(*d.score) if d.score else "", demos.day(d.downloaded), f"{d.size / 2 ** 20:.0f} MB"),
            lambda d: self.open_demo(d.path), lambda d: self.edit_tags(d, self.demo_tags, self.demo_files, self.fill_demos),
            lambda d: self.demo_tags.of(d.path))
        opened = Path(self.demo.path).resolve() if self.demo else None
        for d in shown:
            self.demo_grid.cards[d][0].mark(d.path.resolve() == opened, filtros.key(d.path) == self.demo_pick)
        if self.demo_reveal and picked is not None:
            self.demo_reveal = False
            self.after(250, lambda: self.demo_grid.reveal(chosen[picked]))  # depois de os cards se ajustarem à janela
        self.demo_count = len(chosen)
        trash = self.trash_demos()
        self.erase_btn.configure(state="normal" if trash else "disabled", text=f'Apagar demos com o filtro "{TRASH}"' + (
            f" ({len(trash)}, {self.disk(trash)})" if trash else ""))
        self.note_demos()

    def trash_demos(self):
        """Todas as demos com o filtro `TRASH`, mesmo as que o período ou o mapa escolhido escondem."""
        return [d for d in self.demo_files if any(n.casefold() == TRASH for n in self.demo_tags.of(d.path))]

    @staticmethod
    def disk(files):
        size = sum(d.size for d in files) / 2 ** 20
        return f"{size / 1024:.1f} GB".replace(".", ",") if size >= 1024 else f"{size:.0f} MB"

    def erase_demos(self):
        """Apaga do disco as demos com o filtro `TRASH`, depois de confirmar. As que estão em uso ficam."""
        def ask(kind, text, **kw):
            return getattr(messagebox, kind)("Campath Automático", text, parent=self, **kw)
        if self.busy:
            ask("showinfo", "Espere a tarefa atual terminar para apagar as demos.")
            return
        # a aberta, a outra da transição e a que está carregada no CS2
        used = [self.demo and self.demo.path, *self.sessions, *self.side_demos, self.game and self.game.demo_path]
        used = {filtros.key(p) for p in used if p}
        trash = self.trash_demos()
        chosen = [d for d in trash if filtros.key(d.path) not in used]
        kept = len(trash) - len(chosen)
        note = f"\n\n{kept} em uso no programa não {'serão apagadas' if kept > 1 else 'será apagada'}." if kept else ""
        if not chosen:
            if kept:
                ask("showinfo", f'As demos com o filtro "{TRASH}" estão em uso. Feche e abra o programa para apagá-las.')
            return
        many = "s" * (len(chosen) > 1)
        if not ask("askyesno", f'Apagar {len(chosen)} demo{many} com o filtro "{TRASH}" e liberar {self.disk(chosen)}?\n\n'
                   "Elas não vão para a Lixeira: não dá para desfazer. Os vídeos já gravados continuam no PC." + note,
                   icon="warning", default="no"):
            return
        gone, stuck = [], []
        for d in chosen:
            try:
                demos.erase(d.path)
            except OSError as e:
                stuck.append(f"{d.path.name}: {e.strerror or e}")
                continue
            gone.append(d)
            self.demo_tags.saved.pop(filtros.key(d.path), None)
        paths = {filtros.key(d.path) for d in gone}
        self.demo_files = [d for d in self.demo_files if filtros.key(d.path) not in paths]
        self.other_demos[:] = [p for p in self.other_demos if filtros.key(p) not in paths]
        self.save_config()
        self.fill_demos(self.demo_limit)
        if gone:
            many = "s" * (len(gone) > 1)
            self.demo_note.configure(text=f"{len(gone)} demo{many} apagada{many}: {self.disk(gone)} liberados.", text_color=TEXT)
        if stuck:
            ask("showwarning", "Não deu para apagar:\n\n" + "\n".join(stuck[:8]))

    def get_demos(self):
        """Baixa as demos novas em segundo plano: dá para usar o programa enquanto isso. Outro clique para."""
        if self.getter:
            self.get_cancel.set()
            self.get_btn.configure(state="disabled", text="Parando...")
            return
        folder = self.demo_folder()
        if not folder:
            self.demo_error = "Não encontrei o CS2 neste computador."
            self.note_demos()
            return
        self.demo_error, self.get_text = "", "Preparando..."
        self.get_cancel.clear()

        def say(text):
            def show():
                self.get_text = text
                if self.getter:
                    self.note_demos()
            self.jobs.put(show)

        def confirm(count, size):
            answer, answered = [], threading.Event()

            def ask():
                answer.append(messagebox.askyesno("Campath Automático", f"Faltam {count} demos, cerca de {size / 2 ** 30:.0f} GB no disco. "
                                                  "Baixar todas?", parent=self))
                answered.set()
            self.jobs.put(ask)
            while not answered.wait(0.2):
                if self.get_cancel.is_set():
                    return False
            return answer[0]

        def work():
            try:
                came, notes = baixar.run(folder, self.matches, say, confirm, lambda: self.jobs.put(self.find_demos), self.get_cancel)
                many = "s" * (came > 1)
                text = f"{came} demo{many} baixada{many}." if came else "Nenhuma demo nova para baixar."
                self.jobs.put(lambda: end(" ".join([text, *notes])))
            except baixar.Cancelled:
                self.jobs.put(lambda: end("Download interrompido. Clique de novo para baixar o que falta."))
            except Exception as e:
                if not isinstance(e, game.GameError):
                    traceback.print_exc()
                self.jobs.put(lambda e=e: end("", str(e) or repr(e)))

        def end(text, error=""):
            self.getter, self.demo_error = None, error
            self.get_btn.configure(state="normal", text="Baixar demos novas")
            self.note_demos()
            if text:
                self.demo_note.configure(text=text, text_color=TEXT)
            if not error:
                self.find_demos(lambda: self.demo_note.configure(text=text, text_color=TEXT))
        self.getter = threading.Thread(target=work, daemon=True)
        self.get_btn.configure(text="Parar download")
        self.note_demos()
        self.getter.start()

    def edit_history(self):
        """Janelinha com a chave e o código que liberam o histórico oficial da Valve."""
        if self.history_win and self.history_win.winfo_exists():
            self.history_win.destroy()
        win = self.history_win = ctk.CTkToplevel(self, fg_color=BG)
        win.withdraw()
        win.iconbitmap(ICON)
        dress(win)
        win.title("Histórico completo")
        win.resizable(False, False)
        win.transient(self)
        win.bind("<Escape>", lambda _: win.destroy())
        card = self._card(win, "Além das 9 últimas partidas")
        card.pack(fill="x", padx=16, pady=16)
        ctk.CTkLabel(card, text="Com a sua chave, o programa lê o seu histórico direto da Valve, sem o atraso dos sites. As demos ficam "
                     "disponíveis por cerca de um mês. É opcional: sem ela, vêm as últimas 9.", text_color=MUTED, font=(FONT, 12),
                     justify="left", anchor="w", wraplength=420).pack(fill="x", padx=14)
        entries = []
        for name, page, value in zip(("Chave da Web API da Steam", "Código de autenticação do histórico de partidas"),
                                     (baixar.KEY_PAGE, baixar.CODE_PAGE), self.matches.keys()):
            self._label(card, name)
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=14)
            entry = ctk.CTkEntry(row, fg_color=FIELD, border_color=LINE, text_color=TEXT, corner_radius=2, font=(FONT, 13), width=310,
                                 height=32, show="•")
            entry.insert(0, value)
            entry.pack(side="left", padx=(0, 8))
            self._button(row, "Pegar", lambda page=page: webbrowser.open(page), width=100, height=32).pack(side="left")
            entries.append(entry)
        note = ctk.CTkLabel(card, text="Ficam só neste PC, cifrados pela sua conta do Windows. Não mostre a ninguém.\n"
                            "Na página da chave, o domínio pode ser localhost.", text_color=MUTED, font=(FONT, 12), justify="left",
                            anchor="w", wraplength=420)
        note.pack(fill="x", padx=14, pady=(8, 4))

        def save():
            key, code = (e.get().strip() for e in entries)
            if (key or code) and not re.fullmatch(r"[0-9A-Fa-f]{32}", key):
                note.configure(text="A chave tem 32 letras e números. Confira se copiou inteira.", text_color=WARN)
            elif key and not re.fullmatch(r"[A-Za-z0-9]{4}-[A-Za-z0-9]{5}-[A-Za-z0-9]{4}", code):
                note.configure(text="O código de autenticação é assim: XXXX-XXXXX-XXXX.", text_color=WARN)
            else:
                try:
                    self.matches.set_keys(key, code)
                    win.destroy()
                except OSError as e:
                    note.configure(text=f"Não consegui guardar: {e}", text_color=WARN)
        self._button(card, "Salvar", save, main=True, height=34).pack(fill="x", padx=14, pady=(6, 14))
        self._place(win)

    def note_demos(self):
        if self.getter:
            self.demo_note.configure(text=self.get_text, text_color=TEXT)
            return
        if self.demo_error:
            text = self.demo_error
        elif not self.demo_files:
            text = "Nenhuma demo na pasta do CS2. Clique em Baixar demos novas, ou na pasta para abrir um arquivo."
        elif not self.demo_count:
            text = "Nenhuma demo com esses filtros."
        else:
            text = f"{self.demo_count} demo{'s' * (self.demo_count > 1)}. Clique em uma para abrir."
            if any(filtros.key(d.path) == self.demo_pick for d in self.demo_grid.shown):
                text = "A demo desse fake POV está selecionada. Clique nela para abrir."
        self.demo_note.configure(text=text, text_color="#ff7b7b" if self.demo_error else MUTED)

    # ---- aba POVs --------------------------------------------------------
    def _povs_page(self, parent):
        card = self._card(parent, "Fake POVs gravados")
        card.clear = True
        self.pov_note = ctk.CTkLabel(card, text="", text_color=MUTED, font=(FONT, 12), anchor="w", justify="left", height=20)
        self.pov_note.pack(fill="x", padx=16)
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=(14, 0), pady=(6, 8))
        side = ctk.CTkFrame(body, fg_color=NAV, corner_radius=2)
        side.pack(side="left", fill="y")
        side.glass = True
        ctk.CTkLabel(side, text="FILTROS", text_color=MUTED, font=(FONT, 11, "bold"), height=18).pack(anchor="w", padx=14, pady=(10, 4))
        self.pov_menu = ctk.CTkScrollableFrame(side, fg_color="transparent", width=170, scrollbar_button_color=LINE,
                                               scrollbar_button_hover_color=MUTED)
        self.pov_menu.pack(fill="both", expand=True, padx=2, pady=(0, 6))
        self.pov_grid = CardGrid(body, lambda v: v, lambda v, width: povs.photo(v, self.ffmpeg(), width), self.jobs.put,
                                 lambda: self.fill_povs(self.pov_limit + DEMO_PAGE))
        self.pov_grid.pack(side="left", fill="both", expand=True, padx=(8, 0))
        return card

    def find_povs(self):
        """Procura os vídeos sem travar a janela. Se a pasta mudar no meio, vale a última procura."""
        self.pov_look += 1
        look, folder, linked = self.pov_look, self.folder.get().strip(), set(self.pov_demos)

        def work():
            try:
                found = povs.find(folder) if folder and Path(folder).is_dir() else []
            except OSError:
                found = []
            old = {}  # vídeos de antes de a ligação com a demo ser guardada
            for v in found:
                name = filtros.key(v.path) not in linked and povs.demo_of(v, OUT)
                if name:
                    old[filtros.key(v.path)] = name + ".dem"
            self.jobs.put(lambda: show(found, old))

        def show(found, old):
            if old:
                self.pov_demos.update({k: v for k, v in old.items() if k not in self.pov_demos})
                self.save_config()
            if look == self.pov_look:
                self.pov_files = found
                self.fill_povs(self.pov_limit)
        threading.Thread(target=work, daemon=True).start()

    def fill_povs(self, limit=None):
        tags = self.pov_tags.names(v.path for v in self.pov_files)
        if self.pov_tag not in tags:
            self.pov_tag = ALL_TAGS
        for old in self.pov_menu.pack_slaves():  # só os botões: o fundo em degradê fica
            old.destroy()
        for name, count in ((ALL_TAGS, len(self.pov_files)), *tags.items()):
            on = name == self.pov_tag
            ctk.CTkButton(self.pov_menu, text=f"{name}  ({count})", command=lambda name=name: self.pick_pov_tag(name), anchor="w",
                          height=32, corner_radius=2, font=(FONT, 13, "bold" if on else "normal"), fg_color=SELECT if on else "transparent",
                          hover_color=SELECT if on else FIELD, text_color="#ffffff" if on else TEXT).pack(fill="x", pady=1)
        chosen = [v for v in self.pov_files if self.pov_tag == ALL_TAGS or self.pov_tag in self.pov_tags.of(v.path)]
        self.pov_limit = limit or DEMO_PAGE
        shown = chosen[:self.pov_limit]
        self.pov_grid.fill(shown, len(chosen) - len(shown), self.pov_files,
                           lambda v: (v.title, v.round, demos.day(v.made), f"{v.size / 2 ** 20:.0f} MB"), self.open_pov,
                           lambda v: self.edit_tags(v, self.pov_tags, self.pov_files, self.fill_povs), lambda v: self.pov_tags.of(v.path))
        self.pov_note.configure(text_color=MUTED, text=(
            f"{len(chosen)} vídeo{'s' * (len(chosen) > 1)}. Clique em um para assistir." if chosen else
            "Nenhum fake POV na pasta dos vídeos. Grave um com o estilo Fake POV (mirv_pov) e ele aparece aqui."))

    def pick_pov_tag(self, name):
        self.pov_tag = name
        self.fill_povs()

    def demo_of_pov(self, pov):
        """O arquivo da demo de onde o vídeo saiu; None se não estiver mais no PC."""
        saved = self.pov_demos.get(filtros.key(pov.path))
        if not saved:
            return None
        if Path(saved).is_absolute() and Path(saved).is_file():
            return Path(saved)
        # mudou de pasta, ou só o nome é conhecido
        folder, name = self.demo_folder(), safe_name(Path(saved).stem)
        files = [*(folder.glob("*.dem") if folder and folder.exists() else ()), *map(Path, self.other_demos)]
        return next((f for f in files if safe_name(f.stem) == name and f.is_file()), None)

    def pick_demo(self, path):
        """Mostra a demo selecionada no meio das outras, na aba Demos, sem abrir."""
        self.keep_demo(path)
        self.demo_pick, self.demo_reveal, self.demo_error = filtros.key(path), True, ""
        self.demo_period.set("Todas")  # um filtro ligado poderia escondê-la
        self.demo_map.set(ALL_MAPS)
        self.demo_tag.set(ALL_TAGS)
        self.show_page("DEMOS")

    def open_pov(self, pov):
        """Player do vídeo, com atalhos para a pasta e para a demo dele."""
        if self.pov_win and self.pov_win.winfo_exists():
            self.pov_win.destroy()
        if not pov.path.is_file():  # apagado ou movido
            self.find_povs()
            return
        win = self.pov_win = ctk.CTkToplevel(self, fg_color=BG)
        win.withdraw()
        win.iconbitmap(ICON)
        dress(win, back=False)  # o vídeo ocupa a janela; o degradê fica na barra de baixo
        win.title(" - ".join(filter(None, (pov.title, pov.round, "Fake POV"))))
        scale = ctk.ScalingTracker.get_widget_scaling(win)
        wide = min(round(960 * scale), self.winfo_screenwidth() - 80, (self.winfo_screenheight() - 260) * 16 // 9)
        bottom = ctk.CTkFrame(win, fg_color=NAV, corner_radius=0)
        bottom.pack(side="bottom", fill="x")
        Backdrop.behind(bottom, stretch=2.5)
        try:
            screen = video.Video(win, pov.path, wide, wide * 9 // 16, self.pov_volume)
        except OSError:  # Windows sem os recursos de mídia
            win.destroy()
            os.startfile(pov.path)
            return
        screen.pack(fill="both", expand=True)
        slider = dict(fg_color=LINE, progress_color=BLUE, button_color=TEXT, button_hover_color="#ffffff", height=16)
        icon = dict(width=40, height=32, corner_radius=2, font=(ICONS, 15), text_color=ACCENT, fg_color=SOFT, hover_color=SOFT_HOVER)
        clock = lambda t: f"{int(t) // 60}:{int(t) % 60:02d}"
        held = [0.0]  # até quando a barra obedece à pessoa, e não ao vídeo
        since, asked = time.time(), []

        def find_kills(length):
            """Marca as kills na barra. Nos vídeos antigos elas são procuradas na demo, uma vez só."""
            key, path = filtros.key(pov.path), self.demo_of_pov(pov)
            if key in self.pov_kills:
                bar.show(self.pov_kills[key])
            elif path and not self.busy:
                demo = self.demo if self.demo and Path(self.demo.path).resolve() == path.resolve() else path
                note.configure(text="Procurando as kills na demo...")

                def show(kills):
                    if kills is not None:
                        self.pov_kills[key] = kills
                        self.save_config()
                    if win.winfo_exists():
                        note.configure(text="" if kills else "Não encontrei as kills desse vídeo na demo.")
                        bar.show(kills or [])

                def work():
                    try:
                        kills = povs.kills_from(demo, pov, length, safe_name)
                    except Exception:  # sem as marcas, o player funciona igual
                        traceback.print_exc()
                        kills = None
                    self.jobs.put(lambda: show(kills))
                threading.Thread(target=work, daemon=True).start()

        def go(seconds):
            held[0] = time.time() + 0.4
            seconds = min(max(0.0, seconds), max(0.0, screen.length - 0.1))
            screen.seek(seconds)
            bar.set(seconds, screen.length)
            now.configure(text=f"{clock(seconds)} / {clock(screen.length)}")

        def louder(value):
            self.pov_volume = value
            screen.volume(value)

        def follow():
            if not win.winfo_exists():
                return
            length, at = screen.length, screen.position
            if length:
                if not asked:
                    asked.append(True)
                    find_kills(length)
                if time.time() > held[0]:
                    bar.set(at, length)
                    now.configure(text=f"{clock(at)} / {clock(length)}")
            elif time.time() > since + 8:  # o Windows não conseguiu abrir: tenta o player padrão
                win.destroy()
                os.startfile(pov.path)
                return
            play.configure(text="\ue769" if screen.state == video.PLAYING else "\ue768")
            win.after(100, follow)

        def show_file():
            if pov.path.is_file():
                subprocess.Popen(f'explorer /select,"{pov.path}"')
            else:
                note.configure(text="Esse vídeo não está mais na pasta.")

        def show_demo():
            path = self.demo_of_pov(pov)
            if not path:
                to_demo.pack_forget()
                note.configure(text="Sem o arquivo dessa demo.")
            else:
                win.destroy()
                self.pick_demo(path)
        bar = Timeline(bottom, go)
        bar.pack(fill="x", padx=6, pady=(6, 0))
        row = ctk.CTkFrame(bottom, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(4, 12))
        play = ctk.CTkButton(row, text="\ue769", command=screen.toggle, **icon)
        play.pack(side="left")
        now = ctk.CTkLabel(row, text="0:00 / 0:00", text_color=TEXT, font=(FONT, 12), width=90)
        now.pack(side="left", padx=(8, 8))
        sound = ctk.CTkSlider(row, from_=0, to=1, width=100, command=louder, **slider)
        sound.set(self.pov_volume)
        sound.pack(side="right")
        ctk.CTkLabel(row, text="\ue767", text_color=MUTED, font=(ICONS, 15)).pack(side="right", padx=(12, 4))
        ctk.CTkButton(row, text="\ued25", command=show_file, **{**icon, "font": (ICONS, 17)}).pack(side="left")
        to_demo = self._button(row, "Ir para a demo", show_demo, width=140, height=32)
        note = ctk.CTkLabel(row, text="", text_color=MUTED, font=(FONT, 13), height=32)
        if self.demo_of_pov(pov):
            to_demo.pack(side="left", padx=(8, 0))
        else:
            note.configure(text="Sem o arquivo dessa demo.")
        note.pack(side="left", padx=(12, 0))
        screen.bind("<Button-1>", lambda _: screen.toggle())
        win.bind("<Escape>", lambda _: win.destroy())
        win.bind("<space>", lambda _: screen.toggle())
        win.bind("<Left>", lambda _: go(screen.position - 5))
        win.bind("<Right>", lambda _: go(screen.position + 5))
        win.minsize(560, 420)
        self._place(win)
        follow()

    def edit_tags(self, item, tags, files, refresh):
        """Janelinha com os filtros de uma demo ou de um vídeo: digitar um nome cria, marcar e desmarcar troca."""
        if self.tag_win and self.tag_win.winfo_exists():
            self.tag_win.destroy()
        win = self.tag_win = ctk.CTkToplevel(self, fg_color=BG)
        win.withdraw()
        win.iconbitmap(ICON)
        dress(win)
        win.title("Filtros")
        win.resizable(False, False)
        win.transient(self)
        win.bind("<Escape>", lambda _: win.destroy())

        def changed():
            self.save_config()
            refresh()

        def add():
            name = " ".join(entry.get().split())
            if not name:
                note.configure(text="Digite um nome para o filtro.", text_color=WARN)
            elif name.casefold() == ALL_TAGS.casefold():
                note.configure(text="Esse nome já é usado pelo programa. Escolha outro.", text_color=WARN)
            else:
                tags.add(item.path, name)
                win.destroy()
                changed()

        def toggle(name, box):
            (tags.add if box.get() else tags.remove)(item.path, name)
            changed()
        card = self._card(win, "Adicionar filtro")
        card.pack(fill="x", padx=16, pady=16)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=14)
        entry = ctk.CTkEntry(row, fg_color=FIELD, border_color=LINE, text_color=TEXT, corner_radius=2, font=(FONT, 13), width=230,
                             height=32, placeholder_text="Nome do filtro")
        entry.pack(side="left", padx=(0, 8))
        entry.bind("<Return>", lambda _: add())
        self._button(row, "Adicionar", add, main=True, width=110, height=32).pack(side="left")
        note = ctk.CTkLabel(card, text=f"Até {filtros.LONGEST} letras. Um card pode ter vários filtros.", text_color=MUTED,
                            font=(FONT, 12), height=18)
        note.pack(anchor="w", padx=14, pady=(6, 10))
        known = tags.names(f.path for f in files)
        if known:
            self._label(card, "Filtros que já existem")
            box = (ctk.CTkScrollableFrame(card, fg_color="transparent", height=190, scrollbar_button_color=LINE)
                   if len(known) > 6 else ctk.CTkFrame(card, fg_color="transparent"))
            box.pack(fill="x", padx=14, pady=(2, 10))
            for name in known:
                check = ctk.CTkCheckBox(box, text=name, text_color=TEXT, font=(FONT, 13), fg_color=BLUE, hover_color=BLUE_HOVER,
                                        border_color=LINE, corner_radius=2, checkbox_width=20, checkbox_height=20)
                check.configure(command=lambda name=name, check=check: toggle(name, check))
                if name in tags.of(item.path):
                    check.select()
                check.pack(anchor="w", pady=3)
        self._place(win)
        win.after(80, lambda: win.winfo_exists() and entry.focus_set())

    def fit_side(self, body, width):
        """A coluna da direita cresce com a janela, até o texto e os botões ficarem confortáveis."""
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        side = min(540, max(370, width / scale * 0.33))
        body.grid_columnconfigure(1, minsize=round((side + 32) * scale))  # 32: as margens dos cards
        self.style_help.configure(wraplength=side - 38)
        self.adjust_note.configure(wraplength=side - 35)

    def _rounds_card(self, parent):
        card = self._card(parent, "1. Escolha a jogada")
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(0, 8))
        self.player = self._menu(row, [ALL], ALL, width=230, dynamic_resizing=False)
        self.player._open_dropdown_menu = self.pick_players  # a lista dele tem caixinhas, para marcar vários
        self.players, self.player_names, self.player_pop = set(), [], None  # nenhum marcado = todos
        self.by_kills = False
        self.bind("<Button-1>", self.leave_players, add="+")
        self.bind("<FocusOut>", lambda _: self.player_pop and self.after(50, self.leave_players), add="+")
        self.bind("<Escape>", lambda _: self.close_players(), add="+")
        self.bind("<Configure>", lambda e: e.widget is self and self.close_players(), add="+")
        self.player.pack(side="left")
        self.whole_btn = self._button(row, "▶  Demo inteira no Fake POV", self.play_whole, width=210)
        self.whole_btn.pack(side="right")
        self.moments_btn = self._button(card, "●  Gravar todas as kills e mortes no Fake POV", self.moments_menu, height=28)
        self.moments_btn.pack(fill="x", padx=14, pady=(0, 8))
        self.table = self._table(card, 6, round=("Round", 60), player=("Jogador", 170), kills=("Kills", 50),
                                 detail=("Armas e ações", 300))
        self.table.heading("kills", command=lambda: self.sort_rounds(not self.by_kills))
        self.table.heading("round", command=lambda: self.sort_rounds(False))
        self.table.column("kills", width=66)
        self.table.bind("<<TreeviewSelect>>", lambda _: (self.fill_kills(), self.fill_side()))
        self.table.bind("<Double-1>", lambda e: self.create() if self.table.identify_row(e.y) else None)
        return card

    def pick_players(self):
        """Abre embaixo do menu a lista de jogadores, que fica aberta enquanto se marcam vários."""
        if self.player_pop:
            self.close_players()
            return
        if not self.player_names:
            return
        win = self.player_pop = tk.Toplevel(self, bg=LINE)  # a do customtkinter mexe no foco ao abrir
        win.withdraw()
        win.overrideredirect(True)
        win.transient(self)
        box = ctk.CTkFrame(win, fg_color=FIELD, corner_radius=0)
        box.pack(padx=1, pady=1)
        checks = {}

        def picked(name):
            if name == ALL:
                self.players = set()
            else:
                self.players ^= {name}
            for other, check in checks.items():
                on = other in self.players if other != ALL else not self.players
                check.select() if on else check.deselect()
            self.show_players()
            self.fill_rounds()

        for name in (ALL, *self.player_names):
            check = checks[name] = ctk.CTkCheckBox(
                box, text=name, command=lambda name=name: picked(name), text_color=TEXT, font=(FONT, 12), fg_color=BLUE,
                hover_color=BLUE_HOVER, border_color=MUTED, corner_radius=2, checkbox_width=18, checkbox_height=18, width=206)
            if name in self.players or name == ALL and not self.players:
                check.select()
            check.pack(anchor="w", padx=10, pady=4)
        win.bind("<Escape>", lambda _: self.close_players())
        win.bind("<FocusOut>", lambda _: self.after(50, self.leave_players))
        win.update_idletasks()
        x, y = self.player.winfo_rootx(), self.player.winfo_rooty() + self.player.winfo_height() + 2
        win.wm_geometry(f"+{x}+{max(0, min(y, win.winfo_screenheight() - win.winfo_reqheight() - 48))}")
        win.deiconify()
        win.lift()

    def leave_players(self, event=None):
        """Fecha a lista de jogadores ao clicar fora dela ou trocar de programa."""
        if not self.player_pop:
            return
        if event is None:
            inside = str(self.tk.call("focus"))  # vazio: o foco foi para outro programa
        else:  # no próprio menu, quem fecha é pick_players
            inside = str(event.widget).startswith((str(self.player), str(self.player_pop)))
        if not inside:
            self.close_players()

    def close_players(self):
        if self.player_pop:
            win, self.player_pop = self.player_pop, None
            win.destroy()

    def show_players(self):
        names = [n for n in self.player_names if n in self.players]
        text = ", ".join(names) or ALL
        self.player.set(text if len(names) < 2 or len(text) <= 26 else f"{len(names)} jogadores")

    def sort_rounds(self, by_kills):
        """Ordem da lista: quem tem mais kills primeiro, ou os rounds em sequência."""
        self.by_kills = by_kills
        self.table.heading("kills", text="Kills ▼" if by_kills else "Kills")
        self.fill_rounds()
        chosen = self.table.selection()
        if chosen:
            self.table.see(chosen[0])

    def _kills_card(self, parent):
        """As kills da jogada escolhida; a engrenagem de cada uma abre as opções só dela."""
        card = self._card(parent, "Kills da jogada")
        self.kills_hint = ctk.CTkLabel(card, text="", text_color=MUTED, font=(FONT, 12), height=18)
        self.kills_hint.pack(anchor="w", padx=14, pady=(0, 6))
        self.kills_box = ctk.CTkFrame(card, fg_color="transparent")
        self.kills_box.pack(fill="x", padx=14, pady=(0, 10))
        return card

    def _style_card(self, parent):
        card = self._card(parent, "2. Escolha o que criar")
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(0, 10))
        kinds = []
        for i, (text, on) in enumerate((("Campaths", self.cfg["with_campaths"]), ("POV", self.cfg["with_pov"]),
                                        ("Fake POV", self.cfg["with_fake"]))):
            row.grid_columnconfigure(i, weight=1)
            box = ctk.CTkCheckBox(row, text=text, text_color=TEXT, font=(FONT, 13, "bold"), fg_color=BLUE, hover_color=BLUE_HOVER,
                                  border_color=LINE, corner_radius=2, checkbox_width=20, checkbox_height=20, width=90)
            box.configure(command=lambda box=box: self.kinds_changed(box))
            if on:
                box.select()
            box.grid(row=0, column=i, sticky="w")
            kinds.append(box)
        # texto comprido: fica numa linha só dele
        box = ctk.CTkCheckBox(row, text="Fake POV dos inimigos mortos", text_color=TEXT, font=(FONT, 13, "bold"), fg_color=BLUE,
                              hover_color=BLUE_HOVER, border_color=LINE, corner_radius=2, checkbox_width=20, checkbox_height=20)
        box.configure(command=lambda box=box: self.kinds_changed(box))
        if self.cfg["with_enemies"]:
            box.select()
        box.grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self.with_campaths, self.with_pov, self.with_fake, self.with_enemies = *kinds, box
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=14)
        self.style_view = Player(top, self.cfg["style"], command=self.show_gallery)
        self.style_view.pack(side="left", anchor="n")
        side = ctk.CTkFrame(top, fg_color="transparent")
        side.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self.style = self._menu(side, list(camera.STYLES), self.cfg["style"], self.describe, width=150, height=30,
                                dynamic_resizing=False)
        self.style.pack(fill="x")
        row = ctk.CTkFrame(side, fg_color="transparent")
        row.pack(fill="x", pady=(6, 0))
        self.track_btn = self._button(row, "⚙", self.edit_track, width=32, height=26)  # só com o Corpo caindo
        self.all_btn = self._button(row, "Ver todos", self.show_gallery, width=112, height=26)
        self.all_btn.pack(side="left", fill="x", expand=True)
        self.add_btn = self._button(side, "＋ Mais um clipe", self.add_menu, width=150, height=28)
        self.add_btn.pack(fill="x", pady=(6, 0))
        self.style_help = ctk.CTkLabel(card, text="", text_color=MUTED, font=(FONT, 12), justify="left", anchor="nw",
                                       wraplength=332, height=34)
        self.style_help.pack(fill="x", padx=14, pady=(8, 2))
        self.describe(self.style.get())
        self.create_btn = self._button(card, "▶  CRIAR E ASSISTIR", self.create, main="GO", width=342, height=44, size=16)
        self.create_btn.pack(fill="x", padx=14, pady=(4, 14))
        self.who_changed()
        return card

    def kinds_changed(self, box):
        """Campaths, POV, fake POV e o dos inimigos são independentes, mas pelo menos um fica marcado."""
        if not any(b.get() for b in (self.with_campaths, self.with_pov, self.with_fake, self.with_enemies)):
            box.select()
            self.status.set("Deixe marcado pelo menos um: Campaths, POV, Fake POV ou Fake POV dos inimigos.")
            return
        self.describe(self.style.get())
        self.save_config()

    def describe(self, style):
        on = bool(self.with_campaths.get())
        mine, fake = self.with_pov.get() or self.with_fake.get(), self.with_fake.get() or self.with_enemies.get()
        self.style_help.configure(text=camera.HELP[style] if on else
                                  "Sem campath: só as kills na visão do jogador. O estilo não é usado." if mine else
                                  "Sem campath: só a tela de cada inimigo, até a morte dele. O estilo não é usado.")
        # sem campaths, a prévia é a do que vai ser criado
        self.style_view.show(style if on else camera.FAKE_POV if fake else camera.POV_ONLY)
        self.style_view.configure(cursor="hand2" if on else "")
        for item in (self.style, self.all_btn, self.track_btn):
            item.configure(state="normal" if on else "disabled")
        self.refresh_kill_rows()
        self.track_btn.pack_forget()
        if self.places({}):
            self.track_btn.pack(side="right", padx=(6, 0), before=self.all_btn)

    def _choices(self, parent, helps, columns, pick, text_width=150, allowed=None):
        """Grade de estilos, cada um com o mini player ao lado do nome. Devolve a função que marca o escolhido."""
        cells = {}
        for i, (name, text) in enumerate(helps.items()):
            cell = cells[name] = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=3, border_width=2, border_color=CARD)
            cell.grid(row=i // columns, column=i % columns, sticky="nsew", padx=4, pady=4)
            off = allowed is not None and name not in allowed
            choose = (lambda _=None: None) if off else (lambda _=None, name=name: pick(name))
            view = Player(cell, name, command=choose)
            view.pack(side="left", padx=6, pady=6)
            if off:
                view.dim()
                text = "Só vale para quem morreu." if name in camera.ONLY_VICTIMS else "Não vale para quem morreu."
            words = ctk.CTkFrame(cell, fg_color="transparent")
            words.pack(side="left", fill="both", expand=True, padx=(4, 8), pady=6)
            title = ctk.CTkLabel(words, text=name.split(" (")[0], text_color=FAINT if off else TEXT, font=(FONT, 13, "bold"), anchor="w",
                                 justify="left", wraplength=text_width)
            title.pack(fill="x")
            about = ctk.CTkLabel(words, text=text, text_color=FAINT if off else MUTED, font=(FONT, 11), anchor="nw", justify="left",
                                 wraplength=text_width, width=text_width)
            about.pack(fill="both", expand=True)
            for w in (cell, words, title, about):
                w.bind("<Button-1>", choose)

        def mark(chosen):
            for name, cell in cells.items():
                cell.configure(border_color=ACCENT if name == chosen else CARD)
        return mark

    def show_gallery(self):
        """Todos os estilos de uma vez, com a prévia de cada um."""
        if not self.with_campaths.get():
            self.status.set("Marque Campaths para escolher um estilo.")
            return
        if self.gallery and self.gallery.winfo_exists():
            self.gallery.lift()
            return
        win = self.gallery = ctk.CTkToplevel(self, fg_color=BG)
        win.withdraw()
        win.iconbitmap(ICON)
        dress(win)
        win.title("Estilos")
        self.watch(win)
        win.resizable(False, False)
        win.transient(self)
        win.bind("<Escape>", lambda _: win.destroy())

        def pick(name):
            self.style.set(name)
            self.describe(name)
            win.destroy()
        box = ctk.CTkFrame(win, fg_color="transparent")
        box.pack(padx=12, pady=12)
        self._choices(box, camera.HELP, 3, pick, allowed=self.styles_for(self.who.get()))(self.style.get())
        self._place(win)

    def _place(self, win):
        """Mostra a janela no meio da principal, sem sair da tela."""
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        x = self.winfo_rootx() + (self.winfo_width() - w) // 2
        y = self.winfo_rooty() + (self.winfo_height() - h) // 2
        win.geometry(f"+{max(0, min(x, self.winfo_screenwidth() - w))}+{max(0, min(y, self.winfo_screenheight() - h - 80))}")
        win.deiconify()
        win.after(50, lambda: win.winfo_exists() and (win.lift(), win.focus_force()))

    # ---- transição entre mapas ---------------------------------------------
    def _transition_window(self):
        win = self.trans_win = ctk.CTkToplevel(self, fg_color=BG)
        win.withdraw()
        win.iconbitmap(ICON)
        dress(win)
        win.title("Transição")
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        self.watch(win)
        card = self._card(win, "1. Escolha as duas jogadas")
        card.pack(fill="x", padx=16, pady=(16, 10))
        self.side_labels, self.side_kills, self.side_views = [], [], []
        for i, text in enumerate(("Sai desta jogada", "Entra nesta jogada")):
            block = ctk.CTkFrame(card, fg_color=FIELD, corner_radius=2)
            block.pack(fill="x", padx=14, pady=(0, 6))
            row = ctk.CTkFrame(block, fg_color="transparent")
            row.pack(fill="x")
            ctk.CTkLabel(row, text=text, text_color=MUTED, font=(FONT, 12), width=120, anchor="w").pack(side="left", padx=10)
            label = ctk.CTkLabel(row, text="", text_color=TEXT, font=(FONT, 13, "bold"), anchor="w")
            label.pack(side="left", fill="x", expand=True)
            use = self._button(row, "Usar a jogada selecionada", lambda i=i: self.set_side(i), width=190, height=28)
            use.configure(fg_color=SOFT_HOVER, hover_color="#67c1f5", text_color="#ffffff")
            use.pack(side="right", padx=4, pady=4)
            self.side_labels.append(label)
            row = ctk.CTkFrame(block, fg_color="transparent")
            row.pack(fill="x", padx=10, pady=(2, 8))
            for name, menus, values in (("Kill", self.side_kills, [WHOLE]),
                                        ("Câmera", self.side_views, [transicao.OUT_VIEWS, transicao.IN_VIEWS][i])):
                ctk.CTkLabel(row, text=name, text_color=MUTED, font=(FONT, 12)).pack(side="left", padx=(0, 8))
                menu = self._menu(row, list(values), values[0], lambda _, i=i: self.change_side(i), width=290, height=28)
                menu.configure(fg_color=CARD, button_color=CARD, dynamic_resizing=False)
                menu.pack(side="left", padx=(0, 22))
                menus.append(menu)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(0, 12))
        ctk.CTkLabel(row, text="Clique numa jogada da lista e repita com a outra demo. No Voo pelo mapa, a segunda pode ser desta mesma demo.",
                     text_color=MUTED, font=(FONT, 12)).pack(side="left")
        self.other_btn = self._button(row, "Abrir outra demo", self.other_demo, width=140, height=28)
        self.other_btn.pack(side="right")
        self.back_btn = self._button(row, "", self.switch_demo, width=180, height=28)  # só com duas demos abertas

        card = self._card(win, "2. Escolha a transição")
        card.pack(fill="x", padx=16)
        box = ctk.CTkFrame(card, fg_color=BG, corner_radius=3)
        box.pack(padx=14, pady=(0, 12))
        self.trans_kind = transicao.AUTO

        def pick(kind):
            self.trans_kind = kind
            mark(kind)
            self.show_sides()
            self.set_transition(None)
        mark = self._choices(box, transicao.HELP, 3, pick, 170)
        mark(self.trans_kind)

        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(12, 4))
        self.trans_btn = self._button(row, "Criar transição", self.create_transition, main=True, width=200, height=38)
        self.trans_btn.pack(side="left")
        self.trans_rec = self._button(row, "●  Gravar transição", self.record_transition, main=True, width=200, height=38)
        self.trans_rec.pack(side="right")
        self.trans_plays = [self._button(row, text, lambda i=i: self.play_side(i), width=125, height=38)
                            for i, text in enumerate(("Assistir saída", "Assistir entrada"))]
        for b in self.trans_plays:
            b.pack(side="left", padx=(8, 0))
        self.trans_info = ctk.CTkLabel(win, text="", text_color=MUTED, font=(FONT, 12), anchor="w", justify="left",
                                       wraplength=720)
        self.trans_info.pack(fill="x", padx=18, pady=(4, 14))
        self.show_sides()
        self.set_transition(None)

    def show_transition(self):
        self.fill_side()
        self.show_sides()
        self.trans_win.transient(self)
        self._place(self.trans_win)

    def show_sides(self):
        """O que já foi escolhido em cada lado e, se houver outra demo aberta, o botão para voltar a ela."""
        for i, (label, menu, side) in enumerate(zip(self.side_labels, self.side_kills, self.sides)):
            h = side and side.highlight
            text = f"{side.demo.map}, round {h.round}, {h.player} ({len(h.kills)} kill{'s' * (len(h.kills) > 1)})"\
                if side else self.side_hint(i)
            label.configure(text=text, text_color=TEXT if side else WARN)
            names = [WHOLE, *(f"Kill {n}: {k.victim} ({k.weapon})" for n, k in enumerate(h.kills, 1))] if side else [NO_PLAY]
            menu.configure(values=names, state="normal" if side else "disabled")
            menu.set(names[h.kills.index(side.kill) + 1 if side and side.kill else 0])

        other = self.other_session()
        if other:
            self.back_btn.configure(text=f"Voltar para {other['demo'].map}")
            self.back_btn.pack(side="right", padx=(0, 8), after=self.other_btn)
        else:
            self.back_btn.pack_forget()

    def side_hint(self, i):
        """O que falta fazer num lado ainda vazio."""
        owner = self.side_demos[i]
        if self.demo and owner in (None, str(self.demo.path)) and self.side_of_demo() == i:
            return "Clique numa jogada da lista"
        if self.demo and self.trans_kind == transicao.FLIGHT and owner in (None, str(self.demo.path)):
            return "Clique em outra jogada da lista, ou abra outra demo do mesmo mapa"
        kept = self.sessions.get(owner)
        return f"Volte para {kept['demo'].map} e clique numa jogada" if kept else "Abra a outra demo"

    def side_of_demo(self):
        """Lado da transição da demo aberta: o dela, se já tem, ou o primeiro livre."""
        path = str(self.demo.path)
        return self.side_demos.index(path if path in self.side_demos else None) if {path, None} & {*self.side_demos} else None

    def fill_side(self):
        """Com a janela de transição em uso, a jogada clicada na lista já entra no lado dessa demo, se ele estiver vazio."""
        h = self.selected_round()
        if not h or not h.kills or not self.demo or self.geo is None or self.trans_win.state() != "normal" and not self.for_transition:
            return
        i = self.side_of_demo()
        if i is not None and self.sides[i] is None:
            self.set_side(i)
        elif i is not None and self.trans_kind == transicao.FLIGHT and self.sides[1 - i] is None and h is not self.sides[i].highlight:
            self.set_side(1 - i)  # no Voo pelo mapa as duas jogadas podem ser da mesma demo

    def change_side(self, i):
        """Mudou a kill ou a câmera de um lado."""
        side = self.sides[i]
        if side:
            n = self.side_kills[i].cget("values").index(self.side_kills[i].get())
            self.sides[i] = replace(side, kill=side.highlight.kills[n - 1] if n else None, view=self.side_views[i].get())
        self.set_transition(None)

    def set_transition(self, made):
        """Guarda a transição criada; None quando algo mudou e ela precisa ser refeita."""
        self.transition = made
        self.trans_info.configure(text=f"{made[0].kind}, {made[0].seconds:.1f} s. A emenda só aparece no vídeo gravado.{' ' * bool(made[0].note)}{made[0].note}" if made
                                  else "O CS2 abre uma demo por vez: dá para assistir a cada lado, e a emenda sai no vídeo.")
        self.trans_buttons()

    def trans_buttons(self):
        for b in (self.trans_btn, self.other_btn, self.back_btn):
            b.configure(state="disabled" if self.busy else "normal")
        for b in (*self.trans_plays, self.trans_rec):
            b.configure(state="normal" if self.transition and not self.busy else "disabled")

    def set_side(self, i):
        h = self.selected_round()
        if not h or self.geo is None:
            text = "Espere a demo terminar de abrir." if self.demo and h else "Selecione uma jogada na janela principal primeiro."
        elif not h.kills:
            text = "Essa jogada não tem kills. Escolha outra."
        else:
            self.sides[i] = transicao.Pick(self.demo, self.geo, h, None, self.side_views[i].get())
            self.side_demos[i] = str(self.demo.path)
            self.show_sides()
            self.set_transition(None)
            return
        self.trans_info.configure(text=text)

    def create_transition(self):
        if self.busy:
            return
        if not all(self.sides):
            i = self.sides.index(None)
            self.trans_info.configure(text=f"Falta a jogada {('de saída', 'de entrada')[i]}. {self.side_hint(i)}.")
            return
        sides, kind = list(self.sides), self.trans_kind
        look = dict(fov=round(self.fov.get()), track=self.track, spots=dict(self.spots))

        def work():
            self.log("Procurando o caminho da câmera pelo mapa..." if kind == transicao.FLIGHT
                     else "Procurando o melhor lugar para a troca de mapa...")
            made = transicao.build(*sides, kind, **look)
            folder = OUT / "transicoes"
            folder.mkdir(parents=True, exist_ok=True)
            name = "__".join(f"{d.map}_R{h.round:02d}_{safe_name(h.player)}" for d, h in ((s.demo, s.highlight) for s in sides))
            files = []
            for clip, side, part in zip((made.leave, made.enter), sides, ("1_saida", "2_entrada")):
                files.append(folder / f"{name}_{safe_name(made.kind.split()[0])}_{part}.xml")
                files[-1].write_text(clip.to_xml(side.demo.time_offset), encoding="utf8")
            return made, files, sides

        def done(result):
            if sides == self.sides and kind == self.trans_kind:
                self.set_transition(result)
                self.status.set("Transição criada. Assista a cada lado ou grave.")
        self.run(work, done)

    def play_side(self, i):
        if self.busy or not self.transition:
            return
        made, files, sides = self.transition
        clip, demo = (made.leave, made.enter)[i], sides[i].demo
        _, hide, size, look = self.play_options()
        draw, aim = bool(self.draw.get()), self.aim.get()

        def work():
            self.log("Carregando o campath no HLAE...")
            self._ensure_game(demo, hide, size, look)
            demo.time_offset = self.game.play_campath(clip, files[i], demo.time_offset, hide, draw, aim=aim)
        self.run(work, lambda _: self.status.set(f"Tocando no CS2: {clip.player}."))

    def record_transition(self):
        if self.busy or not self.transition:
            return
        folder = self.video_folder()
        if not folder:
            self.trans_info.configure(text="Escolha a pasta dos vídeos em Mais opções, aba Vídeo.")
            return
        made, files, sides = self.transition
        fps, aim = int(self.fps_trans.get()), self.aim.get()
        _, hide, size, look = self.play_options()
        self.save_config()

        def work():
            video = self.video_path(folder, files[0].stem.removesuffix("_1_saida"), sides[0].demo)

            def ready(demo):
                self.log(f"Gravando a transição em {demo.map}. Não minimize o CS2.")
                self._ensure_game(demo, hide, size, look)
            clips = [(clip, file, side.demo) for clip, file, side in zip((made.leave, made.enter), files, sides)]
            return video if self.game.record_transition(clips, made.over, video, fps, hide, self.cancel, aim, ready,
                                                         made.intro) else None
        self.run(work, lambda video: self.status.set(f"Transição gravada: {video}" if video else "Gravação interrompida."))
        self.show_stop()

    def _options_window(self):
        """Tudo que raramente muda fica nesta janela, que só abre quando pedida."""
        win = self.options = ctk.CTkToplevel(self, fg_color=BG)
        win.iconbitmap(ICON)
        dress(win)
        win.withdraw()
        win.title("Mais opções")
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", self.hide_options)
        self.watch(win)
        names = ["Gráficos", "Câmera", "Ações", "Mira", "Killfeed", "Vídeo"]
        tabs = ctk.CTkSegmentedButton(win, values=names, width=400, corner_radius=2,
                                      fg_color=FIELD, unselected_color=FIELD, unselected_hover_color=LINE,
                                      selected_color=SOFT_HOVER, selected_hover_color=SOFT_HOVER, text_color=TEXT,
                                      font=(FONT, 12, "bold"), dynamic_resizing=False)
        tabs.pack(fill="x", padx=16, pady=(16, 8))
        area = ctk.CTkFrame(win, fg_color=CARD, corner_radius=3, width=400, height=340)
        area.pack(padx=16)
        area.pack_propagate(False)
        pages = {name: ctk.CTkFrame(area, fg_color="transparent") for name in names}

        def show(name):
            for page in pages.values():
                page.pack_forget()
            pages[name].pack(fill="both", expand=True, pady=6)
            width, height = (800, 540) if name == "Mira" else (400, 410 if name == "Vídeo" else 340)  # as miras precisam de espaço
            area.configure(width=width, height=height)
            if win.winfo_ismapped():
                self._place(win)
                self.jobs.put(self.paint_tabs)
        done = self._button(win, "Pronto", self.hide_options, main=True, width=400, height=36)
        done.pack(fill="x", padx=16, pady=(10, 16))
        tabs.configure(command=show)
        tabs.set("Câmera")
        show("Câmera")
        self.tabs, self.show_tab = tabs, show
        self._graphics_page(pages["Gráficos"])
        self._camera_page(pages["Câmera"])
        self._actions_page(pages["Ações"])
        self._aim_page(pages["Mira"])
        self._feed_page(pages["Killfeed"])
        self._video_page(pages["Vídeo"])

    def show_options(self, tab=None):
        if tab:
            self.tabs.set(tab)
            self.show_tab(tab)
        self.options.transient(self)
        self._place(self.options)

    def hide_options(self):
        self.save_config()
        self.options.withdraw()

    def _graphics_page(self, page):
        """Como o CS2 do programa abre. Só vale para ele: o CS2 aberto pela Steam continua como o usuário deixou."""
        c = self.cfg
        self.apply_btn = self._button(page, "Aplicar agora (reabre o CS2)", self.apply_graphics, width=370)
        self.apply_btn.pack(side="bottom", padx=14, pady=(6, 8))
        box = ctk.CTkScrollableFrame(page, fg_color="transparent")
        box.pack(fill="both", expand=True, padx=(4, 0))

        def line(text):
            row = ctk.CTkFrame(box, fg_color="transparent")
            row.pack(fill="x", padx=(10, 8), pady=3)
            ctk.CTkLabel(row, text=text, text_color=TEXT, font=(FONT, 12)).pack(side="left")
            return row

        def menu(text, values, value, command=None):
            m = self._menu(line(text), values, value, command, width=175, height=26)
            m.pack(side="right")
            return m
        self.screen_size = menu("Resolução", graphics.SIZES, c["size"])
        self.preset = menu("Qualidade geral", [graphics.MINE, *graphics.PRESETS, graphics.CUSTOM], graphics.MINE,
                           self.pick_preset)
        custom = lambda _=None: self.preset.set(graphics.preset_of(self.graphics_choice()))
        self.graphics = {option: menu(option, list(levels), next(iter(levels)), custom)
                         for option, levels in graphics.OPTIONS.items()}
        self.contrast = menu("Contraste dos jogadores", list(graphics.CONTRAST), "Ligado", custom)
        row = line("Brilho")
        self.light_label = ctk.CTkLabel(row, text="", text_color=TEXT, font=(FONT, 12, "bold"), width=40, anchor="e")
        self.light_label.pack(side="right")

        def light(value):
            self.light_label.configure(text=f"{round(value)}%")
            custom()
        self.light = ctk.CTkSlider(row, from_=0, to=150, number_of_steps=150, width=130, progress_color=BLUE,
                                   fg_color=LINE, button_color=ACCENT, button_hover_color="#ffffff", command=light)
        self.light.pack(side="right")
        ctk.CTkLabel(box, text="Vale só para o CS2 aberto por este programa. O seu CS2 da Steam não muda.\n"
                               "O fake POV abre sempre em 1280x960, 240 Hz, tela cheia.",
                     text_color=MUTED, font=(FONT, 11), justify="left", wraplength=340).pack(anchor="w", padx=10, pady=(6, 0))
        self.show_graphics(*graphics.mine(game.user_cfg()))
        if c["graphics"]:
            self.show_graphics(c["graphics"], c["light"], c["contrast"])
            custom()

    def graphics_choice(self):
        return {option: m.get() for option, m in self.graphics.items()}

    def show_graphics(self, choice, light=None, contrast=None):
        for option, name in choice.items():
            self.graphics[option].set(name)
        if light is not None:
            self.light.set(light)
            self.light_label.configure(text=f"{light}%")
            self.contrast.set(contrast)

    def pick_preset(self, name):
        if name == graphics.MINE:
            self.show_graphics(*graphics.mine(game.user_cfg()))
        elif name in graphics.PRESETS:
            self.show_graphics(graphics.PRESETS[name])

    def look(self):
        """Gráficos para abrir o CS2; None = iguais aos do CS2 do usuário."""
        if self.preset.get() == graphics.MINE:
            return None
        return self.graphics_choice(), round(self.light.get()), self.contrast.get()

    def apply_graphics(self):
        if self.busy:
            return
        self.save_config()
        if not self.game or not self.demo or not self.geo:
            self.status.set("Gráficos salvos. Eles valem quando o CS2 for aberto pelo programa.")
            self.hide_options()
            return
        demo, hide, size, look = self.play_options()
        fake = self.only_fake()

        def work():
            self.log("Fechando o CS2 para aplicar os gráficos...")
            self.game.quit()
            self._ensure_game(demo, hide, size, look, fake=fake)
        self.hide_options()
        self.run(work, lambda _: self.status.set("Pronto. O CS2 abriu com os gráficos escolhidos."))

    def _camera_page(self, card):
        c = self.cfg
        self._label(card, "Quem aparece")
        self.who = self._menu(card, [camera.KILLER, camera.VICTIMS, camera.BOTH, camera.NOBODY], c["who"], lambda _: self.who_changed(), width=370)
        self.who.pack(padx=14)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(12, 0))
        ctk.CTkLabel(row, text="FOV (menor = mais zoom)", text_color=MUTED, font=(FONT, 12), height=18).pack(side="left")
        self.fov_label = ctk.CTkLabel(row, text=str(c["fov"]), text_color=TEXT, font=(FONT, 14, "bold"), height=18)
        self.fov_label.pack(side="right")
        self.fov = ctk.CTkSlider(card, from_=30, to=120, number_of_steps=90, progress_color=BLUE, fg_color=LINE,
                                 button_color=ACCENT, button_hover_color="#ffffff", width=370,
                                 command=lambda v: self.fov_label.configure(text=str(round(v))))
        self.fov.set(c["fov"])
        self.fov.pack(padx=14, pady=(4, 10))
        self.zoom = self._switch(card, "Zoom leve em cada kill", c["zoom"])
        self.hide_hud = self._switch(card, "Esconder HUD (menos no fake POV)", c["hide_hud"])
        self.draw = self._switch(card, "Mostrar a linha do campath ao assistir", c["draw"])

    def styles_for(self, who):
        return [st for st in camera.STYLES if camera.style_for(st, who) == st]

    def who_changed(self):
        """Apaga na lista os estilos que não valem para quem aparece."""
        names = self.styles_for(self.who.get())
        for i, name in enumerate(camera.STYLES):  # os que não valem ficam na lista, apagados
            self._fade(self.style._dropdown_menu, i, name, name not in names)
        if self.style.get() not in names:
            self.style.set(camera.AUTO)
        self.describe(self.style.get())
        if self.gallery and self.gallery.winfo_exists():
            self.gallery.destroy()

    def kill_style(self, own):
        """O estilo que uma kill vai usar, com as opções dela por cima das gerais."""
        return camera.style_for(own.get("style", self.style.get()), own.get("who", self.who.get()))

    def uses_track(self, own):
        """Se uma kill com as opções `own` sai no Corpo caindo; {} são as gerais. Para quem morreu, é o do Automático."""
        style = self.kill_style(own)
        return style == camera.TRACK or style == camera.AUTO and own.get("who", self.who.get()) == camera.VICTIMS

    def places(self, own):
        """As setas que valem para uma kill com as opções `own`; {} são as gerais. No Automático cada clipe tem um estilo."""
        return camera.PLACES[camera.TRACK] if self.uses_track(own) else camera.PLACES.get(self.kill_style(own), ())

    def place_of(self, own):
        """O lugar da câmera em vigor (graus) ou None, se o programa escolhe."""
        track = own.get("track") or (self.track if self.uses_track(own) else None)
        spot = track.spot if track else self.spots.get(self.kill_style(own))
        return spot if spot in self.places(own) else None

    @staticmethod
    def place_text(spot, places):
        return "Câmera " + camera.SPOTS[spot] if spot is not None else "Câmera automática" if places else "Sem setas neste estilo"

    def _track_panel(self, parent, get, put):
        """Setas, zoom in e velocidade do Corpo caindo. Devolve a função que mostra as opções em vigor."""
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(0, 10))
        pad = Pad(row, get().spot, lambda spot: change(spot=spot))
        pad.pack(side="left")
        side = ctk.CTkFrame(row, fg_color="transparent")
        side.pack(side="left", fill="both", expand=True, padx=(14, 0))
        where = ctk.CTkLabel(side, text="", text_color=TEXT, font=(FONT, 13, "bold"), anchor="w", height=18)
        where.pack(fill="x")
        ctk.CTkLabel(side, text="Visto de cima, com o jogador olhando para cima. No centro, o programa escolhe.",
                     text_color=MUTED, font=(FONT, 11), justify="left", anchor="w", wraplength=250).pack(fill="x", pady=(0, 6))
        mark = ctk.CTkCheckBox(side, text="Zoom in", text_color=TEXT, font=(FONT, 12), height=24, corner_radius=2,
                               checkbox_width=18, checkbox_height=18, border_width=2, fg_color=BLUE, hover_color=BLUE_HOVER,
                               border_color=MUTED, command=lambda: change(zoom=bool(mark.get())))
        mark.pack(anchor="w")
        line = ctk.CTkFrame(side, fg_color="transparent")
        line.pack(fill="x", pady=(4, 0))
        name = ctk.CTkLabel(line, text="Velocidade", font=(FONT, 12), height=18)
        name.pack(side="left")
        pace = ctk.CTkLabel(line, text="", font=(FONT, 12, "bold"), height=18)
        pace.pack(side="right")
        # o meio da barra é 1x; as pontas, 0,3x e 3x
        slider = ctk.CTkSlider(side, from_=-1, to=1, number_of_steps=20, fg_color=LINE, height=16, button_hover_color="#ffffff",
                               command=lambda v: change(speed=round(3 ** v, 2)))
        slider.pack(fill="x", pady=(2, 0))

        def change(**what):
            put(replace(get(), **what))
            show()

        def show():
            t = get()
            pad.set(t.spot)
            where.configure(text="Câmera " + camera.SPOTS[t.spot] if t.spot is not None else "Câmera automática")
            mark.select() if t.zoom else mark.deselect()
            slider.set(math.log(t.speed, 3))
            slider.configure(state="normal" if t.zoom else "disabled", progress_color=BLUE if t.zoom else LINE,
                             button_color=ACCENT if t.zoom else FAINT)
            pace.configure(text=f"{t.speed:.1f}x".replace(".", ","), text_color=TEXT if t.zoom else FAINT)
            name.configure(text_color=TEXT if t.zoom else FAINT)
        show()
        return show

    def edit_track(self):
        """Lugar da câmera no estilo geral (e o zoom, no Corpo caindo); a engrenagem de cada kill pode trocar."""
        if self.track_win and self.track_win.winfo_exists():
            self.track_win.lift()
            return
        win = self.track_win = ctk.CTkToplevel(self, fg_color=BG)
        win.withdraw()
        win.iconbitmap(ICON)
        dress(win)
        style = camera.TRACK if self.uses_track({}) else self.style.get()
        win.title(style.split(" (")[0])
        win.resizable(False, False)
        win.transient(self)
        win.bind("<Escape>", lambda _: win.destroy())

        def put(track):
            self.track = track
            self.refresh_kill_rows()
        card = self._card(win, "Posição da câmera e zoom" if style == camera.TRACK else "Posição da câmera")
        card.pack(fill="x", padx=16, pady=(16, 0))
        if style == camera.TRACK:
            self._track_panel(card, lambda: self.track, put)
        else:
            def place(spot):
                self.spots[style] = spot
                where.configure(text=self.place_text(spot, True))
                self.refresh_kill_rows()
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=14, pady=(0, 10))
            spot = self.place_of({})
            pad = Pad(row, spot, place)
            pad.set(spot, camera.PLACES[style])
            pad.pack(side="left")
            text = ctk.CTkFrame(row, fg_color="transparent", width=266)
            text.pack(side="left", fill="both", expand=True, padx=(14, 0))
            where = ctk.CTkLabel(text, text=self.place_text(spot, True), text_color=TEXT, font=(FONT, 13, "bold"),
                                 anchor="w", height=18)
            where.pack(fill="x")
            ctk.CTkLabel(text, text=PLACE_HELP.get(style, "") + "Visto de cima, com o jogador olhando para cima. No centro, "
                         "o programa escolhe. As setas apagadas não servem para este estilo.", text_color=MUTED,
                         font=(FONT, 11), justify="left", anchor="w", wraplength=260).pack(fill="x", pady=(4, 0))
        self._button(win, "Pronto", win.destroy, main=True, width=440).pack(padx=16, pady=(10, 16))
        self._place(win)

    def selected_round(self):
        sel = self.table.selection()
        return self.shown[int(sel[0])] if sel else None

    def fill_kills(self):
        """Lista as kills da jogada selecionada."""
        h = self.selected_round()
        key = (h.round, h.steamid) if h else None
        if key == self.kills_key:
            return
        self.kills_key = key
        self.close_kill()
        self.kill_rows = []
        for child in self.kills_box.winfo_children():
            child.destroy()
        if not h or len(h.kills) < 3:
            self.kills_box.pack_forget()
            self.kills_hint.configure(text="Selecione uma jogada acima para ver as kills." if not h else
                                      "Com menos de 3 kills, só as ações da jogada viram clipe.")
            return
        self.kills_box.pack(fill="x", padx=14, pady=(0, 10))
        self.kills_hint.configure(text=f"Round {h.round}, {h.player}. A lixeira tira o campath da kill; a seta volta ao padrão.")
        for n, k in enumerate(h.kills, 1):
            row = ctk.CTkFrame(self.kills_box, fg_color=FIELD, corner_radius=2)
            row.pack(fill="x", pady=(0, 3))
            gear = ctk.CTkButton(row, text="⚙", width=32, height=26, corner_radius=2, fg_color="transparent",
                                 hover_color=BLUE, text_color=TEXT, font=("Segoe UI Symbol", 16),
                                 command=lambda n=n, k=k: self.edit_kill(n, k))
            gear.pack(side="right", padx=2, pady=1)
            icon = dict(width=28, height=26, corner_radius=2, fg_color="transparent", hover_color=BLUE, text_color=TEXT,
                        text_color_disabled="#56636f", font=(ICONS, 13))
            back = ctk.CTkButton(row, text="\ue777", command=lambda k=k: self.set_kill(k.tick, None), **icon)
            back.pack(side="right", pady=1)
            drop = ctk.CTkButton(row, text="\ue74d", command=lambda k=k: self.set_kill(k.tick, {"who": camera.NOBODY}), **icon)
            drop.pack(side="right", pady=1)
            style = ctk.CTkLabel(row, text="", font=(FONT, 12), height=26)
            style.pack(side="right", padx=(8, 4))
            name = k.victim if len(k.victim) <= 20 else k.victim[:19] + "…"
            ctk.CTkLabel(row, text=f"{n}.  {name}", text_color=TEXT, font=(FONT, 12, "bold"), height=26).pack(
                side="left", padx=(10, 8))
            ctk.CTkLabel(row, text=k.weapon + ("  (headshot)" if k.headshot else ""), text_color=MUTED,
                         font=(FONT, 12), height=26).pack(side="left")
            self.kill_rows.append((k.tick, style, gear, drop, back))
        self.refresh_kill_rows()

    def set_kill(self, tick, options):
        """Troca de uma vez as opções de uma kill; None volta ao padrão (as gerais)."""
        self.close_kill()
        chosen = self.kill_options.setdefault(self.kills_key, {})
        chosen.pop(tick, None)
        if options:
            chosen[tick] = options
        self.last_kill = (self.kills_key, tick)
        self.refresh_kill_rows()
        if self.clips and not self.busy:
            self.status.set("Kill alterada. Clique em Criar e assistir para refazer os clipes.")

    def refresh_kill_rows(self):
        chosen = self.kill_options.get(self.kills_key, {})
        on = bool(self.with_campaths.get())
        for tick, label, gear, drop, back in self.kill_rows:
            own = chosen.get(tick, {})
            gear.configure(state="normal" if on else "disabled")
            drop.configure(state="normal" if on and own.get("who") != camera.NOBODY else "disabled")
            back.configure(state="normal" if on and own else "disabled")
            text = self.kill_style(own).split(" (")[0]
            if own.get("who") == camera.NOBODY:
                text = "sem campath"
            elif own:
                zoom = " e ".join(z for z in ("in", "out") if "zoom_" + z in own)
                parts = [x for x in (text, WHO.get(own.get("who")), "fov" in own and f"FOV {own['fov']}",
                                     "center" in own and "centralizado", zoom and "zoom " + zoom) if x]
                if "track" in own and self.places(own):
                    spot = self.place_of(own)
                    parts.insert(1, "câmera " + (camera.SPOTS[spot] if spot is not None else "automática"))
                text = "  ·  ".join(parts[:3] + [f"+{len(parts) - 3}"] * (len(parts) > 3))
            if not self.with_campaths.get():
                label.configure(text="sem campath", text_color=MUTED)
            else:
                label.configure(text=text if own else f"Geral: {text}", text_color=ACCENT if own else MUTED)
            gear.configure(text_color=ACCENT if own else TEXT)

    def close_kill(self):
        if self.kill_win:
            self.kill_win.destroy()
            self.kill_win = None

    def edit_kill(self, n, kill):
        """Janelinha com estilo, quem aparece, centralização, FOV e zoom de uma kill. As escolhas valem na hora."""
        self.close_kill()
        chosen = self.kill_options.setdefault(self.kills_key, {})
        ticks = [tick for tick, *_ in self.kill_rows]
        win = self.kill_win = ctk.CTkToplevel(self, fg_color=BG)
        win.withdraw()
        win.iconbitmap(ICON)
        dress(win)
        win.title(f"Opções da kill {n}")
        win.resizable(False, False)
        win.transient(self)
        win.protocol("WM_DELETE_WINDOW", self.close_kill)
        win.bind("<Escape>", lambda _: self.close_kill())
        ctk.CTkLabel(win, text=f"{n}.  {kill.victim}  ({kill.weapon})", text_color=TEXT, font=(FONT, 14, "bold")).pack(
            anchor="w", padx=16, pady=(12, 6))

        def own():
            return chosen.get(kill.tick, {})

        def put(name, value):
            """Guarda uma opção desta kill; None volta a seguir o geral."""
            options = {k: v for k, v in own().items() if k != name}
            if value is not None:
                options[name] = value
            if options.get("style", camera.AUTO) not in self.styles_for(options.get("who", self.who.get())):
                del options["style"]
                style.set(SAME)
            chosen.pop(kill.tick, None)
            if options:
                chosen[kill.tick] = options
            self.last_kill = (self.kills_key, kill.tick)
            changed()

        def changed():
            show()
            self.refresh_kill_rows()
            if self.clips and not self.busy:
                self.status.set("Kill alterada. Clique em Criar e assistir para refazer os clipes.")

        def show():
            fov = own().get("fov")
            track_card.pack_forget()
            fov_card.pack_forget()
            if self.uses_track(own()):  # este estilo tem FOV e zoom próprios
                show_track()
                track_card.pack(fill="x", padx=16, after=who_card)
            else:
                fov_card.pack(fill="x", padx=16, after=who_card)
                places, spot = self.places(own()), self.place_of(own())
                pad.set(spot, places)
                where.configure(text=self.place_text(spot, places), text_color=TEXT if places else FAINT)
            about(self.kill_style(own()))
            allowed = self.styles_for(own().get("who", self.who.get()))
            for button, name in zip(grid.winfo_children(), names):
                free = name == SAME or name in allowed
                button.configure(state="normal" if free else "disabled", border_color=MUTED if free else LINE)
            fov_text.configure(text=f"{fov}" if fov else f"{round(self.fov.get())} (geral)", text_color=ACCENT if fov else TEXT)
            # a visão do jogador não tem câmera para mudar, a Sequência tem um FOV por plano, e o Corpo caindo já centraliza
            free = self.kill_style(own()) not in (*camera.POVS, camera.SEQUENCE)
            slider.configure(state="normal" if free else "disabled", progress_color=BLUE if free else LINE,
                             button_color=ACCENT if free else FAINT, button_hover_color="#ffffff" if free else FAINT)
            reset.configure(state="normal" if fov and free else "disabled")
            fov_name.configure(text_color=TEXT if free else FAINT)
            if not free:
                fov_text.configure(text_color=FAINT)
            for mark in marks:
                mark.configure(state="normal" if free else "disabled", fg_color=BLUE if free else LINE,
                               border_color=MUTED if free else LINE)
            free = free and not self.uses_track(own())
            center.configure(state="normal" if free else "disabled", progress_color=BLUE if free else LINE,
                             button_color=knob if free else FAINT)

        def about(style):
            view.show(style)
            help_text.configure(text=f"{style.split(' (')[0]}\n{camera.HELP[style]}")

        def pick_all():
            options = own()
            chosen.clear()
            if options:
                chosen.update({tick: dict(options) for tick in ticks})
            changed()

        card = self._card(win, "Estilo")
        card.pack(fill="x", padx=16)
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=14)
        style = ctk.StringVar(value=own().get("style", SAME))
        names = [SAME, *camera.STYLES]
        half = (len(names) + 1) // 2
        for i, name in enumerate(names):
            ctk.CTkRadioButton(grid, text=name, value=name, variable=style, text_color=TEXT, font=(FONT, 12), height=24,
                               command=lambda: put("style", None if style.get() == SAME else style.get()),
                               fg_color=BLUE, hover_color=BLUE_HOVER, border_color=MUTED, radiobutton_width=16,
                               radiobutton_height=16, text_color_disabled=FAINT, border_width_unchecked=2, border_width_checked=5, width=210).grid(
                row=i % half, column=i // half, sticky="w", pady=1)
        for button, name in zip(grid.winfo_children(), names):  # passar o mouse no nome já mostra a prévia
            button.bind("<Enter>", lambda _, name=name: about(self.kill_style({k: v for k, v in own().items() if k != "style"}) if name == SAME else name))
        grid.bind("<Leave>", lambda _: about(self.kill_style(own())))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(6, 10))
        view = Player(row)
        view.pack(side="left")
        help_text = ctk.CTkLabel(row, text="", text_color=MUTED, font=(FONT, 12), justify="left", anchor="nw",
                                 wraplength=220)
        help_text.pack(side="left", fill="both", expand=True, padx=(12, 0))

        card = who_card = self._card(win, "Quem aparece")
        card.pack(fill="x", padx=16, pady=8)
        whos = {SAME: None, camera.KILLER: camera.KILLER, camera.VICTIMS: camera.VICTIMS, camera.BOTH: camera.BOTH,
                SKIP: camera.NOBODY}
        who = self._menu(card, list(whos), next(t for t, v in whos.items() if v == own().get("who")),
                         lambda text: put("who", whos[text]), width=420)
        who.pack(padx=14, pady=(0, 6))
        center = self._switch(card, "Manter o jogador no centro da tela", own().get("center"))
        center.configure(command=lambda: put("center", True if center.get() else None))
        center.pack_configure(pady=(2, 10))

        track_card = self._card(win, "Corpo caindo: câmera e zoom")
        show_track = self._track_panel(track_card, lambda: own().get("track", self.track), lambda track: put("track", track))
        fov_card = self._card(win, "Câmera e FOV")
        both = ctk.CTkFrame(fov_card, fg_color="transparent")
        both.pack(fill="x", padx=14)
        pad = Pad(both, None, lambda spot: put("track", replace(own().get("track", self.track), spot=spot)))
        pad.pack(side="left", anchor="n")
        card = ctk.CTkFrame(both, fg_color="transparent")
        card.pack(side="left", fill="both", expand=True, padx=(14, 0))
        where = ctk.CTkLabel(card, text="", text_color=TEXT, font=(FONT, 13, "bold"), anchor="w", height=18)
        where.pack(fill="x")
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", pady=(5, 3))
        slider = ctk.CTkSlider(card, from_=30, to=120, number_of_steps=90, progress_color=BLUE, fg_color=LINE, height=16,
                               button_color=ACCENT, button_hover_color="#ffffff", command=lambda v: put("fov", round(v)))
        slider.set(own().get("fov", self.fov.get()))
        slider.pack(fill="x", pady=(0, 5))

        def follow():
            slider.set(self.fov.get())
            put("fov", None)
        reset = self._button(row, "Usar o geral", follow, width=100, height=26)
        reset.pack(side="right")
        fov_name = ctk.CTkLabel(row, text="FOV", text_color=TEXT, font=(FONT, 12), height=18)
        fov_name.pack(side="left")
        fov_text = ctk.CTkLabel(row, text="", font=(FONT, 13, "bold"))
        fov_text.pack(side="left", padx=6)
        ctk.CTkLabel(fov_card, text="Setas: visto de cima, com o jogador olhando para cima. FOV menor = mais zoom; o mínimo é "
                     "50 em Grupo e Inimigos e 60 em Voo.", text_color=MUTED, font=(FONT, 11), justify="left",
                     wraplength=410).pack(anchor="w", padx=14, pady=(6, 8))
        marks = []
        for name, text in (("zoom_in", "Zoom in (fecha até a kill)"), ("zoom_out", "Zoom out (abre até o fim)")):
            mark = ctk.CTkCheckBox(card, text=text, text_color=TEXT, font=(FONT, 12), height=22, corner_radius=2,
                                   checkbox_width=18, checkbox_height=18, border_width=2, fg_color=BLUE,
                                   hover_color=BLUE_HOVER, border_color=MUTED, text_color_disabled=FAINT)
            marks.append(mark)
            if own().get(name):
                mark.select()
            mark.configure(command=lambda mark=mark, name=name: put(name, True if mark.get() else None))
            mark.pack(anchor="w", pady=1)
        knob = center.cget("button_color")
        show()

        ctk.CTkLabel(win, text="Kills próximas com opções diferentes viram clipes separados.", text_color=MUTED,
                     font=(FONT, 11), height=16).pack(anchor="w", padx=16, pady=(8, 0))
        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(8, 14))
        self._button(row, "Usar em todas as kills", pick_all, width=218).pack(side="left")
        self._button(row, "Pronto", self.close_kill, main=True, width=218).pack(side="right")
        # ao lado da engrenagem, sem sair da tela
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        x = min(self.winfo_pointerx() + 16, self.winfo_rootx() + self.winfo_width() - w)
        y = min(self.winfo_pointery() - h // 2, self.winfo_screenheight() - h - 90)
        win.geometry(f"+{max(self.winfo_rootx(), x)}+{max(self.winfo_rooty(), y)}")
        win.deiconify()
        win.after(50, lambda: win.winfo_exists() and (win.lift(), win.focus_force()))

    def _actions_page(self, card):
        c = self.cfg
        self._label(card, "Gravar também estas ações do jogador no round")
        self.marks = {}
        for kind in ACTIONS:
            self.marks[kind] = self._switch(card, kind, kind in c["actions"])
            self.marks[kind].configure(command=self.fill_rounds)
        self.only = self._switch(card, "Listar também rounds com menos de 3 kills", c["few_kills"])
        self.only.configure(command=self.fill_rounds)
        self.only.pack_configure(pady=(14, 4))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(4, 0))
        ctk.CTkLabel(row, text="Câmera no spray", text_color=MUTED, font=(FONT, 12)).pack(side="left")
        self.spray_side = self._menu(row, [camera.FRONT, camera.SIDE], c["spray_side"], width=150)
        self.spray_side.pack(side="right")

    def _aim_page(self, card):
        """Todas as miras desenhadas: clicar escolhe, o X remove, o botão importa a do código copiado."""
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(8, 4))
        self._button(top, "＋  Colar código da mira", self.paste_aim, width=200, height=32).pack(side="right")
        ctk.CTkLabel(top, text="Mira nos clipes em primeira pessoa", text_color=TEXT, font=(FONT, 14, "bold"), anchor="w",
                     height=20).pack(anchor="w")
        ctk.CTkLabel(top, text="A mira do seu CS2 não muda.", text_color=MUTED, font=(FONT, 12), anchor="w",
                     height=16).pack(anchor="w")
        foot = ctk.CTkFrame(card, fg_color="transparent", height=28)
        foot.pack(side="bottom", fill="x", padx=14, pady=(4, 6))
        self.aim_note = ctk.CTkLabel(foot, text="", font=(FONT, 12), anchor="w", height=28)
        self.aim_note.pack(side="left")
        self.aim_undo = self._button(foot, "Desfazer", self.undo_aim, width=90, height=26)
        self.aim_reset = self._button(foot, "Restaurar miras do programa", self.reset_aims, width=200, height=26)
        self.aim_box = ctk.CTkScrollableFrame(card, fg_color="transparent", scrollbar_button_color=LINE,
                                              scrollbar_button_hover_color=MUTED)
        self.aim_box.pack(fill="both", expand=True, padx=(8, 0))
        for i in range(AIM_COLUMNS):
            self.aim_box.grid_columnconfigure(i, weight=1, uniform="mira")
        self.aim = ctk.StringVar(value=self.cfg["aim"])
        self.aim_codes, self.hidden_aims, self.removed_aim = self.cfg["aim_codes"], self.cfg["hidden_aims"], None
        self.aim_cells = {}
        self.show_aims()

    def show_aims(self, note="", color=MUTED):
        """Refaz os quadros que mudaram: as opções, as importadas (a mais nova antes) e as do programa."""
        names = [game.DEMO_AIM, game.MY_AIM, game.NO_AIM, *reversed(self.aim_codes),
                 *(name for name in BUILT_AIMS if name not in self.hidden_aims)]
        for name in [name for name in self.aim_cells if name not in names]:
            self.aim_cells.pop(name).destroy()
        for i, name in enumerate(names):
            if name not in self.aim_cells:
                self.aim_cells[name] = self._aim_cell(name)
            self.aim_cells[name].grid(row=i // AIM_COLUMNS, column=i % AIM_COLUMNS, sticky="nsew", padx=5, pady=5)
        self.pick_aim(self.aim.get() if self.aim.get() in names else game.DEMO_AIM)
        self.aim_note.configure(text=note, text_color=color)
        self.aim_undo.pack_forget()
        self.aim_reset.pack_forget()
        if self.removed_aim:
            self.aim_undo.pack(side="left", padx=(10, 0))
        if self.hidden_aims:
            self.aim_reset.pack(side="right")

    def _aim_cell(self, name):
        cell = ctk.CTkFrame(self.aim_box, fg_color=FIELD, corner_radius=3, border_width=2)
        view = ctk.CTkCanvas(cell, width=164, height=112, bg="#22394d", highlightthickness=0, cursor="hand2")
        view.pack(fill="x", padx=6, pady=(6, 2))
        label = ctk.CTkLabel(cell, text=name, text_color=TEXT, font=(FONT, 12), wraplength=156, height=36)
        label.pack(padx=6, pady=(0, 5))
        for w in (cell, view, label):
            w.bind("<Button-1>", lambda _: self.pick_aim(name))
        view.bind("<Configure>", lambda e: (view.delete("all"), self.draw_aim(view, name, e.width, e.height)))
        if name in game.AIMS:  # as três primeiras são opções, não miras
            ctk.CTkButton(cell, text="✕", width=24, height=24, corner_radius=2, fg_color=NAV, hover_color="#a33b3b",
                          bg_color="#22394d", text_color=TEXT, font=(FONT, 12, "bold"),
                          command=lambda: self.remove_aim(name)).place(relx=1, x=-10, y=10, anchor="ne")
        return cell

    def pick_aim(self, name):
        self.aim.set(name)
        for other, cell in self.aim_cells.items():
            cell.configure(border_color=ACCENT if other == name else CARD)

    def paste_aim(self):
        """Importa a mira do código que está copiado e já a salva."""
        try:
            code = miras.find(self.clipboard_get())
        except tk.TclError:  # nada copiado, ou não é texto
            code = None
        if not code:
            self.show_aims("Não há um código de mira copiado. Copie o código (CS… ou CSGO-…) e clique de novo.", WARN)
            return
        try:
            aim = miras.decode(code)
        except ValueError as e:
            self.show_aims(str(e), WARN)
            return
        name = next((name for name, c in self.aim_codes.items() if c == code), None)
        note = "Essa mira já estava no programa."
        if not name:
            # um nome já usado não volta, para uma gravação em andamento não trocar de mira
            name = next(x for x in (f"Importada {i}" for i in itertools.count(1)) if x not in game.AIMS)
            game.AIMS[name], self.aim_codes[name] = aim, code
            note = f"{name}: salva e escolhida."
            if aim.get("classic"):
                note = f"{name}: salva. O código é do CS:GO; no CS2 a mira fica parecida, não idêntica."
        self.removed_aim = None
        self.aim.set(name)
        self.show_aims(note, ACCENT)
        self.aim_box._parent_canvas.yview_moveto(0)
        self.save_config()

    def remove_aim(self, name):
        self.removed_aim = name, self.aim_codes.get(name), list(self.aim_codes), self.aim.get() == name
        if name in self.aim_codes:
            del self.aim_codes[name]
        else:
            self.hidden_aims.append(name)
        self.show_aims(f"{name}: removida.")
        self.save_config()

    def undo_aim(self):
        name, code, order, chosen = self.removed_aim
        if code:
            self.aim_codes[name] = code
            for other in order[order.index(name) + 1:]:  # volta ao lugar em que estava
                if other in self.aim_codes:
                    self.aim_codes[other] = self.aim_codes.pop(other)
        elif name in self.hidden_aims:
            self.hidden_aims.remove(name)
        self.removed_aim = None
        if chosen:
            self.aim.set(name)
        self.show_aims(f"{name}: de volta.")
        self.save_config()

    def reset_aims(self):
        self.hidden_aims.clear()
        if self.removed_aim and not self.removed_aim[1]:
            self.removed_aim = None
        self.show_aims("As miras do programa voltaram.")
        self.save_config()

    def draw_aim(self, view, name, width, height):
        """Desenha a mira ampliada; as muito grandes, só até caber no quadro."""
        a = game.AIMS.get(name)
        x, y = width // 2, height // 2
        if not a:
            text = {game.DEMO_AIM: "a de cada\njogador", game.MY_AIM: "a do\nseu CS2"}
            view.create_text(x, y, text=text.get(name, "sem mira"), fill="#ffffff", font=(FONT, 12), justify="center")
            return
        hexa = lambda *c: "#%02x%02x%02x" % c
        full = a["a"] / 255  # a transparência, misturada com a cor do fundo
        color = hexa(*(round(v * full + back * (1 - full)) for v, back in zip((a["r"], a["g"], a["b"]), (34, 57, 77))))
        ring = a["style"] in (1, 3)
        reach = max(a["gap"] + a["length"] * 1.2, a["thickness"] / 2, 3 if ring else 1)
        k = min(4 * 1080 / a.get("screen", 1080), (height / 2 - 6) / reach)
        w = max(a["thickness"], 0) * k / 2
        edge = hexa(a.get("outline_r", 0), a.get("outline_g", 0), a.get("outline_b", 0))
        border = dict(outline=edge, width=2) if a["outline"] else dict(width=0)
        near, far = a["gap"] * k + w * (a["gap"] == 0), (a["gap"] + a["length"] * 1.2) * k
        if ring:
            view.create_oval(x - 3 * k, y - 3 * k, x + 3 * k, y + 3 * k, outline=color, width=k)
        elif a["style"] != 6 and a["length"]:
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                if a["t"] and dy == -1:
                    continue
                x0, x1 = sorted((x + dx * near - abs(dy) * w, x + dx * far + abs(dy) * w))
                y0, y1 = sorted((y + dy * near - abs(dx) * w, y + dy * far + abs(dx) * w))
                view.create_rectangle(x0, y0, x1, y1, fill=color, **border)
        if a["dot"] or a["style"] == 6:
            view.create_rectangle(x - w, y - w, x + w, y + w, fill=color, **border)

    def marked(self):
        return [kind for kind, switch in self.marks.items() if switch.get()]

    def _video_page(self, card):
        c = self.cfg
        self._label(card, "Pasta dos vídeos")
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=14)
        self.folder = ctk.CTkEntry(row, fg_color=FIELD, border_color=LINE, text_color=TEXT, corner_radius=2,
                                   font=(FONT, 12), width=280)
        self.folder.insert(0, c["folder"])
        self.folder.pack(side="left")
        self._button(row, "Escolher", self.choose_folder, width=82).pack(side="right")
        self.move_btn = self._button(card, "Mover todos os vídeos para outra pasta", self.move_videos, width=372, height=30)
        self.move_btn.pack(padx=14, pady=(8, 0))
        self.move_note = ctk.CTkLabel(card, text="Os próximos vídeos também vão para a pasta nova.", text_color=MUTED, font=(FONT, 12),
                                      justify="left", anchor="w", wraplength=360)
        self.move_note.pack(fill="x", padx=14, pady=(2, 0))
        self._label(card, "Quadros por segundo (FPS)")

        def rate(text, value):
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=14, pady=2)
            ctk.CTkLabel(row, text=text, text_color=TEXT, font=(FONT, 12)).pack(side="left")
            m = self._menu(row, FPS, value, width=120, height=26)
            m.pack(side="right")
            return m
        self.fps = rate("Campaths", c["fps"])
        self.fps_pov = rate("POV e fake POV", c["fps_pov"])
        self.fps_trans = rate("Transições", c["fps_trans"])
        ctk.CTkLabel(card, text="O campath que entra no POV é um vídeo só e usa o FPS dos campaths.\n"
                                "Acima de 120 FPS a gravação demora mais e o arquivo cresce; serve para câmera lenta.\n"
                                "O tamanho do vídeo é a resolução da aba Gráficos; no fake POV, 1280x960.",
                     text_color=MUTED, font=(FONT, 12), justify="left", wraplength=360).pack(anchor="w", padx=14, pady=12)

    def _feed_page(self, card):
        """As cores do killfeed, com uma amostra que muda junto."""
        self.feed = dict(self.cfg["feed"])
        self.feed_view = ctk.CTkCanvas(card, height=64, bg="#22394d", highlightthickness=0)
        self.feed_view.pack(fill="x", padx=14, pady=(8, 6))
        self.feed_view.bind("<Configure>", lambda _: self.show_feed())
        self.feed_gun, self.feed_mask, self.feed_image = None, None, None  # SVG da AK, e a forma dela no tamanho da amostra
        self.feed_view.bind("<Map>", lambda _: self.load_gun(), add="+")
        self.feed_rows = {}
        for key, (text, _) in game.FEED.items():
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=14, pady=2)
            ctk.CTkLabel(row, text=text, text_color=TEXT, font=(FONT, 12), height=26).pack(side="left")
            back = self._button(row, "Padrão", lambda key=key: self.set_feed(key), width=62, height=24)
            back.pack(side="right")
            swatch = ctk.CTkButton(row, text="", width=100, height=24, corner_radius=2, border_width=1, border_color=LINE,
                                   font=(FONT, 11, "bold"), command=lambda key=key: self.pick_feed(key))
            swatch.pack(side="right", padx=8)
            self.feed_rows[key] = swatch, back
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=2)
        ctk.CTkLabel(row, text="Opacidade do fundo", text_color=TEXT, font=(FONT, 12), height=26).pack(side="left")
        self.feed_percent = ctk.CTkLabel(row, text="", text_color=TEXT, font=(FONT, 12, "bold"), width=42, anchor="e")
        self.feed_percent.pack(side="right")
        self.feed_opacity = ctk.CTkSlider(row, from_=0, to=100, number_of_steps=100, width=125, progress_color=BLUE,
                                          fg_color=LINE, button_color=ACCENT, button_hover_color="#ffffff",
                                          command=lambda v: self.set_feed("opacity", round(v)))
        self.feed_opacity.pack(side="right")
        ctk.CTkLabel(card, text="Vale para assistir e gravar. A opacidade só muda com uma cor de fundo escolhida.",
                     text_color=MUTED, font=(FONT, 11), justify="left", wraplength=365).pack(anchor="w", padx=14, pady=(4, 0))
        self.show_feed()

    def load_gun(self):
        """Busca o ícone da AK nos arquivos do CS2, na primeira vez que a amostra aparece."""
        if self.feed_gun is not None:
            return
        self.feed_gun = ""  # já procurando

        def work():
            cs2 = game.find_cs2()
            file = demos.weapon("ak47", cs2 and cs2.parents[2] / "csgo")
            svg = file.read_text(encoding="utf8") if file else ""
            self.jobs.put(lambda: show(svg))

        def show(svg):
            self.feed_gun = svg
            self.show_feed()
        threading.Thread(target=work, daemon=True).start()

    def pick_feed(self, key):
        color = colorchooser.askcolor(self.feed.get(key, game.FEED[key][1]), parent=self.options, title=game.FEED[key][0])[1]
        if color:
            self.set_feed(key, color)

    def set_feed(self, key, value=None):
        """Troca uma cor do killfeed; None volta à do jogo."""
        self.feed = {k: v for k, v in self.feed.items() if k != key} | ({key: value} if value is not None else {})
        self.show_feed()
        if self.game and self.game.sock and not self.busy:  # com o CS2 aberto, muda na hora
            self.game.feed = self.feed
            try:
                self.game.command(*game.feed_lines(self.feed))
            except game.GameError:
                pass  # o jogo foi fechado; vale na próxima abertura

    def show_feed(self):
        color = {key: self.feed.get(key, usual) for key, (_, usual) in game.FEED.items()}
        for key, (swatch, back) in self.feed_rows.items():
            mine, light = key in self.feed, sum(bytes.fromhex(color[key][1:])) > 380
            swatch.configure(fg_color=color[key], hover_color=color[key], text=color[key] if mine else "do jogo",
                             text_color="#000000" if light else "#ffffff")
            back.configure(state="normal" if mine else "disabled")
        share = self.feed.get("opacity", 85) if "back" in self.feed else 85
        self.feed_opacity.set(share)
        self.feed_opacity.configure(state="normal" if "back" in self.feed else "disabled")
        self.feed_percent.configure(text=f"{share}%", text_color=TEXT if "back" in self.feed else DIM)
        view = self.feed_view
        view.delete("all")
        y, x = view.winfo_height() / 2, view.winfo_width() / 2
        font = (FONT, 11, "bold")
        half = view.winfo_width() * 0.45
        mix = "#%02x%02x%02x" % tuple(round(a * share / 100 + b * (1 - share / 100))
                                      for a, b in zip(bytes.fromhex(color["back"][1:]), (34, 57, 77)))
        view.create_rectangle(x - half, y - 17, x + half, y + 17, fill=mix, outline=color["border"], width=2)
        view.create_text(x - half + 14, y, text="Quem matou", fill=color["killer"], font=font, anchor="w")
        view.create_text(x + half - 14, y, text="Quem morreu", fill=color["victim"], font=font, anchor="e")
        k = view.winfo_width() / 370
        if self.feed_gun and k > 0.3:
            high = round(22 * k)
            if self.feed_mask is None or len(self.feed_mask) != high:
                self.feed_mask = silhouette(self.feed_gun, high)
            self.feed_image = stamp(view, self.feed_mask, color["icons"], mix)
            view.create_image(x, y, image=self.feed_image)
            return
        # sem o ícone do CS2, uma arma simples: cano, corpo, pente e coronha
        for a, b, c, d in ((-26, -3, 26, 0), (-14, -6, 10, 3), (-6, 3, 0, 10), (12, -3, 26, 5)):
            view.create_rectangle(x + a * k, y + b * k, x + c * k, y + d * k, fill=color["icons"], width=0)

    def _record_card(self, parent):
        card = self._card(parent, "3. Assista e grave")
        icons = ctk.CTkFrame(card, fg_color="transparent")
        icons.place(relx=1, x=-14, y=7, anchor="ne")
        icon = dict(width=30, height=26, corner_radius=2, font=(ICONS, 14), text_color=ACCENT, text_color_disabled="#56636f",
                    fg_color=SOFT, hover_color=SOFT_HOVER)
        self.reset_btn = ctk.CTkButton(icons, text="\ue777", command=self.reset_clips, **icon)
        self.reset_btn.pack(side="right")
        self.remove_btn = ctk.CTkButton(icons, text="\ue74d", command=self.remove_clip, **icon)
        self.remove_btn.pack(side="right", padx=(0, 6))
        for button, text in ((self.remove_btn, "Tirar da lista o clipe selecionado (tecla Delete)."),
                             (self.reset_btn, "Voltar a lista ao padrão: os clipes removidos voltam e os ajustes escritos saem.")):
            button.bind("<Enter>", lambda _, text=text: self.adjust_note.configure(text=text, text_color=TEXT), add="+")
            button.bind("<Leave>", lambda _: self.show_adjust(), add="+")
        # os botões entram antes, presos embaixo: em janela pequena quem encolhe é a tabela
        self.folder_btn = self._button(card, "Abrir pasta dos vídeos", self.open_folder)
        self.folder_btn.pack(side="bottom", fill="x", padx=14, pady=(0, 14))
        self.stop_btn = self._button(card, "Parar gravação", self.stop)  # só aparece gravando
        self.rec_all_btn = self._button(card, "●  Gravar todos os clipes", lambda: self.record(True), main=True, height=40)
        self.rec_all_btn.pack(side="bottom", fill="x", padx=14, pady=(0, 8))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=14, pady=(0, 8))
        self.play_btn = self._button(row, "Assistir", self.play, width=166)
        self.play_btn.pack(side="left", fill="x", expand=True, padx=(0, 5))
        self.rec_btn = self._button(row, "Gravar só este", lambda: self.record(False), width=166)
        self.rec_btn.pack(side="right", fill="x", expand=True, padx=(5, 0))
        self._adjust_box(card)
        self.clip_table = self._table(card, 3, n=("#", 26), player=("Jogador", 88), style=("Estilo", 158),
                                      secs=("Tempo", 54))
        self.clip_table.bind("<Double-1>", lambda e: self.play() if self.clip_table.identify_row(e.y) else None)
        self.clip_table.bind("<<TreeviewSelect>>", lambda _: self.show_adjust())
        self.clip_table.bind("<Delete>", lambda _: self.remove_clip())
        return card

    def _fit_height(self, event):
        """Em janela baixa esconde o que é dispensável, para a lista de clipes caber."""
        if event.widget is not self or not hasattr(self, "adjust_title"):
            return
        compact = event.height / ctk.ScalingTracker.get_window_scaling(self) < 770
        if compact == self.compact:
            return
        self.compact = compact
        if compact:
            for item in (self.style_help, self.folder_btn, self.adjust_title):
                item.pack_forget()
        else:
            self.style_help.pack(fill="x", padx=14, pady=(8, 2), before=self.create_btn)
            self.folder_btn.pack(side="bottom", fill="x", padx=14, pady=(0, 14), before=self.rec_all_btn)
            self.adjust_title.pack(anchor="w", before=self.adjust_row)

    def _adjust_box(self, card):
        """O que melhorar no clipe selecionado, escrito com as palavras do usuário."""
        box = ctk.CTkFrame(card, fg_color="transparent")
        box.pack(side="bottom", fill="x", padx=14, pady=(0, 10))
        self.adjust_title = ctk.CTkLabel(box, text="O que melhorar neste clipe?", text_color=TEXT, font=(FONT, 12, "bold"), height=18)
        self.adjust_title.pack(anchor="w")
        row = self.adjust_row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", pady=(4, 0))
        self.undo_btn = self._button(row, "Desfazer", self.undo_adjust, width=76, height=30)
        self.undo_btn.pack(side="right")
        self.adjust_btn = self._button(row, "Ajustar", self.adjust, width=70, height=30)
        self.adjust_btn.pack(side="right", padx=6)
        self.request = ctk.CTkEntry(row, fg_color=FIELD, border_color=LINE, border_width=1, text_color=TEXT, corner_radius=2,
                                    font=(FONT, 12), height=30, placeholder_text="O que melhorar neste clipe?",
                                    placeholder_text_color=MUTED)
        self.request.pack(side="left", fill="x", expand=True)
        self.request.bind("<Return>", lambda _: self.adjust())
        self.adjust_note = ctk.CTkLabel(box, text="", text_color=MUTED, font=(FONT, 11), justify="left", anchor="nw",
                                        wraplength=335, height=30)
        self.adjust_note.pack(fill="x", pady=(4, 0))

    def selected_clip(self):
        sel = self.clip_table.selection()
        return int(sel[0]) if sel else None

    def show_adjust(self, note=None, color=MUTED):
        i = self.selected_clip()
        past = self.changes.get(i)
        warning = "" if past or i is None else self.clips[i][0].note
        self.adjust_note.configure(text=note or warning or (past[-1][2] if past else "Ex.: " + "; ".join(ajustes.EXAMPLES[:4])),
                                   text_color=WARN if warning and not note else color)
        self.adjust_btn.configure(state="disabled" if self.busy or i is None else "normal")
        self.undo_btn.configure(state="disabled" if self.busy or not past else "normal")
        self.remove_btn.configure(state="disabled" if self.busy or i is None else "normal")
        same = len(self.clips) == len(self.first_clips) and all(a[0] is b[0] for a, b in zip(self.clips, self.first_clips))
        self.reset_btn.configure(state="disabled" if self.busy or same else "normal")

    def remove_clip(self):
        """Tira o clipe selecionado da lista; os outros não mudam."""
        i = self.selected_clip()
        if self.busy or i is None:
            return
        clip = self.clips.pop(i)[0]
        for saved in (self.changes, self.tweaks):  # os de baixo sobem uma posição
            moved = {n - (n > i): v for n, v in saved.items() if n != i}
            saved.clear()
            saved.update(moved)
        self.fill_clips(min(i, len(self.clips) - 1))
        self.status.set(f"Clipe removido da lista: {clip.style}, {clip.player}.")

    def reset_clips(self):
        """A lista como o programa a criou: com os clipes removidos e sem os ajustes escritos."""
        if self.busy or not self.first_clips:
            return
        if any(self.changes.values()) and not messagebox.askyesno(
                "Campath Automático", "Voltar a lista ao padrão? Os ajustes escritos nos clipes serão perdidos."):
            return
        self.clips, self.changes, self.tweaks = list(self.first_clips), {}, {}
        for clip, file, _ in self.clips:
            if not clip.pov_only:  # um ajuste pode ter trocado o arquivo
                file.write_text(clip.to_xml(self.demo.time_offset), encoding="utf8")
        self.fill_clips()
        self.status.set("Lista de clipes de volta ao padrão.")

    def adjust(self):
        i, text = self.selected_clip(), self.request.get().strip()
        if self.busy or i is None or not text or not self.geo:
            return
        clip, file, fov = self.clips[i]
        if clip.recipe is None:
            self.show_adjust("Esse clipe é a visão do jogador: não há câmera para ajustar.", "#ffb36b")
            return
        old = self.tweaks.get(i, ajustes.Tweak())
        new, done, lost = ajustes.parse(text, old, [st for st in camera.STYLES if st not in (camera.AUTO, *camera.POVS)])
        if new == old:
            self.show_adjust(("Isso já está no limite: " + "; ".join(done)) if done else
                             "Não entendi. Tente assim: " + "; ".join(ajustes.EXAMPLES[1:7]), "#ffb36b")
            return
        demo, geo = self.demo, self.geo

        def work():
            self.log("Refazendo o clipe com o ajuste...")
            error = None
            for part in (1, 0.6, 0.3):  # se inteiro não couber no lugar, aplica o quanto der
                wanted = ajustes.between(old, new, part)
                try:
                    made = camera.remake(demo, geo, clip, wanted)
                except ValueError as e:
                    error = error or e
                    continue
                file.write_text(made.to_xml(demo.time_offset), encoding="utf8")
                return made, wanted, part
            raise ValueError(f"Não deu para aplicar. {error}")

        def finished(result):
            made, wanted, part = result
            if self.same_clip(made, clip):
                self.show_adjust("Entendi (" + "; ".join(done) + "), mas isso não muda nada neste estilo.", "#ffb36b")
                return
            note = "Entendi: " + "; ".join(done)
            if part < 1:
                note += f". Só coube {round(part * 100)}% disso sem atravessar paredes"
            if lost:
                note += ". Não entendi: " + "; ".join(f"“{x}”" for x in lost)
            self.changes.setdefault(i, []).append((clip, old, note))
            self.tweaks[i], self.clips[i] = wanted, (made, file, fov)
            self.request.delete(0, "end")
            self.fill_clips(i)
            self.play()

        def failed(error):
            self.status.set("O clipe ficou como estava.")
            self.show_adjust(str(error), "#ff7b7b")
        self.run(work, finished, failed)

    @staticmethod
    def same_clip(a, b):
        return (a.start_tick, a.end_tick, a.style, len(a.ticks)) == (b.start_tick, b.end_tick, b.style, len(b.ticks)) and all(
            abs(x - y).max() < limit for x, y, limit in ((a.pos, b.pos, 12), (a.angles, b.angles, 1.5), (a.fov, b.fov, 0.5))) \
            and (a.roll is None or b.roll is None or abs(a.roll - b.roll).max() < 0.2)

    def undo_adjust(self):
        i = self.selected_clip()
        if self.busy or not self.changes.get(i):
            return
        clip, tweak, _ = self.changes[i].pop()
        _, file, fov = self.clips[i]
        file.write_text(clip.to_xml(self.demo.time_offset), encoding="utf8")
        self.tweaks[i], self.clips[i] = tweak, (clip, file, fov)
        self.fill_clips(i)
        self.play()

    # ---- configurações -----------------------------------------------------
    def load_config(self):
        cfg = dict(who=camera.KILLER, style=camera.AUTO, few_kills=False, fov=90, zoom=False, with_campaths=True, with_pov=True, with_fake=False, with_enemies=False, hide_hud=True, draw=False,
                   actions=[], track=[None, True, 1.0], spots={}, spray_side=camera.FRONT, aim=game.DEMO_AIM, aim_codes={}, hidden_aims=[],
                   other_demos=[], demo_tags={}, pov_tags={}, pov_demos={}, pov_kills={}, demo_period="Todas", demo_order="Mais recentes",
                   folder=str(Path.home() / "Videos" / "Campaths"), fps="60", fps_pov="", fps_trans="", feed={}, size="1920x1080",
                   graphics={}, light=90, contrast="Ligado")
        try:
            saved = json.loads(CONFIG.read_text(encoding="utf8"))
            cfg.update({k: v for k, v in saved.items() if k in cfg and type(v) is type(cfg[k])})
        except (OSError, ValueError, AttributeError):
            pass
        cfg["fov"] = min(120, max(30, cfg["fov"]))
        if cfg["style"].startswith("POV das kills"):  # nome antigo
            cfg["style"] = camera.POV_ONLY
        if str(cfg["style"]).startswith(("Queda da vítima", "Corpo caindo")):
            cfg["style"] = camera.TRACK
        try:
            spot, zoom, speed = cfg["track"]
            cfg["track"] = [spot if spot in camera.SPOTS else None, bool(zoom), min(3.0, max(0.33, float(speed)))]
        except (TypeError, ValueError):
            cfg["track"] = [None, True, 1.0]
        cfg["spots"] = {st: spot for st, spot in cfg["spots"].items() if spot in camera.PLACES.get(st, ())}
        cfg["pov_demos"] = {k: v for k, v in cfg["pov_demos"].items() if isinstance(v, str)}
        cfg["pov_kills"] = {k: v for k, v in cfg["pov_kills"].items() if isinstance(v, list) and all(
            isinstance(x, list) and len(x) == 2 and isinstance(x[0], (int, float)) and isinstance(x[1], str) for x in v)}
        cfg["other_demos"] = [p for p in cfg["other_demos"] if isinstance(p, str)]
        if cfg["demo_period"] not in PERIODS:
            cfg["demo_period"] = "Todas"
        if cfg["demo_order"] not in ORDERS:
            cfg["demo_order"] = "Mais recentes"
        if cfg["style"] not in camera.STYLES:
            cfg["style"] = next(iter(camera.STYLES))
        if cfg["who"] not in (camera.KILLER, camera.VICTIMS, camera.BOTH, camera.NOBODY):
            cfg["who"] = camera.KILLER
        if cfg["spray_side"] not in (camera.FRONT, camera.SIDE):
            cfg["spray_side"] = camera.FRONT
        codes, cfg["aim_codes"] = cfg["aim_codes"], {}
        for name, code in codes.items():
            try:
                aim = miras.decode(code)
            except (TypeError, ValueError):
                continue
            if name not in BUILT_AIMS:
                game.AIMS[name], cfg["aim_codes"][name] = aim, code
        cfg["hidden_aims"] = [name for name in BUILT_AIMS if name in cfg["hidden_aims"]]
        if cfg["aim"] not in (game.DEMO_AIM, game.MY_AIM, game.NO_AIM, *game.AIMS):
            cfg["aim"] = game.DEMO_AIM
        if cfg["size"] not in graphics.SIZES:
            cfg["size"] = "1920x1080"
        if cfg["fps"] not in FPS:
            cfg["fps"] = "60"
        for key in ("fps_pov", "fps_trans"):  # antes havia um FPS só
            if cfg[key] not in FPS:
                cfg[key] = cfg["fps"]
        feed = cfg["feed"]
        cfg["feed"] = {k: v for k, v in feed.items() if k in game.FEED and re.fullmatch("#[0-9a-fA-F]{6}", str(v))}
        if isinstance(feed.get("opacity"), int):
            cfg["feed"]["opacity"] = min(100, max(0, feed["opacity"]))
        g = cfg["graphics"]
        if set(g) != set(graphics.OPTIONS) or any(g[o] not in levels for o, levels in graphics.OPTIONS.items()):
            cfg["graphics"] = {}
        cfg["light"] = min(150, max(0, cfg["light"]))
        if cfg["contrast"] not in graphics.CONTRAST:
            cfg["contrast"] = "Ligado"
        return cfg

    def save_config(self):
        cfg = dict(who=self.who.get(), style=self.style.get(), fov=round(self.fov.get()), zoom=bool(self.zoom.get()),
                   with_campaths=bool(self.with_campaths.get()), with_pov=bool(self.with_pov.get()), with_fake=bool(self.with_fake.get()), with_enemies=bool(self.with_enemies.get()), actions=self.marked(), spray_side=self.spray_side.get(),
                   aim=self.aim.get(), aim_codes=self.aim_codes, hidden_aims=self.hidden_aims,
                   other_demos=self.other_demos, demo_tags=self.demo_tags.saved, pov_tags=self.pov_tags.saved, pov_demos=self.pov_demos, pov_kills=self.pov_kills, demo_period=self.demo_period.get(), demo_order=self.demo_order.get(), track=[self.track.spot, self.track.zoom, self.track.speed], spots=self.spots, few_kills=bool(self.only.get()),
                   hide_hud=bool(self.hide_hud.get()), draw=bool(self.draw.get()), folder=self.folder.get(),
                   fps=self.fps.get(), fps_pov=self.fps_pov.get(), fps_trans=self.fps_trans.get(), feed=self.feed, size=self.screen_size.get(),
                   graphics=self.graphics_choice() if self.look() else {}, light=round(self.light.get()),
                   contrast=self.contrast.get())
        CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf8")

    def close(self):
        if (self.busy or self.getter) and not messagebox.askyesno("Campath Automático", parent=self.opening.win if self.state() == "withdrawn" else self, message="Ainda há uma tarefa em andamento. Fechar?"):
            return
        self.cancel.set()
        self.get_cancel.set()
        self.save_config()
        for win in (self, self.opening.win):  # some na hora; o CS2 leva alguns segundos para fechar
            win.withdraw()
        self.update()
        if self.getter:  # apaga a demo que ficou pela metade
            self.getter.join(5)
        if self.game:
            self.game.close()
            if self.worker and self.worker.is_alive():  # sem o jogo, a gravação para e apaga os arquivos temporários
                self.worker.join(5)
        self.destroy()

    # ---- trabalho em segundo plano --------------------------------------
    def run(self, work, done=None, failed=None):
        if self.busy:
            return
        self.cancel.clear()
        self.set_busy(True)

        def target():
            try:
                result = work()
                self.jobs.put(lambda: self.finish(done, result))
            except Exception as e:
                if not isinstance(e, (game.GameError, mapgeo.MapError, ValueError)):
                    traceback.print_exc()
                self.jobs.put(lambda e=e: self.finish(failed or self.fail, e))
        self.worker = threading.Thread(target=target, daemon=True)
        self.worker.start()

    def finish(self, done, result):
        self.set_busy(False)
        if done:
            done(result)

    def log(self, text):
        def show():
            self.status.set(text)
            self.opening.say(text)
        self.jobs.put(show)

    def step(self, goal, text):
        self.jobs.put(lambda: self.opening.step(goal, text))

    def fail(self, error):
        self.status.set(f"Erro: {error}")
        messagebox.showerror("Campath Automático", str(error) or repr(error))

    def set_busy(self, busy):
        self.busy = busy
        for b in (self.create_btn, self.add_btn, self.play_btn, self.whole_btn, self.moments_btn, self.rec_btn, self.rec_all_btn, self.apply_btn, self.move_btn):
            b.configure(state="disabled" if busy else "normal")
        self.trans_buttons()
        self.show_adjust(self.adjust_note.cget("text"), self.adjust_note.cget("text_color"))
        self.stop_btn.pack_forget()  # só a gravação o mostra

    def poll(self):
        while not self.jobs.empty():
            self.jobs.get()()
        self.after(100, self.poll)

    # ---- antes de tudo: HLAE ----------------------------------------------
    def prepare(self):
        """Confere o HLAE e o FFmpeg; o que faltar é baixado e configurado, com cada passo na barra. Depois pede a demo."""
        def done(result):
            self.hlae, warning = result
            self.after(500, lambda: self.busy or self.back_to_demos(warning))  # dá tempo de ler o resultado
        self.opening.prepare()
        self.run(lambda: preparo.prepare(lambda *a: self.jobs.put(lambda: self.opening.exact(*a))), done,
                 lambda e: self.opening.stuck(str(e) or repr(e)))

    # ---- passo 1: demo ---------------------------------------------------
    def back_to_demos(self, error=None):
        """Da tela de carregamento para a aba Demos."""
        self.opening.hide()
        self.demo_error = error or ""
        self.show_page("DEMOS")
        self.come_back()

    def other_demo(self):
        """A segunda demo de uma transição: a janela dela volta sozinha quando a demo abrir."""
        self.trans_win.withdraw()
        self.for_transition = True
        if self.demo:  # o lado desta demo fica reservado; o outro é da próxima que abrir
            path, i = str(self.demo.path), self.side_of_demo()
            i = 0 if i is None else i
            self.side_demos[i] = path
            if self.side_demos[1 - i] != path:
                self.side_demos[1 - i] = None
                self.sides[1 - i] = None
                self.set_transition(None)
        self.show_page("DEMOS")
        self.lift()

    def keep_session(self):
        """Guarda a demo aberta com os clipes e as opções dela; só as duas últimas ficam."""
        if self.demo and self.geo is not None:
            h, path = self.selected_round(), str(self.demo.path)
            self.sessions.pop(path, None)
            self.sessions[path] = dict(demo=self.demo, geo=self.geo, clips=self.clips, first_clips=self.first_clips, kill_options=self.kill_options,
                                       changes=self.changes, tweaks=self.tweaks, last_kill=self.last_kill,
                                       chosen=(h.round, h.steamid) if h else None)
            for old in list(self.sessions)[:-2]:
                del self.sessions[old]

    def other_session(self):
        """A última demo aberta antes desta."""
        now = str(self.demo.path) if self.demo else None
        return next((s for path, s in reversed(self.sessions.items()) if path != now), None)

    def clear_demo(self):
        self.demo = self.geo = None
        self.highlights, self.clips, self.first_clips = [], [], []
        self.kill_options, self.changes, self.tweaks, self.last_kill = {}, {}, {}, None
        self.close_kill()
        self.fill_rounds()
        self.fill_clips()

    def switch_demo(self):
        """Volta para a outra demo já aberta. O CS2 só troca de demo na hora de assistir ou gravar."""
        old = self.other_session()
        if self.busy or not old:
            return
        self.keep_session()
        self.clear_demo()
        self.kill_options, self.changes, self.tweaks, self.last_kill = (
            old[k] for k in ("kill_options", "changes", "tweaks", "last_kill"))
        self.show_demo(old["demo"])
        self.geo, self.clips, self.first_clips = old["geo"], old["clips"], old["first_clips"]
        self.fill_clips()
        for i, h in enumerate(self.shown):
            if (h.round, h.steamid) == old["chosen"]:
                self.table.selection_set(str(i))
                self.table.see(str(i))
        self.fill_kills()
        self.show_page("JOGADAS")
        self.status.set(f"De volta a {self.demo.map}. Escolha a jogada na lista.")
        self.show_transition()

    def choose_demo(self):
        start = self.demo_folder()
        path = filedialog.askopenfilename(
            parent=self, title="Escolha a demo", filetypes=[("Demo do CS2", "*.dem")],
            initialdir=start if start and start.exists() else None)
        if path:
            self.open_demo(path)

    def open_demo(self, path):
        if self.busy:
            self.status.set("Espere a tarefa atual terminar para abrir outra demo.")
            return
        cs2 = game.find_cs2() or self.ask_exe("cs2.exe")
        if not cs2:
            return
        self.keep_session()
        self.clear_demo()
        hide = bool(self.hide_hud.get())
        width, height = map(int, self.screen_size.get().split("x"))
        look, fake = self.look(), self.only_fake()
        # a janela principal dá lugar à de carregamento e volta quando tudo estiver pronto
        choosing = self.for_transition or self.trans_win.state() == "normal"
        self.demo_error = ""
        for win in (self, self.trans_win, self.options, self.gallery):
            if win and win.winfo_exists():
                win.withdraw()
        self.opening.load()
        self.opening.show()

        def read():
            self.step(0.15, "Lendo os rounds e as kills...")
            demo = Demo(path)
            self.step(0.45, "Lendo o movimento dos jogadores...")
            demo.load_tracks()
            self.step(0.55, "Carregando as paredes do mapa...")
            geo = mapgeo.load(demo.map, cs2.parents[2] / "csgo", self.log)
            if geo is None:
                raise game.GameError(f"O mapa {demo.map} não está instalado no CS2, então a demo não pode ser aberta.")
            geo.remove_crossed(*demo.steps())
            if self.game is None:
                self.game = game.Game(self.hlae, cs2)
            self.step(0.75, "Abrindo o CS2...")
            self.game.launch(*self.screen((width, height), fake), look, log=self.log)
            self.step(0.98, "Carregando a demo no CS2...")
            self.game.play_demo(path, hide)
            return demo, geo

        def done(result):
            self.show_demo(result[0])
            self.geo = result[1]
            self.keep_demo(Path(path))
            self.show_page("JOGADAS")
            self.opening.hide()
            self.status.set("Pronto. Escolha uma jogada e clique em Criar e assistir.")
            self.come_back()
            if choosing:
                self.show_transition()

        def failed(error):
            self.for_transition = choosing
            self.demo_label.configure(text="")
            self.back_to_demos(f"Não abri {Path(path).name}: {str(error) or repr(error)}")
        self.run(read, done, failed)

    def keep_demo(self, path):
        """Guarda as demos abertas de outras pastas, para virarem cards também."""
        folder, text = self.demo_folder(), str(path)
        if folder and path.resolve().parent == folder.resolve():
            return
        self.other_demos[:] = [text, *(p for p in self.other_demos if p != text)][:30]
        self.save_config()

    def come_back(self):
        """Mostra a janela principal por cima do CS2, que ocupa a tela toda."""
        self.deiconify()
        self.attributes("-topmost", True)
        self.lift()
        self.focus_force()
        self.after(400, lambda: self.attributes("-topmost", False))

    def ask_exe(self, name):
        path = filedialog.askopenfilename(title=f"Onde está o {name}?", filetypes=[(name, name)])
        return Path(path) if path else None

    def show_demo(self, demo):
        self.demo = demo
        self.highlights = demo.highlights()
        self.demo_label.configure(text=f"{demo.map}\n{self.short(Path(demo.path).stem)}")
        self.players = set()
        self.refresh_players()

    @staticmethod
    def short(name):
        return name if len(name) <= 30 else name[:14] + "…" + name[-14:]

    def demo_players(self):
        """{steamid: nome} de quem matou, morreu ou fez alguma ação na demo."""
        found = {a.steamid: a.player for a in self.demo.actions}
        for k in (k for kills in self.demo.kills_by_round.values() for k in kills):
            found |= {k.victim_id: k.victim, k.attacker_id: k.attacker}
        return {steamid: name for steamid, name in found.items() if steamid in self.demo.tracks}

    def refresh_players(self):
        names = set(self.demo_players().values())
        self.close_players()
        self.player_names = sorted(names, key=str.lower)
        self.players &= names
        self.show_players()
        self.fill_rounds()

    def fill_rounds(self):
        old = self.table.selection()
        old = self.shown[int(old[0])] if old else None
        rows = list(self.highlights)
        if self.only.get() and self.demo:
            known = {(h.round, h.steamid) for h in rows}
            rows += [h for h in self.demo.action_rounds(self.marked()) if (h.round, h.steamid) not in known]
            rows.sort(key=lambda h: h.round)
        self.shown = [h for h in rows if not self.players or h.player in self.players]
        if self.by_kills:  # no empate, continua a ordem dos rounds
            self.shown.sort(key=lambda h: -len(h.kills))
        self.table.delete(*self.table.get_children())
        for i, h in enumerate(self.shown):
            detail = ", ".join(dict.fromkeys(k.weapon for k in h.kills))
            count = {}
            for a in self.demo.actions_of(h):
                count[a.kind] = count.get(a.kind, 0) + 1
            extra = ", ".join(SHORT[k] + (f" x{n}" if n > 1 else "") for k, n in count.items())
            self.table.insert("", "end", iid=str(i), values=(
                h.round, h.player, len(h.kills), "  |  ".join(x for x in (detail, extra) if x)))
            if old and (old.round, old.steamid) == (h.round, h.steamid):
                self.table.selection_set(str(i))
        self.fill_kills()

    # ---- passo 2: campaths -----------------------------------------------
    def add_menu(self):
        """Pergunta de qual kill é o clipe novo; ele entra no fim da lista e os que já existem não mudam."""
        hl = self.selected_round()
        if self.busy or hl is None or self.geo is None:
            self.create()  # avisa o que falta
            return
        menu = self.add_popup = Menu(self, tearoff=False, bg=FIELD, fg=TEXT, activebackground=BLUE, activeforeground="#ffffff",
                                     font=(FONT, 10), borderwidth=0, activeborderwidth=4)
        if len(hl.kills) >= 3:
            for n, k in enumerate(hl.kills, 1):
                menu.add_command(label=f"Kill {n}:  {k.victim}  ({k.weapon})", command=lambda k=k: self.create(True, k))
            menu.add_separator()
        menu.add_command(label="A jogada inteira", command=lambda: self.create(True))
        menu.tk_popup(self.add_btn.winfo_rootx(), self.add_btn.winfo_rooty() + self.add_btn.winfo_height())

    def create(self, keep=False, only=None):
        """Cria os clipes da jogada. `keep` põe os novos no fim da lista em vez de trocar; `only` faz um só, dessa kill."""
        if self.busy:
            return
        sel = self.table.selection()
        if not sel or self.geo is None:
            self.status.set("Escolha uma jogada na lista primeiro." if self.geo else "Escolha a demo e espere ela abrir.")
            return
        hl, demo, geo = self.shown[int(sel[0])], self.demo, self.geo
        who, style, fov, zoom = self.who.get(), self.style.get(), round(self.fov.get()), bool(self.zoom.get())
        with_pov, with_fake, side = bool(self.with_pov.get()), bool(self.with_fake.get()), self.spray_side.get()
        with_enemies = bool(self.with_enemies.get())
        actions = demo.actions_of(hl, self.marked())
        kill_options = {t: dict(o) for t, o in self.kill_options.get((hl.round, hl.steamid), {}).items()}
        first = list(self.first_clips) if keep else []
        if not only and not self.with_campaths.get():  # só os POVs
            who, kill_options, actions = camera.NOBODY, {}, []
            with_pov, with_fake = with_pov and bool(hl.kills), with_fake and bool(hl.kills)
        # nos rounds listados só pelas ações, as kills (menos de 3) não viram campath
        elif len(hl.kills) < 3:
            who, with_pov, with_fake, with_enemies, style = camera.NOBODY, False, False, False, next(iter(camera.STYLES))
        old, used, track = list(self.clips) if keep else [], [], self.track
        spots = dict(self.spots)
        if only:
            own = kill_options.get(only.tick, {})
            if own.get("who", who) == camera.NOBODY:
                own = {**own, "who": camera.KILLER}
            kill_options = {k.tick: {"who": camera.NOBODY} for k in hl.kills}
            kill_options[only.tick] = {"who": who, **own}
            actions, with_pov, with_fake, with_enemies = [], False, False, False
            # o Automático prefere um estilo que essa kill ainda não tem
            used = [c.style for c, *_ in old if any(k.tick == only.tick for k in c.kills or [])]
        else:  # o POV dessa jogada que já está na lista não entra de novo
            mine = [c for c, *_ in old if c.pov_only and c.role == camera.KILLER]
            there = {c.style for c in mine if hl.kills and c.kills and c.kills[0].tick == hl.kills[0].tick}
            with_pov, with_fake = with_pov and camera.POV_ONLY not in there, with_fake and camera.FAKE_POV not in there
            seen = {(c.steamid, c.kills[0].tick) for c, *_ in old if c.pov_only and c.role == camera.VICTIMS}
        campaths = only or bool(self.with_campaths.get())
        self.save_config()

        def work():
            self.log("Calculando a câmera...")
            folder = OUT / safe_name(Path(demo.path).stem)
            folder.mkdir(parents=True, exist_ok=True)
            made, skipped = [], []
            clips = camera.build(demo, geo, hl, who, style, fov, zoom, with_pov, kill_options, used, track, spots, with_fake, with_enemies)
            clips = clips[:1] if only else [
                c for c in clips if not (c.pov_only and c.role == camera.VICTIMS and (c.steamid, c.kills[0].tick) in seen)]
            pov = [c for c in clips if c.pov_only]
            clips = [c for c in clips if not c.pov_only]
            for a in actions:
                clip = camera.build_action(demo, geo, a, fov, side)
                (clips if clip else skipped).append(clip or a.kind)
            clips += pov
            if not clips:
                raise ValueError(("Nada para criar: o POV dessa jogada já está na lista, o jogador não fez kills no round ou os inimigos eram bots." if not campaths else
                                  "Nada para criar: traga de volta o campath de uma kill (seta ao lado dela), marque POV, Fake POV ou Fake POV dos inimigos, ou mude quem aparece em Mais opções.")
                                 if not skipped else "Não há caminho livre de paredes para as ações marcadas.")
            for n, clip in enumerate(clips, len(first) + 1):  # sem repetir o número de um clipe removido
                if camera.verify(geo, clip):
                    raise game.GameError(f"Não há caminho livre de paredes para {clip.player} nesse round.")
                kind = {camera.KILLER: "matou", camera.VICTIMS: "morreu"}.get(clip.role) or SLUGS[clip.role]
                look = ("FakePOV" if clip.style == camera.FAKE_POV else "POV" if clip.pov_only else "EntraPOV" if clip.style == camera.POV
                        else "lado" if clip.style == camera.SIDE else "campath" if clip.role in SLUGS
                        else safe_name(clip.style.split()[0]))
                file = folder / f"R{hl.round:02d}_{safe_name(hl.player)}_{n:02d}_{kind}_{safe_name(clip.player)}_{look}.xml"
                if not clip.pov_only:
                    file.write_text(clip.to_xml(demo.time_offset), encoding="utf8")
                made.append((clip, file, fov))
            return made, skipped

        def done(result):
            made, skipped = result
            self.clips, self.first_clips = old + made, first + made
            if keep:
                self.fill_clips(len(old))
            else:
                self.changes, self.tweaks = {}, {}
                self.fill_clips(self.clip_of_last_kill((hl.round, hl.steamid), kill_options, who))
            if skipped:
                messagebox.showwarning("Campath Automático", "Sem caminho livre de paredes para: " + ", ".join(skipped)
                                       + ".\nOs outros clipes foram criados.")
            self.play()
        self.run(work, done)

    def clip_of_last_kill(self, key, kill_options, who):
        """Número do clipe da última kill mudada na engrenagem; sem mudança nesta jogada, o primeiro."""
        if not self.last_kill or self.last_kill[0] != key or self.last_kill[1] not in kill_options:
            return 0
        tick = self.last_kill[1]
        role = camera.VICTIMS if kill_options[tick].get("who", who) == camera.VICTIMS else camera.KILLER
        found = [i for i, (c, *_) in enumerate(self.clips) if not c.pov_only and any(k.tick == tick for k in c.kills or [])]
        return next((i for i in found if self.clips[i][0].role == role), found[0] if found else 0)

    def fill_clips(self, chosen=0):
        self.clip_table.delete(*self.clip_table.get_children())
        for i, (c, *_) in enumerate(self.clips):
            secs = f"{c.seconds:.1f} s"
            self.clip_table.insert("", "end", iid=str(i),
                                   values=(i + 1, c.player, f"{c.role}: {c.style}" if c.role in SLUGS else
                                           "Fake POV do inimigo" if c.pov_only and c.role == camera.VICTIMS else c.style, secs))
        if self.clips:
            self.clip_table.selection_set(str(chosen))
            self.clip_table.see(str(chosen))
        self.show_adjust()

    # ---- passo 3: assistir e gravar ----------------------------------------
    def _ensure_game(self, demo, hide, size, look, clip=None, again=False, front=True, fake=False):
        """Deixa a demo carregada; com `clip`, já do jeito que ele precisa (o fake POV é escolhido na carga e tem a própria tela).
        `again` carrega mesmo que ela já esteja aberta; `front` traz o jogo para a frente se ele estiver em tela cheia.
        Sem `clip`, `fake` diz se é para abrir na tela do fake POV."""
        fake = bool(self.game.fake_pov_of(clip)) if clip else fake
        other = not self.game.connect() or self.game.demo_path != Path(demo.path).resolve() or self.game.full != fake
        if other:
            self.game.launch(*self.screen(size, fake), look, log=self.log)
        if other or again:
            self.log("Carregando a demo no CS2...")
            self.game.play_demo(demo.path, hide, self.game.fake_pov_of(clip) if clip else "")
        if fake and (front or other):
            self.game.show()
        self.game.match_end, self.game.feed = demo.match_end, self.feed
        self.game.plants = [a.end for a in demo.actions if a.kind == PLANT]

    @staticmethod
    def screen(size, fake):
        """(largura, altura, Hz) para abrir o CS2; Hz 0 é em janela."""
        return game.FAKE_SCREEN if fake else (*size, 0)

    def only_fake(self):
        """Só fake POVs marcados no passo 2: o CS2 já abre na tela deles, em vez de reabrir ao assistir."""
        return bool(self.with_fake.get() or self.with_enemies.get()) and not (self.with_campaths.get() or self.with_pov.get())

    def play_options(self):
        return (self.demo, bool(self.hide_hud.get()), tuple(map(int, self.screen_size.get().split("x"))), self.look())

    def play(self):
        sel = self.clip_table.selection()
        if self.busy or not sel:
            if not self.busy:
                self.status.set("Crie os clipes primeiro.")
            return
        clip, file, _ = self.clips[int(sel[0])]
        demo, hide, size, look = self.play_options()
        draw, aim = bool(self.draw.get()), self.aim.get()

        def work():
            self.log("Carregando o campath no HLAE...")
            self._ensure_game(demo, hide, size, look, clip)
            demo.time_offset = self.game.play_campath(clip, file, demo.time_offset, hide, draw, aim=aim)
        self.run(work, lambda _: self.status.set(f"Tocando no CS2: {clip.player}."))

    def chosen_player(self):
        """(nome, steamid) de quem está na jogada selecionada ou é o único marcado no menu; None se não dá para saber."""
        h = self.selected_round()
        if h:
            return h.player, h.steamid
        if len(self.players) == 1:
            return next(((name, steamid) for steamid, name in self.demo_players().items() if name in self.players), None)

    def fake_player(self):
        """Como chosen_player, para o fake POV; se não der, avisa o motivo e devolve None."""
        if self.busy:
            return None
        chosen = self.chosen_player() if self.demo and self.geo else None
        if not chosen:
            self.status.set("Marque um jogador no menu ou selecione uma jogada dele na lista.")
        elif chosen[1] not in self.demo.tracks or chosen[1] == "0":
            self.status.set(f"{chosen[0]} é um bot: o fake POV só funciona com jogadores.")
        else:
            return chosen
        return None

    def moments_menu(self):
        """Pergunta se as kills e mortes do jogador escolhido saem num vídeo só ou em um por round."""
        chosen = self.fake_player()
        if not chosen:
            return
        player, steamid = chosen
        rounds, whole = (camera.all_moments(self.demo, player, steamid, joined) for joined in (False, True))
        if not rounds:
            self.status.set(f"{player} não matou nem morreu nesta demo.")
            return
        length = round(whole[0][1].seconds)
        menu = self.moments_popup = Menu(self, tearoff=False, bg=FIELD, fg=TEXT, activebackground=BLUE, activeforeground="#ffffff",
                                         font=(FONT, 10), borderwidth=0, activeborderwidth=4)
        for text, clips in ((f"{player}: um vídeo só, de {length // 60}:{length % 60:02d}", whole),
                            (f"{player}: um vídeo por round ({len(rounds)})", rounds)):
            menu.add_command(label=text, command=lambda clips=clips: self.record_moments(clips))
        menu.tk_popup(self.moments_btn.winfo_rootx(), self.moments_btn.winfo_rooty() + self.moments_btn.winfo_height())

    def record_moments(self, clips):
        """Grava os clipes de camera.all_moments, sem mexer na lista de clipes."""
        self.record_clips([(clip, Path(f"{'Demo' if number is None else f'R{number:02d}'}_{safe_name(clip.player)}_kills_e_mortes_FakePOV.xml"), None)
                           for number, clip in clips])

    def play_whole(self):
        """Toca a demo do começo ao fim no fake POV do jogador escolhido, com a barra do jogo para pausar e pular."""
        chosen = self.fake_player()
        if not chosen:
            return
        player, steamid = chosen
        demo, _, size, look = self.play_options()
        clip, aim = camera.whole_demo(demo, player, steamid), self.aim.get()

        def work():
            freezes = demo.freezes()
            self._ensure_game(demo, False, size, look, clip, again=True)
            self.game.play_campath(clip, None, demo.time_offset, False, aim=aim, sound=True,
                                   at_ticks=game.round_schedule(self.feed, demo.round_start.values()))
            self.game.skip_freezes(freezes)
        self.run(work, lambda _: self.status.set(f"Tocando no CS2: demo inteira no fake POV de {player}."))

    def choose_folder(self):
        path = filedialog.askdirectory(title="Pasta dos vídeos", initialdir=self.folder.get() or None)
        if path:
            self.folder.delete(0, "end")
            self.folder.insert(0, str(Path(path)))
            self.save_config()

    def move_videos(self):
        """Leva os vídeos do programa para outra pasta, que passa a ser a das próximas gravações."""
        text = self.folder.get().strip()
        old = Path(text) if text and Path(text).is_absolute() else None
        path = not self.busy and filedialog.askdirectory(parent=self.options, title="Nova pasta dos vídeos", initialdir=text or None)
        if not path:
            return
        new = Path(path).resolve()
        if old and new == old.resolve():
            self.move_note.configure(text="Essa já é a pasta dos vídeos. Escolha outra.", text_color=WARN)
            return
        if self.pov_win and self.pov_win.winfo_exists():  # o player prende o arquivo
            self.pov_win.destroy()

        def tell(text):
            self.log(text)
            self.jobs.put(lambda: self.move_note.configure(text=text, text_color=MUTED))

        def follow(source, target):
            """Os filtros, a demo e as kills de cada vídeo vão junto com ele."""
            for saved in (self.pov_tags.saved, self.pov_demos, self.pov_kills):
                if filtros.key(source) in saved:
                    saved[filtros.key(target)] = saved.pop(filtros.key(source))
            self.save_config()

        def work():
            tell("Procurando os vídeos...")
            self.make_folder(new)
            root = old.resolve() if old and old.is_dir() else None
            files = [f for f in mudanca.videos(root) if new not in f.parents or new in root.parents] if root else []
            total = sum(f.stat().st_size for f in files)
            if root and root.drive.lower() != new.drive.lower() and shutil.disk_usage(new).free < total:
                raise game.GameError(f"Falta espaço nesse disco: os vídeos ocupam {total / 2 ** 30:.1f} GB. Nada foi movido.")
            moved, stuck = [], []
            for i, file in enumerate(files, 1):
                if self.cancel.is_set():
                    break
                tell(f"Movendo {i} de {len(files)}: {file.name}")
                target = free_path(new / file.relative_to(root))
                try:
                    mudanca.move(file, target)
                except OSError as e:
                    stuck.append(f"{file.name}: {e.strerror or e}")
                    continue
                moved.append(file)
                self.jobs.put(lambda file=file, target=target: follow(file, target))
            if root:
                mudanca.tidy(root, moved)
            return len(moved), stuck

        def done(result):
            moved, stuck = result
            if stuck:  # a pasta não muda, para dar para tentar de novo só com o que faltou
                text = (f"{moved} vídeo(s) movido(s), mas {len(stuck)} não. A pasta dos vídeos continua a mesma: feche o que estiver "
                        "usando os arquivos e mova de novo para a mesma pasta.")
                self.move_note.configure(text=text, text_color=WARN)
                messagebox.showwarning("Campath Automático", text + "\n\n" + "\n".join(stuck[:8]), parent=self.options)
            else:
                self.folder.delete(0, "end")
                self.folder.insert(0, str(new))
                self.save_config()
                text = f"{moved} vídeo(s) movido(s). A pasta dos vídeos agora é {new}" if moved else f"Não havia vídeos para mover. A pasta agora é {new}"
                self.move_note.configure(text=text, text_color=ACCENT)
            self.status.set(text)
            if self.page == "POVS":
                self.find_povs()

        def failed(error):
            self.move_note.configure(text=str(error) or repr(error), text_color=WARN)
            self.fail(error)
        self.run(work, done, failed)

    def open_folder(self):
        path = self.video_folder()
        if path and path.is_dir():
            os.startfile(path)
        else:
            self.status.set("Essa pasta ainda não existe. Ela é criada na primeira gravação.")

    def stop(self):
        self.cancel.set()
        self.stop_btn.configure(state="disabled")
        self.status.set("Parando a gravação...")

    def record(self, everything):
        if self.busy:
            return
        sel = self.clip_table.selection()
        chosen = self.clips if everything else [self.clips[int(i)] for i in sel]
        if not chosen:
            self.status.set("Crie os clipes primeiro.")
            return
        self.record_clips(chosen)

    def record_clips(self, chosen):
        """Grava estes (clipe, arquivo, FOV) na pasta dos vídeos."""
        if self.busy:
            return
        # o fake POV reabre o CS2 em tela cheia: ficando no fim, isso acontece uma vez só
        chosen = sorted(chosen, key=lambda c: c[0].style == camera.FAKE_POV)
        folder = self.video_folder()
        if not folder:
            self.status.set("Escolha a pasta dos vídeos em Mais opções, aba Vídeo.")
            return
        fps, fps_pov, aim = int(self.fps.get()), int(self.fps_pov.get()), self.aim.get()
        demo, hide, size, look = self.play_options()
        self.save_config()

        def link(file, clip):
            """Guarda de qual demo o vídeo saiu e onde estão as kills, para o player dele na aba POVs."""
            self.pov_tags.saved.pop(filtros.key(file), None)  # de um vídeo apagado que tinha o mesmo nome
            self.pov_kills[filtros.key(file)] = povs.kills_of(clip)
            self.pov_demos[filtros.key(file)] = str(Path(demo.path).resolve())
            self.save_config()

        def work():
            self.make_folder(folder)
            saved = []
            for i, (clip, file, _) in enumerate(chosen, 1):
                self._ensure_game(demo, hide, size, look, clip, front=i == 1)
                if self.cancel.is_set():  # pediram para parar enquanto o CS2 abria
                    return saved, True

                def step(part=0, parts=0, head=f"Gravando {i} de {len(chosen)}: {clip.player}"):
                    self.log(head + (f", trecho {part} de {parts}" if parts else "") + ". Não minimize o CS2.")
                step()
                out = self.video_path(folder, file.stem, demo)
                demo.time_offset, ok = self.game.record_campath(
                    clip, file, demo.time_offset, out, fps_pov if clip.pov_only else fps, hide, self.cancel, aim, step=step)
                if ok and clip.style == camera.FAKE_POV:
                    self.jobs.put(lambda out=out, clip=clip: link(out, clip))
                if not ok or self.cancel.is_set():
                    saved += [out] if ok else []
                    return saved, True
                saved.append(out)
            return saved, False

        def done(result):
            saved, stopped = result
            head = "Gravação interrompida." if stopped else "Gravação concluída."
            self.status.set(f"{head} {len(saved)} vídeo(s) em {folder}")
            if self.page == "POVS":
                self.find_povs()
        self.run(work, done)
        self.show_stop()

    def video_folder(self):
        """Pasta dos vídeos escolhida pelo usuário; dentro dela, ver mudanca.place."""
        text = self.folder.get().strip()
        return Path(text) if text and Path(text).is_absolute() else None

    def video_path(self, folder, name, demo):
        """Onde gravar o vídeo: na pasta do jogador, do mapa e da jogada, criada se ainda não existir."""
        file = next(iter(demos.find(None, [demo.path])), None)
        if not file:
            raise game.GameError("Não encontrei o arquivo da demo. Ele foi apagado ou movido.")
        folder = folder / mudanca.place(name, file)
        self.make_folder(folder)
        return free_path(folder / f"{name}.mp4")

    def make_folder(self, folder):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise game.GameError(f"Não consegui criar a pasta dos vídeos: {e}") from e

    def show_stop(self):
        self.stop_btn.configure(state="normal")
        self.stop_btn.pack(side="bottom", fill="x", padx=14, pady=(0, 8), before=self.rec_all_btn)


if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        # o HLAE e o CS2 não podem herdar a pasta de DLLs do .exe
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    ctk.set_appearance_mode("dark")
    App().mainloop()
