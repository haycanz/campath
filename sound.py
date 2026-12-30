"""Deixa o CS2 mudo no mixer do Windows. O volume do próprio jogo não serve: o vídeo gravado também sairia sem som."""
import threading

import comtypes
from pycaw.pycaw import AudioUtilities

from paths import ROOT


# existe enquanto o CS2 está mudo por nossa causa: se o programa travar, a próxima sessão sabe que deve devolver o som
MARK = ROOT / "som_mudo.tmp"


class Mute:
    """Mudo enquanto o CS2 estiver aberto, menos com `loud` ligado (a demo inteira, que é para assistir); devolve o som no fim, porque o Windows guarda o mudo de cada programa."""

    def __init__(self, running):
        self._running, self._stop, self._thread = running, threading.Event(), None
        self.loud = False

    def start(self):
        self.loud = False
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(5)

    def _work(self):
        comtypes.CoInitialize()
        muted, seen, idle, ours = {}, False, 0, MARK.exists()
        try:
            while not self._stop.wait(0.3):
                try:  # o jogo pode abrir outra saída de som se o fone ou a caixa mudar
                    for s in AudioUtilities.GetAllSessions():
                        if not s.Process or s.Process.name().lower() != "cs2.exe":
                            continue
                        if self.loud:  # só tira o mudo que é nosso; o que o usuário pôs fica
                            if muted.pop(s.InstanceIdentifier, None):
                                s.SimpleAudioVolume.SetMute(0, None)
                                MARK.unlink(missing_ok=True)
                            continue
                        if not s.SimpleAudioVolume.GetMute():
                            MARK.touch()
                            s.SimpleAudioVolume.SetMute(1, None)
                        elif not ours or s.InstanceIdentifier in muted:
                            continue  # o usuário já deixava mudo, ou já está na lista
                        muted[s.InstanceIdentifier] = s.SimpleAudioVolume
                except Exception:  # sem placa de som, ou o jogo fechou no meio: tenta de novo
                    pass
                idle += 1
                if idle % 10 == 0:
                    alive = self._running()
                    if seen and not alive:
                        break
                    seen = seen or alive
        finally:
            for volume in muted.values():
                try:
                    volume.SetMute(0, None)
                    MARK.unlink(missing_ok=True)
                except Exception:
                    pass
            muted.clear()
            comtypes.CoUninitialize()
