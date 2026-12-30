"""Paleta e peças com a aparência da Steam."""
import ctypes
import math
import re
import struct
import threading
import tkinter as tk
import zlib
import tkinter.font as tkfont
from concurrent.futures import ThreadPoolExecutor

import customtkinter as ctk
import numpy as np

NAV, BG, CARD, FIELD, LINE = "#171d25", "#1b2838", "#16202d", "#22303f", "#3d4450"
TEXT, MUTED, ACCENT = "#dfe3e6", "#8f98a0", "#67c1f5"
BLUE, BLUE_HOVER, SELECT = "#1a9fff", "#47bfff", "#3e4e69"
SOFT, SOFT_HOVER = "#2a3f52", "#417a9b"            # botão comum: azul acinzentado com letra azul clara
GO, GO_HOVER = ("#75b022", "#4c7f17"), ("#8ed629", "#6aa621")          # "Jogar"
PRIMARY, PRIMARY_HOVER = ("#06bfff", "#2d73ff"), ("#4bd0ff", "#5c93ff")
OFF = ("#2b3440", "#2b3440")
SKY = ("#2a475e", "#1b2838", "#171a21")            # fundo das janelas, de cima para baixo
TOP, EDGE = SKY[0], SOFT                           # barra de título e menu do alto, onde o degradê começa; contorno das janelas
FONT = "Segoe UI"


def _rgb(color):
    return [int(color[i:i + 2], 16) for i in (1, 3, 5)]


def blend(colors, n):
    """`n` cores passando por todas as de `colors`."""
    out, stops = [], [_rgb(c) for c in colors]
    for i in range(n):
        x = i / max(1, n - 1) * (len(stops) - 1)
        k = min(int(x), len(stops) - 2)
        out.append("#%02x%02x%02x" % tuple(round(a + (b - a) * (x - k)) for a, b in zip(stops[k], stops[k + 1])))
    return out


def gradient(master, width, height, colors, vertical=False):
    image = tk.PhotoImage(master=master, width=width, height=height)
    row = " ".join(blend(colors, height)) if vertical else "{" + " ".join(blend(colors, width)) + "}"
    image.put(row, to=(0, 0, width, height))
    return image


def _outline(d):
    """Os contornos de um caminho SVG, com as curvas em segmentos. Não entende arcos, que os ícones do CS2 não usam."""
    parts, x, y, start, handle = [], 0.0, 0.0, (0.0, 0.0), None
    sizes = dict(M=2, L=2, H=1, V=1, C=6, S=4, Q=4, Z=0)
    for letter, text in re.findall(r"([A-Za-z])([^A-Za-z]*)", re.sub(r"[eE](?=[-+]?\d)", "", d)):
        kind, numbers = letter.upper(), [float(n) for n in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)", text)]
        size = sizes[kind]
        if kind == "Z":
            x, y = start
            continue
        for i in range(0, len(numbers) - size + 1, size):
            v, base = numbers[i:i + size], (x, y) if letter.islower() else (0, 0)
            if kind in "HV":
                x, y = (v[0] + base[0], y) if kind == "H" else (x, v[0] + base[1])
                points = [(x, y)]
            else:
                points = [(a + base[0], b + base[1]) for a, b in zip(v[::2], v[1::2])]
            if kind == "M" and i == 0:
                parts.append([])
                start = points[0]
            if kind in "CSQ":
                first = [handle or (x, y)] if kind == "S" else []
                curve = np.array([(x, y), *first, *points])
                handle = tuple(2 * curve[-1] - curve[-2]) if kind != "Q" else None
                while len(curve) > 1 and curve.ndim == 2:  # de Casteljau, todos os pontos da curva de uma vez
                    t = np.linspace(0, 1, 9)[1:, None, None]
                    curve = np.repeat(curve[None], 8, 0)
                    while curve.shape[1] > 1:
                        curve = curve[:, :-1] * (1 - t) + curve[:, 1:] * t
                points = [tuple(p) for p in curve[:, 0]]
            else:
                handle = None
            parts[-1] += points
            x, y = points[-1]
    return parts


def silhouette(svg, height, fine=4):
    """Quanto de cada pixel (0 a 1) um desenho SVG de uma cor cobre, com essa altura e as bordas suaves."""
    wide, high = (float(n) for n in re.search(r'viewBox="[\d.-]+ [\d.-]+ ([\d.]+) ([\d.]+)"', svg).groups())
    k = height * fine / high
    rows, columns = height * fine, max(1, round(wide * height / high)) * fine
    out = np.zeros((rows, columns), bool)
    for d in re.findall(r'\sd="([^"]+)"', svg):
        inside = np.zeros((rows, columns), bool)
        for part in _outline(d):
            a = np.array(part) * k
            b = np.roll(a, -1, 0)
            for r in range(rows):  # par ou ímpar: quantas bordas cada ponto tem à esquerda
                y = r + 0.5
                cross = (a[:, 1] <= y) != (b[:, 1] <= y)
                p, q = a[cross], b[cross]
                edges = p[:, 0] + (y - p[:, 1]) / (q[:, 1] - p[:, 1]) * (q[:, 0] - p[:, 0])
                inside[r] ^= (np.arange(columns)[:, None] + 0.5 > edges).sum(1) % 2 == 1
        out |= inside
    return out.reshape(height, fine, columns // fine, fine).mean((1, 3))


def stamp(master, mask, color, back):
    """Imagem com o desenho de `mask` nessa cor, sobre um fundo liso."""
    ink, paper = np.array(_rgb(color)), np.array(_rgb(back))
    pixels = np.rint(paper + mask[..., None] * (ink - paper)).astype(int)
    image = tk.PhotoImage(master=master, width=mask.shape[1], height=mask.shape[0])
    image.put(" ".join("{" + " ".join("#%02x%02x%02x" % tuple(p) for p in row) + "}" for row in pixels))
    return image


def glass(master, mask, color):
    """Imagem dessa cor em que `mask` (0 a 1) é a opacidade de cada pixel: o que está atrás aparece nas bordas."""
    high, wide = mask.shape
    pixels = np.empty((high, wide, 4), "u1")
    pixels[..., :3], pixels[..., 3] = _rgb(color), np.rint(mask * 255)
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return tk.PhotoImage(master=master, format="png", data=b"\x89PNG\r\n\x1a\n" + chunk(
        b"IHDR", struct.pack(">2I5B", wide, high, 8, 6, 0, 0, 0)) + chunk(
        b"IDAT", zlib.compress(b"".join(b"\0" + row.tobytes() for row in pixels))) + chunk(b"IEND", b""))


def dress(win, back=True):
    """Barra de título e borda na cor da Steam (Windows 11; nos anteriores fica a escura padrão) e, com `back`, o degradê no fundo."""
    if back:
        Backdrop.behind(win)
    def paint():
        if not win.winfo_exists():
            return
        handle = ctypes.windll.user32.GetParent(win.winfo_id())
        for attribute, color in ((35, TOP), (36, TEXT), (34, EDGE)):  # barra, texto, contorno
            r, g, b = _rgb(color)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, attribute, ctypes.byref(ctypes.c_int(r | g << 8 | b << 16)), 4)
    win.bind("<Map>", lambda e: e.widget is win and win.after(20, paint), add="+")


class Backdrop(tk.Canvas):
    """Fundo em degradê de uma página inteira, que aparece também por trás do que está dentro dela.

    O Tk não tem transparência: cada moldura recebe o pedaço do degradê que fica atrás dela, e cada texto ou botão, a cor
    daquela altura. Molduras de cor `CARD` viram um painel escurecido, a não ser que tenham `clear`; com `glass`, qualquer uma vira.
    """
    PANEL = "#10161e", 0.55  # cor e força do que escurece os painéis

    def __init__(self, parent, host=None, stretch=1):
        """`host`: quem tem o conteúdo, se não for este canvas. `stretch`: o degradê dura tantas vezes a altura, para ficar suave."""
        super().__init__(parent, highlightthickness=0, bd=0, bg=BG)
        self.host, self.stretch = host or self, stretch
        self.at, self.job, self.looks = (0, 0), None, {}  # looks: painel? -> (cores por altura, imagem)
        self.item = self.create_image(0, 0, anchor="nw")
        self.bind("<Configure>", self._draw)
        for event in ("<Configure>", "<Map>"):  # a janela recebe também os eventos de tudo que está nela
            parent.winfo_toplevel().bind(event, lambda _: self.later(), add="+")
        self.bind("<Destroy>", lambda _: self._gone())

    @classmethod
    def behind(cls, host, stretch=1):
        """Põe o degradê atrás do que está, ou ainda vai entrar, numa janela ou moldura."""
        back = cls(host, host, stretch)
        back.place(x=0, y=0, relwidth=1, relheight=1)
        return back

    def _draw(self, event):
        wide, high = -(-event.width // 64) * 64, event.height
        if high < 2 or (wide <= self.at[0] and high == self.at[1]):
            return
        self.at = wide, high
        dark, force = _rgb(self.PANEL[0]), self.PANEL[1]
        for panel in (False, True):
            colors = [_rgb(c) for c in SKY]
            if panel:
                colors = [[a + (b - a) * force for a, b in zip(c, dark)] for c in colors]
            colors = blend(["#%02x%02x%02x" % tuple(map(round, c)) for c in colors], round(high * self.stretch))[:high]
            image = tk.PhotoImage(master=self, width=8, height=high)
            image.put(" ".join(colors), to=(0, 0, 8, high))
            self.looks[panel] = colors, image.zoom(wide // 8, 1)
        self.itemconfigure(self.item, image=self.looks[False][1])

    def _gone(self):
        """A janela ainda pode mandar eventos depois disto."""
        if self.job:
            self.after_cancel(self.job)
        self.job = "fim"

    def later(self):
        if not self.job and self.winfo_ismapped():
            self.job = self.after(30, self.paint)

    def paint(self):
        self.job = None
        if self.looks and self.winfo_ismapped():
            self._inside(self.host, False)

    def _slice(self, canvas, panel, y):
        """O pedaço do degradê atrás de um canvas que começa na altura `y`."""
        look = str(self.looks[panel][1]), y
        if getattr(canvas, "sky", None) != look:
            canvas.sky = look
            canvas.delete("sky")
            canvas.create_image(0, -y, anchor="nw", image=self.looks[panel][1], tags="sky")
        canvas.tag_raise("sky")

    def _inside(self, parent, panel):
        for w in parent.winfo_children():
            if w is self or w is getattr(parent, "_canvas", None) or not w.winfo_ismapped():
                continue
            y = w.winfo_rooty() - self.winfo_rooty()
            if type(w) is ctk.CTkFrame:
                color, dark = w.cget("fg_color"), panel or getattr(w, "glass", False)
                if w.cget("border_width"):
                    continue  # o degradê cobriria a borda
                if color == CARD and not getattr(w, "clear", False):
                    dark = True
                elif color not in ("transparent", CARD) and not dark:
                    continue  # cor própria: o que está dentro já combina com ela
                self._slice(w._canvas, dark, y)
                self._inside(w, dark)
            elif isinstance(w, ctk.CTkScrollbar):
                self._slice(w._canvas, panel, y)
                w._canvas.tag_raise("scrollbar_parts")
            elif isinstance(w, Timeline):
                self._slice(w, panel, y)
                w.tag_lower("sky")
            elif type(w) is tk.Canvas:
                inner = next((x for x in w.winfo_children() if isinstance(x, ctk.CTkScrollableFrame)), None)
                if inner:
                    self._rolling(w, inner, panel, y)
            elif isinstance(w, ctk.CTkBaseClass):
                colors = self.looks[panel][0]
                color = colors[min(len(colors) - 1, max(0, y + w.winfo_height() // 2))]
                if w.cget("bg_color") != color:
                    w.configure(bg_color=color)

    def _rolling(self, canvas, inner, panel, y):
        """Área que rola: o degradê fica parado enquanto o conteúdo passa por cima dele."""
        if not hasattr(inner, "behind"):
            inner.behind = tk.Canvas(inner, highlightthickness=0, bd=0)
            tk.Misc.lower(inner.behind)
            bar = inner._scrollbar

            def moved(*where):
                bar.set(*where)
                inner.behind.place(x=0, y=canvas.canvasy(0), relwidth=1, height=canvas.winfo_height())
                self.later()  # os textos mudaram de altura
            canvas.configure(yscrollcommand=moved)
            # o degradê também vai no próprio canvas, para onde o conteúdo não chega, e não pode contar como área de rolagem
            limit = lambda _=None: canvas.configure(scrollregion=canvas.bbox(inner._create_window_id))
            tk.Misc.bind(inner, "<Configure>", limit, add="+")
            limit()
        inner.behind.place(x=0, y=canvas.canvasy(0), relwidth=1, height=canvas.winfo_height())
        self._slice(canvas, panel, y)
        self._slice(inner.behind, panel, y)
        self._inside(inner, panel)


class GradientButton(tk.Canvas):
    """Botão em degradê: verde (`GO`) para a ação principal, azul (`PRIMARY`) para as outras."""

    def __init__(self, parent, text, command, look="PRIMARY", width=140, height=34, size=13):
        self.scale_by = ctk.ScalingTracker.get_widget_scaling(parent)
        super().__init__(parent, width=round(width * self.scale_by), height=round(height * self.scale_by),
                         highlightthickness=0, bd=0, bg=CARD, cursor="hand2")
        self.command, self.state, self.over = command, "normal", False
        self.looks = (GO, GO_HOVER) if look == "GO" else (PRIMARY, PRIMARY_HOVER)
        self.images, self.at = {}, (0, 0)
        self.back = self.create_image(0, 0, anchor="nw")
        self.label = self.create_text(0, 0, text=text, fill="#ffffff", font=(FONT, -round(size * self.scale_by), "bold"))
        self.bind("<Configure>", self._resize)
        self.bind("<Enter>", lambda _: self._hover(True))
        self.bind("<Leave>", lambda _: self._hover(False))
        self.bind("<ButtonRelease-1>", self._click)

    def _resize(self, event):
        if (event.width, event.height) != self.at and event.width > 1 and event.height > 1:
            self.at, self.images = (event.width, event.height), {}
            self.coords(self.label, event.width // 2, event.height // 2)
            self._paint()

    def _paint(self):
        colors = OFF if self.state == "disabled" else self.looks[self.over]
        if self.at[0] and colors not in self.images:
            self.images[colors] = gradient(self, *self.at, colors)
        self.itemconfigure(self.back, image=self.images.get(colors, ""))
        self.itemconfigure(self.label, fill="#67707b" if self.state == "disabled" else "#ffffff")

    def _hover(self, over):
        self.over = over
        self._paint()

    def _click(self, event):
        if self.state == "normal" and 0 <= event.x < self.at[0] and 0 <= event.y < self.at[1]:
            self.command()

    def configure(self, cnf=None, **kw):
        if "text" in kw:
            self.itemconfigure(self.label, text=kw.pop("text"))
        if "state" in kw:
            self.state = kw.pop("state")
            super().configure(cursor="" if self.state == "disabled" else "hand2")
            self._paint()
        return super().configure(cnf, **kw) if cnf or kw else None

    def cget(self, key):
        return self.state if key == "state" else super().cget(key)


class Progress(tk.Canvas):
    """Barra de carregamento fina, em degradê azul. `value` vai de 0 a 1."""

    def __init__(self, parent, width, height=6):
        k = ctk.ScalingTracker.get_widget_scaling(parent)
        self.size = round(width * k), round(height * k)
        super().__init__(parent, width=self.size[0], height=self.size[1], highlightthickness=0, bd=0, bg="#0e141b")
        self.fill = gradient(self, *self.size, PRIMARY)
        self.bar = self.create_image(-self.size[0], 0, anchor="nw", image=self.fill)

    def set(self, value):
        self.coords(self.bar, round(self.size[0] * (min(1, max(0, value)) - 1)), 0)


class Opening:
    """Janela de carregamento, da preparação do programa e de cada demo. Enquanto ela está aberta, a principal some."""

    def __init__(self, app, icon, close, again):
        self.app, self.value, self.goal, self.job = app, 0.0, 0.0, None
        win = self.win = ctk.CTkToplevel(app, fg_color=BG)
        win.withdraw()
        win.iconbitmap(icon)
        win.title("Campath Automático")
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", close)
        dress(win, back=False)
        k = ctk.ScalingTracker.get_window_scaling(win)
        self.k, self.size = k, (round(560 * k), round(340 * k))
        self.canvas = c = tk.Canvas(win, width=self.size[0], height=self.size[1], highlightthickness=0, bd=0, bg=BG)
        c.pack()
        self.sky = c.create_image(0, 0, anchor="nw")
        write = lambda y, text, size, color, **kw: c.create_text(
            self.size[0] // 2, round(y * k), text=text, fill=color, font=(FONT, -round(size * k), *kw.pop("bold", ())),
            justify="center", width=self.size[0] - round(80 * k), **kw)
        self.head = write(62, "CAMPATH AUTOMÁTICO", 26, "#ffffff", bold=("bold",))
        self.title = write(108, "", 14, TEXT)
        self.note = write(232, "", 12, MUTED)
        self.percent = write(196, "", 12, ACCENT)
        self.past = write(254, "", 11, "#6f8296", anchor="n")
        self.lines = []
        self.retry = GradientButton(c, "Tentar de novo", again, "GO", 240, 46, 16)
        self.retry_item = c.create_window(self.size[0] // 2, round(168 * k), window=self.retry)
        self.bar = Progress(c, 440)
        self.bar_item = c.create_window(self.size[0] // 2, round(168 * k), window=self.bar)
        self.prepare()

    def _center(self):
        w, h = self.size
        self.win.geometry(f"+{(self.win.winfo_screenwidth() - w) // 2}+{(self.win.winfo_screenheight() - h) // 2 - (0 if self.win.overrideredirect() else 30)}")

    def show(self):
        self._center()
        self.win.deiconify()
        if self.win.overrideredirect():
            self._round()
        self.win.lift()
        self.win.focus_force()

    def _state(self, loading, title, note, color=MUTED, retry=False, top=True):
        c = self.canvas
        c.itemconfigure(self.retry_item, state="normal" if retry else "hidden")
        self.lines = []
        c.itemconfigure(self.past, text="")
        for item in (self.bar_item, self.percent):
            c.itemconfigure(item, state="normal" if loading else "hidden")
        self._shape(False)
        c.itemconfigure(self.title, text=title)
        c.itemconfigure(self.note, text=note, fill=color)
        self.win.attributes("-topmost", loading and top)  # o CS2 abre por cima de tudo

    def prepare(self):
        """Antes de tudo: confere o HLAE e, se faltar, mostra o download e a instalação."""
        self._stop()
        self.value = self.goal = 0.0
        self._state(True, "Preparando o programa", "Verificando...", top=False)
        self.exact(0, "Verificando...")

    def exact(self, value, text, done=None):
        """Progresso medido, como o de um download. `done` entra na lista do que já foi feito."""
        self.value = self.goal = value
        self.bar.set(value)
        self.canvas.itemconfigure(self.percent, text=f"{round(value * 100)}%")
        self.say(text)
        if done and done not in self.lines:
            self.lines.append(done)
            self.canvas.itemconfigure(self.past, text="\n".join("✓  " + x for x in self.lines[-4:]))

    def stuck(self, error):
        self._stop()
        self._state(False, "Não consegui preparar o HLAE, que o programa usa para controlar o CS2.", error, "#ff7b7b", retry=True)

    def _shape(self, small):
        """Ao carregar uma demo a janela é baixa e sem barra de título: o passo atual e a porcentagem em cima da barra."""
        c, k, side = self.canvas, self.k, 40  # side: a mesma margem nos quatro lados
        wide, high = (440 + 2 * side, 2 * side + 34) if small else (560, 340)
        self.size = round(wide * k), round(high * k)
        if bool(self.win.overrideredirect()) != small:
            shown = self.win.state() == "normal"  # o Windows só troca a moldura com a janela escondida
            self.win.withdraw()
            self.win.overrideredirect(small)
            if shown:
                self.win.deiconify()
        c.configure(width=self.size[0], height=self.size[1])
        self.back = gradient(c, 8, self.size[1], SKY, True).zoom(self.size[0] // 8 + 1, 1)
        c.itemconfigure(self.sky, image=self.back)
        for item in (self.head, self.title):
            c.itemconfigure(item, state="hidden" if small else "normal")
        text = side + 17  # base das letras; a barra, de 6, fica embaixo delas
        for item, low, tall, anchor in ((self.note, (side, text), (280, 232), "sw"), (self.percent, (wide - side, text), (280, 196), "se"),
                                        (self.bar_item, (wide / 2, high - side - 3), (280, 168), "center")):
            c.coords(item, *(round(v * k) for v in (low if small else tall)))
            c.itemconfigure(item, anchor=anchor if small else "center")
        c.itemconfigure(self.note, justify="left" if small else "center", fill=TEXT if small else MUTED,
                        width=round((380 if small else 480) * k))

    def _round(self):
        """Cantos arredondados e contorno, que o Windows 11 desenha; nos anteriores a janela fica reta."""
        self.win.update_idletasks()
        r, g, b = _rgb(EDGE)
        for attribute, value in ((33, 2), (34, r | g << 8 | b << 16)):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(self.win.wm_frame(), 16)), attribute,
                                                       ctypes.byref(ctypes.c_int(value)), 4)

    def load(self):
        self._stop()
        self.value = self.goal = 0.0
        self._state(True, "", "Preparando...")
        self._shape(True)
        self._move()

    def step(self, goal, text):
        """A barra anda até perto de `goal` enquanto essa etapa durar."""
        self.value, self.goal = max(self.value, self.goal), goal
        self.say(text)

    def say(self, text):
        self.canvas.itemconfigure(self.note, text=text)

    def _move(self):
        self.value += (self.goal - self.value) * 0.02
        self.bar.set(self.value)
        self.canvas.itemconfigure(self.percent, text=f"{round(self.value * 100)}%")
        self.job = self.win.after(40, self._move)

    def _stop(self):
        if self.job:
            self.win.after_cancel(self.job)
            self.job = None

    def hide(self):
        self._stop()
        self.win.attributes("-topmost", False)
        self.win.withdraw()


class Pad(tk.Canvas):
    """Quadro de setas para escolher de que lado do jogador a câmera fica, visto de cima; no centro, automático.

    Os valores são graus a partir da frente do jogador, que olha para cima: 90 = esquerda, -90 = direita.
    """
    CELLS = ((45, 0, -45), (90, None, -90), (135, 180, -135))

    def __init__(self, parent, value, command, cell=44):
        k = ctk.ScalingTracker.get_widget_scaling(parent)
        self.cell, self.value, self.over = round(cell * k), value, ()
        self.allowed = {v for line in self.CELLS for v in line}  # as outras ficam apagadas
        size = 3 * self.cell
        super().__init__(parent, width=size, height=size, bg=NAV, highlightthickness=0, bd=0, cursor="hand2")
        self.command = command
        self.bind("<Button-1>", self._click)
        self.bind("<Motion>", lambda e: self._hover(self._at(e)))
        self.bind("<Leave>", lambda _: self._hover(()))
        self.draw()

    def _at(self, e):
        row, col = (min(2, max(0, int(v // self.cell))) for v in (e.y, e.x))
        return row, col

    def _click(self, e):
        row, col = self._at(e)
        if self.CELLS[row][col] in self.allowed:
            self.set(self.CELLS[row][col])
            self.command(self.value)

    def _hover(self, spot):
        if spot != self.over:
            self.over = spot
            self.draw()

    def set(self, value, allowed=None):
        """`allowed`: as setas que valem; o centro vale sempre."""
        if allowed is not None:
            self.allowed = {None, *allowed}
        self.value = value if value in self.allowed else None
        self.draw()

    def draw(self):
        self.delete("all")
        c, edge = self.cell, max(1, self.cell // 22)
        for row, line in enumerate(self.CELLS):
            for col, value in enumerate(line):
                free = value in self.allowed
                on, over = value == self.value, free and self.over == (row, col)
                x, y = col * c, row * c
                self.create_rectangle(x + edge, y + edge, x + c - edge - 1, y + c - edge - 1, width=edge,
                                      fill=SELECT if on else FIELD if over else CARD, outline=ACCENT if on else LINE)
                color = "#ffffff" if on or over else MUTED if free else "#2c3744"
                x, y = x + c / 2, y + c / 2
                if value is None:
                    r = c * 0.17
                    self.create_oval(x - r, y - r, x + r, y + r, outline=color, width=2 * edge)
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        self.create_line(x + dx * r * 0.7, y + dy * r * 0.7, x + dx * r * 1.75, y + dy * r * 1.75,
                                         fill=color, width=2 * edge)
                    continue
                a = math.radians(value)  # seta apontando para cima, girada
                shape = ((0, -.31), (.27, -.02), (.10, -.02), (.10, .29), (-.10, .29), (-.10, -.02), (-.27, -.02))
                self.create_polygon([p for u, w in shape for p in (x + c * (u * math.cos(a) + w * math.sin(a)),
                                                                   y + c * (w * math.cos(a) - u * math.sin(a)))],
                                    fill=color, outline=color)


class CrossIcon(tk.Canvas):
    """Ícone da aba Mira: a cruz do CS2, com o vão no meio."""

    def __init__(self, parent, width, height):
        k = ctk.ScalingTracker.get_widget_scaling(parent)
        w, h = round(width * k), round(height * k)
        super().__init__(parent, width=w, height=h, bg=TOP, highlightthickness=0, bd=0, cursor="hand2")
        thick, gap, size = max(2, round(2 * k)), round(3 * k), round(7 * k)
        x, y = (w - thick) // 2, (h - thick) // 2  # canto do quadrado central, para os quatro braços ficarem iguais
        for box in ((x - gap - size, y, x - gap, y + thick), (x + thick + gap, y, x + thick + gap + size, y + thick),
                    (x, y - gap - size, x + thick, y - gap), (x, y + thick + gap, x + thick, y + thick + gap + size)):
            self.create_rectangle(*box, width=0, tags="arm")

    def paint(self, color):
        self.itemconfigure("arm", fill=color)


class Card(tk.Canvas):
    """Uma demo ou um vídeo: foto, nome, data e filtros. Clicar abre; o botão de cima mexe nos filtros."""
    WIDTH, LARGEST, TEXT = 238, 440, 56  # menor e maior largura; altura da parte de baixo, com o texto
    BUTTON = 72, 24  # tamanho do botão de filtro

    def __init__(self, parent, title, corner, date, detail, command, edit):
        self.k = k = ctk.ScalingTracker.get_widget_scaling(parent)
        super().__init__(parent, bg=FIELD, highlightthickness=0, bd=0, cursor="hand2")
        self.image, self.current, self.picked, self.wide, self.size_now, self.names = None, False, False, 0, None, []
        font = lambda size, *bold: (FONT, -round(size * k), *bold)
        self.back = self.create_rectangle(0, 0, 0, 0, fill=SOFT, width=0)
        self.empty = self.create_text(0, 0, text=title, fill="#5d7488", font=font(20, "bold"))
        self.photo = self.create_image(0, 0)
        self.strip = self.create_rectangle(0, 0, 0, 0, fill=NAV, width=0, state="hidden")
        self.strip_font = tkfont.Font(self, font=font(12, "bold"))
        self.strip_text = self.create_text(0, 0, fill=ACCENT, anchor="w", font=self.strip_font, state="hidden")
        self.foot = self.create_rectangle(0, 0, 0, 0, fill=FIELD, width=0)
        put = lambda text, size, color, anchor, *bold: self.create_text(
            0, 0, text=text, fill=color, anchor=anchor, font=font(size, *bold))
        self.title, self.title_font = title, tkfont.Font(self, font=font(15, "bold"))
        self.corner = corner
        self.texts = (put(title, 15, "#ffffff", "w", "bold"), put(corner, 14, ACCENT, "e", "bold"),
                      put(date, 12, TEXT, "w"), put(detail, 12, MUTED, "e"))
        pad = round(11 * k)
        self.tag = [self.create_rectangle(pad, pad, pad + round(62 * k), pad + round(22 * k), fill=BLUE, width=0, state="hidden"),
                    self.create_text(pad + round(31 * k), pad + round(11 * k), text="ABERTA", fill="#ffffff", state="hidden",
                                     font=font(11, "bold"))]
        self.button = self.create_rectangle(0, 0, 0, 0, fill=NAV, outline=LINE)
        self.button_text = self.create_text(0, 0, text="+ Filtro", fill=TEXT, font=font(12, "bold"))
        self.border = self.create_rectangle(0, 0, 0, 0, width=max(2, round(2 * k)), outline=FIELD)
        self.bind("<Button-1>", lambda e: edit() if self._on_button(e) else command())
        self.bind("<Motion>", self._light)
        self.bind("<Enter>", lambda _: self._over(True))
        self.bind("<Leave>", lambda e: (self._over(False), self._light(e)))

    def _on_button(self, e):
        x1, y1, x2, y2 = self.coords(self.button)
        return x1 <= e.x <= x2 and y1 <= e.y <= y2

    def _light(self, e):
        self.itemconfigure(self.button, fill=SOFT_HOVER if self._on_button(e) else NAV)

    @staticmethod
    def _short(text, font, room):
        """O texto cortado com reticências para caber em `room` pixels."""
        if font.measure(text) <= room:
            return text
        while text and font.measure(text + "…") > room:
            text = text[:-1]
        return text.rstrip() + "…"

    def fit(self, w, line):
        """Ajusta tudo à largura do card e à altura da foto, em pixels da tela."""
        if (w, line) == self.size_now:
            return
        self.size_now, self.wide = (w, line), w
        pad, h = round(11 * self.k), line + round(self.TEXT * self.k)
        self.configure(width=w, height=h)
        self.coords(self.back, 0, 0, w, line)
        self.coords(self.empty, w // 2, line // 2)
        self.coords(self.photo, w // 2, line // 2)
        self.coords(self.foot, 0, line, w, h)
        for item, x, y in zip(self.texts, (pad, w - pad) * 2, (18, 18, 39, 39)):
            self.coords(item, x, line + round(y * self.k))
        taken = self.bbox(self.texts[1]) if self.corner else None
        room = (taken[0] if taken else w - pad) - 2 * pad
        self.itemconfigure(self.texts[0], text=self._short(self.title, self.title_font, room))
        self.itemconfigure(self.empty, text=self._short(self.title, self.title_font, w - 4 * pad))
        wide, high = (round(x * self.k) for x in self.BUTTON)
        self.coords(self.button, w - pad - wide, pad, w - pad, pad + high)
        self.coords(self.button_text, w - pad - wide // 2, pad + high // 2)
        self.coords(self.strip, 0, line - round(24 * self.k), w, line)
        self.coords(self.strip_text, pad, line - round(12 * self.k))
        self.mark(self.current, self.picked)  # a borda acompanha o tamanho
        self.label(self.names)

    def label(self, names):
        """Mostra os filtros numa faixa embaixo da foto."""
        self.names = list(names)
        state = "normal" if names else "hidden"
        self.itemconfigure(self.strip, state=state)
        self.itemconfigure(self.strip_text, state=state, text=self._short(
            "  •  ".join(names), self.strip_font, max(0, self.wide - round(22 * self.k))))

    def _over(self, over):
        self.itemconfigure(self.border, outline=ACCENT if over or self.picked else BLUE if self.current else FIELD)

    def show(self, image):
        self.image = image
        self.itemconfigure(self.photo, image=image)

    def mark(self, current, picked=False):
        """Marca a demo que está aberta e a que foi procurada por um vídeo dela."""
        self.current, self.picked = current, picked
        pad, wide = round(11 * self.k), round((62 if current else 96) * self.k)
        self.coords(self.tag[0], pad, pad, pad + wide, pad + round(22 * self.k))
        self.coords(self.tag[1], pad + wide // 2, pad + round(11 * self.k))
        self.itemconfigure(self.tag[1], text="ABERTA" if current else "SELECIONADA")
        for item in self.tag:
            self.itemconfigure(item, state="normal" if current or picked else "hidden")
        edge = max(2, round((4 if picked else 2) * self.k))
        self.itemconfigure(self.border, width=edge)
        if self.size_now:
            w, h = self.wide, self.size_now[1] + round(self.TEXT * self.k)
            self.coords(self.border, edge // 2, edge // 2, w - edge // 2, h - edge // 2)
        self._over(False)


DIED = "Morreu para "  # começo do nome nas marcas em que quem morreu foi o próprio jogador do vídeo


class Timeline(tk.Canvas):
    """Barra de tempo de um vídeo, com uma mira em cada kill. Clicar ou arrastar chama `go(segundos)`."""
    HEIGHT, ICON, BEFORE = 50, 20, 2.0  # BEFORE: clicar numa mira começa estes segundos antes da kill

    def __init__(self, parent, go):
        self.k = k = ctk.ScalingTracker.get_widget_scaling(parent)
        super().__init__(parent, height=round(self.HEIGHT * k), bg=NAV, highlightthickness=0, bd=0, cursor="hand2")
        self.go, self.length, self.at, self.marks, self.spots, self.over = go, 0.0, 0.0, [], [], None
        self.pad, self.y = round(10 * k), round(41 * k)
        self.bind("<Configure>", lambda _: self.draw())
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", lambda e: self.dragging and self._jump(e))
        self.bind("<Motion>", lambda e: self._hover(self._mark_at(e)))
        self.bind("<Leave>", lambda _: self._hover(None))
        self.dragging = False

    def _x(self, seconds):
        return self.pad + (self.winfo_width() - 2 * self.pad) * min(1, max(0, seconds / self.length if self.length else 0))

    def set(self, at, length):
        moved = length != self.length
        self.at, self.length = at, length
        self.draw() if moved else self._move()

    def show(self, marks):
        """`marks`: [(segundos, nome de quem morreu, ou DIED e quem o matou)]."""
        self.marks = sorted(marks)
        self.draw()

    def _groups(self):
        """As kills que dividem uma mira, por estarem perto demais para cada uma ter a sua: [[número da kill, ...], ...]."""
        groups = []
        for i, x in enumerate(self.spots):
            room = self.ICON * self.k * (1.1 if groups and len(groups[-1]) == 1 else 1.7)  # com número ao lado, ocupa mais
            if groups and x - self.spots[groups[-1][0]] < room:
                groups[-1].append(i)
            else:
                groups.append([i])
        return groups

    def draw(self):
        self.delete("!sky")  # o fundo em degradê fica; ver Backdrop
        k, y, thick = self.k, self.y, max(4, round(4 * self.k))
        self.create_line(self.pad, y, self.winfo_width() - self.pad, y, width=thick, fill=LINE)
        self.create_line(0, y, 0, y, width=thick, fill=BLUE, tags="played")
        self.spots = [round(self._x(when)) for when, _ in self.marks] if self.length else []  # cada risco no instante da kill
        self.images = {}  # sem guardar aqui, o Tk apaga as imagens
        for group in self._groups():
            for i in sorted(group, key=lambda i: i == self.over):  # a que está sob o mouse fica por cima
                color, icon = "#ffffff" if i == self.over else ACCENT, i == group[0]
                if (color, icon) not in self.images:
                    self.images[color, icon] = glass(self, self._mark(icon), color)
                self.create_image(self.spots[i], 0, image=self.images[color, icon], anchor="n")
            if len(group) > 1:
                self.create_text(self.spots[group[0]] + self.ICON * k * 0.6, round(24 * k), text=str(len(group)), anchor="w",
                                 fill="#ffffff" if self.over in group else ACCENT, font=(FONT, -round(12 * k), "bold"))
        if self.over is not None and self.over < len(self.spots):
            when, victim = self.marks[self.over]
            text = self.create_text(self.spots[self.over], 0, anchor="n", fill="#ffffff", font=(FONT, -round(11 * k), "bold"),
                                    text=f"{victim if victim.startswith(DIED) else 'Matou ' + victim}  {int(when) // 60}:{int(when) % 60:02d}")
            left, _, right, _ = self.bbox(text)
            self.move(text, max(0, 2 - left) - max(0, right + 2 - self.winfo_width()), 0)
        self.create_oval(0, 0, 0, 0, fill=TEXT, width=0, tags="knob")
        self._move()

    def _mark(self, icon):
        """O risco reto que cruza a barra e, com `icon`, a mira em cima dele, com as bordas suaves."""
        k, middle, half = self.k, round(24 * self.k), self.ICON * self.k / 2
        thick, r = 2 * max(1, round(self.k)), self.ICON * self.k * 0.32
        side = round(half) + thick
        y, x = np.mgrid[0:self.HEIGHT * k, -side:side] + 0.5  # o centro fica entre dois pixels: riscos retos nítidos

        def line(x0, y0, x1, y1):
            dx, dy = x1 - x0, y1 - y0
            t = np.clip(((x - x0) * dx + (y - y0) * dy) / (dx * dx + dy * dy), 0, 1)
            return np.hypot(x - x0 - t * dx, y - y0 - t * dy)
        near = line(0, middle + half + 2 * k, 0, self.y + 5 * k)
        if icon:
            near = np.minimum(near, np.abs(np.hypot(x, y - middle) - r))
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                near = np.minimum(near, line(dx * r * 0.5, middle + dy * r * 0.5, dx * (half - 1), middle + dy * (half - 1)))
        return np.clip(thick / 2 + 0.5 - near, 0, 1)

    def _move(self):
        x, r = self._x(self.at), 7 * self.k
        self.coords("played", self.pad, self.y, x, self.y)
        self.coords("knob", x - r, self.y - r, x + r, self.y + r)

    def _mark_at(self, e):
        half = self.ICON * self.k / 2
        near = [(abs(e.x - x), i) for i, x in enumerate(self.spots) if abs(e.x - x) <= half]
        return min(near)[1] if near and e.y < self.y - 7 * self.k else None

    def _hover(self, mark):
        if mark != self.over:
            self.over = mark
            self.draw()

    def _press(self, e):
        mark = self._mark_at(e)
        self.dragging = mark is None
        if mark is None:
            self._jump(e)
        else:
            self.go(max(0.0, self.marks[mark][0] - self.BEFORE))

    def _jump(self, e):
        self.go(min(1, max(0, (e.x - self.pad) / max(1, self.winfo_width() - 2 * self.pad))) * self.length)


class CardGrid(ctk.CTkScrollableFrame):
    """Cards lado a lado, esticados para ocupar a largura toda, com as fotos carregadas em segundo plano.

    `key(item)`: o que identifica a foto (itens com a mesma chave a dividem; "" = sem foto).
    `find(key, largura)`: o PNG dela; roda fora da janela principal. `post(função)`: roda a função na janela principal.
    `more()`: chamada pelo botão "Mostrar mais".
    """

    def __init__(self, parent, key, find, post, more):
        super().__init__(parent, fg_color="transparent", scrollbar_button_color=LINE, scrollbar_button_hover_color=MUTED)
        self.key, self.find, self.post = key, find, post
        self.cards, self.shown, self.left, self.columns = {}, [], 0, 0  # cards: item -> (card, textos)
        self.photos, self.asked, self.photo_width, self.photo_job, self.place_job = {}, set(), 0, None, None
        self.more_btn = ctk.CTkButton(self, text="Mostrar mais", command=more, corner_radius=2, text_color=ACCENT, fg_color=SOFT,
                                      hover_color=SOFT_HOVER, font=(FONT, 13), height=32)
        self._parent_canvas.bind("<Configure>", lambda _: self.replace(), add="+")

    def fill(self, shown, left, items, texts, command, edit, names):
        """Mostra `shown`; `left` é quantos ficaram de fora e `items`, todos os que ainda existem."""
        self.shown, self.left = shown, left
        for item in set(self.cards) - set(items):
            self.cards.pop(item)[0].destroy()
            if self.key(item) not in map(self.key, items):
                self.photos.pop(self.key(item), None)
                self.asked.discard(self.key(item))
        for item in shown:
            text = texts(item)
            if item not in self.cards or self.cards[item][1] != text:
                if item in self.cards:
                    self.cards[item][0].destroy()
                self.cards[item] = Card(self, *text, lambda item=item: command(item), lambda item=item: edit(item)), text
            card = self.cards[item][0]
            card.label(names(item))
            if self.key(item) in self.photos:
                card.show(self.photos[self.key(item)])
        self.columns = 0
        self.place()

    def replace(self):
        """Durante o arrasto da borda chegam dezenas de tamanhos por segundo: arruma os cards quando ele dá uma pausa."""
        if self.place_job:
            self.after_cancel(self.place_job)
        self.place_job = self.after(40, self.place)

    def place(self):
        """Quantos cards couberem por linha, esticados para ocupar a largura toda."""
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        room, gap = self._parent_canvas.winfo_width(), round(6 * scale)
        if room < 100:  # a janela ainda não foi desenhada
            return
        columns = max(1, int(room // (Card.WIDTH * scale + 2 * gap)))
        high, count = self._parent_canvas.winfo_height(), len(self.shown)
        text = round(Card.TEXT * scale) + 2 * gap

        def size(columns):
            """Largura do card e altura da foto, que cede até 15% se isso fizer todas as linhas caberem sem rolar."""
            width = room // columns - 2 * gap
            photo, free = width * 9 // 16, high // max(1, -(-count // columns)) - text
            return width, free if 0.85 * photo <= free < photo else photo, free >= 0.85 * photo
        # sobrando altura, menos cards por linha e maiores, enquanto todos couberem
        while columns > 2 and not self.left:
            width, _, fits = size(columns - 1)
            if not fits or width > Card.LARGEST * scale:
                break
            columns -= 1
        width, photo, _ = size(columns)
        for item in self.shown:
            self.cards[item][0].fit(width, photo)
        if columns != self.columns:
            self.columns = columns
            for card, _ in self.cards.values():
                card.grid_forget()
            for i, item in enumerate(self.shown):
                self.cards[item][0].grid(row=i // columns, column=i % columns, padx=gap, pady=gap)
            self.more_btn.grid_forget()
            if self.left:
                self.more_btn.configure(text=f"Mostrar mais ({self.left})")
                self.more_btn.grid(row=len(self.shown) // columns + 1, column=0, columnspan=columns, pady=10)
        # as fotos existem de 16 em 16 pixels; a sobra fica para fora do card
        size = -(-width // 16) * 16
        if size != self.photo_width:
            self.photo_width = size
            self.photos, self.asked = {}, set()
        if self.photo_job:
            self.after_cancel(self.photo_job)
        self.photo_job = self.after(150, self.load)  # espera a pessoa terminar de redimensionar

    def reveal(self, item):
        """Rola até o card ficar no meio da área visível."""
        if item not in self.shown:
            return
        self.update_idletasks()
        card, canvas = self.cards[item][0], self._parent_canvas
        total, high = self.winfo_height(), canvas.winfo_height()
        canvas.yview_moveto(max(0, card.winfo_y() + card.winfo_height() / 2 - high / 2) / max(1, total))

    def load(self):
        """Busca as fotos que faltam e põe nos cards."""
        self.photo_job = None
        wanted = [k for k in dict.fromkeys(map(self.key, self.shown)) if k and k not in self.asked]
        self.asked.update(wanted)
        if not wanted:
            return
        size = self.photo_width

        def load():
            def one(key):
                file = self.find(key, size)
                if file:
                    self.post(lambda: show(key, file))
            with ThreadPoolExecutor(3) as pool:
                list(pool.map(one, wanted))

        def show(key, file):
            if size != self.photo_width:  # a janela já mudou de tamanho
                return
            try:
                image = self.photos[key] = tk.PhotoImage(master=self, file=str(file))
            except tk.TclError:  # arquivo estragado: refaz na próxima vez
                file.unlink(missing_ok=True)
                return
            for item, (card, _) in self.cards.items():
                if self.key(item) == key:
                    card.show(image)
        threading.Thread(target=load, daemon=True).start()
