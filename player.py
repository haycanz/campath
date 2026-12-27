"""Mini player: toca em laço a prévia de um estilo ou de uma transição."""
import re
import tkinter as tk
import unicodedata
from pathlib import Path

import numpy as np

FOLDER = Path(__file__).resolve().parent / "previas"  # no .exe vai junto do código, em _internal
WIDTH, HEIGHT, RATE = 176, 99, 12  # cada arquivo é uma coluna de quadros desse tamanho, a 12 por segundo
BACK = 22, 32, 45  # cor do quadro em volta da prévia (CARD, em visual.py)
_strips = {}


def file_of(name):
    plain = unicodedata.normalize("NFKD", name.split(" (")[0]).encode("ascii", "ignore").decode().lower()
    return FOLDER / (re.sub(r"[^a-z0-9]+", "_", plain).strip("_") + ".png")


def _strip(master, name):
    if name not in _strips:
        try:
            _strips[name] = tk.PhotoImage(master=master.winfo_toplevel().nametowidget("."), file=str(file_of(name)))
        except tk.TclError:  # sem prévia: o programa funciona igual
            _strips[name] = None
    return _strips[name]


def _faded(master, strip, keep=0.3):
    """O primeiro quadro de uma prévia, escurecido: `keep` é quanto sobra da imagem sobre o fundo."""
    raw = master.tk.call(strip, "data", "-format", "ppm", "-from", 0, 0, WIDTH, HEIGHT)
    pixels = np.frombuffer(raw, "u1")[-WIDTH * HEIGHT * 3:].reshape(-1, 3)
    pixels = np.rint(np.array(BACK) + (pixels - np.array(BACK, float)) * keep).astype("u1")
    return tk.PhotoImage(master=master, data=b"P6 %d %d 255\n" % (WIDTH, HEIGHT) + pixels.tobytes(), format="ppm")


class Player(tk.Canvas):
    def __init__(self, parent, name=None, bg="#0f141a", command=None):
        super().__init__(parent, width=WIDTH, height=HEIGHT, bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2" if command else "")
        self.name, self.frames, self.at, self.job = None, 0, 0, None
        self.picture = self.create_image(0, 0, anchor="nw")
        self.empty = self.create_text(WIDTH // 2, HEIGHT // 2, text="Sem prévia", fill="#8fa5ba", state="hidden")
        if command:
            self.bind("<Button-1>", lambda _: command())
        self.bind("<Destroy>", lambda _: self.stop())
        if name:
            self.show(name)

    def dim(self):
        """Prévia parada e escurecida: estilo que não dá para escolher agora."""
        self.stop()
        strip = _strip(self, self.name) if self.name else None
        if strip:
            self.dimmed = _faded(self, strip)
            self.itemconfigure(self.picture, image=self.dimmed)
            self.coords(self.picture, 0, 0)
        self.configure(cursor="")

    def show(self, name):
        """Troca a prévia; se já é a que está tocando, continua de onde está."""
        if name == self.name:
            return
        self.name, strip = name, _strip(self, name)
        self.frames, self.at = (strip.height() // HEIGHT if strip else 0), 0
        self.itemconfigure(self.picture, image=strip or "")
        self.itemconfigure(self.empty, state="hidden" if strip else "normal")
        self.coords(self.picture, 0, 0)
        if self.frames > 1 and not self.job:
            self.job = self.after(1000 // RATE, self._next)

    def _next(self):
        self.job = None
        if self.frames < 2:
            return
        if self.winfo_viewable():  # janela escondida não gasta processamento
            self.at = (self.at + 1) % self.frames
            self.coords(self.picture, 0, -self.at * HEIGHT)
        self.job = self.after(1000 // RATE, self._next)

    def stop(self):
        if self.job:
            self.after_cancel(self.job)
            self.job = None
