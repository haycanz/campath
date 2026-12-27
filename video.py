"""Toca um vídeo com som dentro da janela, pelo Media Foundation, que já vem no Windows."""
import ctypes
import tkinter as tk
from ctypes import POINTER, byref, c_float, c_int, c_int64, c_ushort, c_void_p, c_wchar_p

from comtypes import COMMETHOD, GUID, HRESULT, COMError, IUnknown

STOPPED, PLAYING, PAUSED = 1, 2, 3
TICKS = 10_000_000  # o Windows conta o tempo em centenas de nanossegundos
BY_TIME = GUID()    # a posição é um tempo


class _Value(ctypes.Structure):
    """PROPVARIANT com um inteiro de 64 bits."""
    _fields_ = [("kind", c_ushort), ("_", c_ushort * 3), ("number", c_int64), ("_end", c_int64)]


def _do(name, *args):
    return COMMETHOD([], HRESULT, name, *((["in"], kind) for kind in args))


class _Player(IUnknown):
    """IMFPMediaPlayer, de mfplay.h. A ordem é a do Windows; os métodos sem uso só guardam o lugar."""
    _iid_ = GUID("{A714590A-58AF-430A-85BF-44F5EC838D85}")
    _methods_ = [
        _do("Play"), _do("Pause"), _do("Stop"), _do("FrameStep"),
        _do("SetPosition", POINTER(GUID), POINTER(_Value)), _do("GetPosition", POINTER(GUID), POINTER(_Value)),
        _do("GetDuration", POINTER(GUID), POINTER(_Value)),
        _do("SetRate", c_float), _do("GetRate", c_void_p), _do("GetSupportedRates", c_int, c_void_p, c_void_p),
        _do("GetState", POINTER(c_int)),
        *(_do(name) for name in ("CreateMediaItemFromURL", "CreateMediaItemFromObject", "SetMediaItem", "ClearMediaItem",
                                 "GetMediaItem", "GetVolume")),
        _do("SetVolume", c_float),
        *(_do(name) for name in ("GetBalance", "SetBalance", "GetMute", "SetMute", "GetNativeVideoSize", "GetIdealVideoSize",
                                 "SetVideoSourceRect", "GetVideoSourceRect", "SetAspectRatioMode", "GetAspectRatioMode",
                                 "GetVideoWindow")),
        _do("UpdateVideo"),
        *(_do(name) for name in ("SetBorderColor", "GetBorderColor", "InsertEffect", "RemoveEffect", "RemoveAllEffects")),
        _do("Shutdown")]


class Video(tk.Frame):
    """A imagem do vídeo. Lança OSError se o Windows não tiver o Media Foundation (edições N)."""

    def __init__(self, parent, path, width, height, volume=1.0):
        super().__init__(parent, width=width, height=height, bg="#000000")
        self.player = None
        self.update_idletasks()
        made = POINTER(_Player)()
        create = ctypes.WinDLL("mfplay").MFPCreateMediaPlayer
        create.argtypes = [c_wchar_p, c_int, c_int, c_void_p, c_void_p, POINTER(POINTER(_Player))]
        create.restype = ctypes.HRESULT
        create(str(path), 1, 0, None, self.winfo_id(), byref(made))  # 1: começa a tocar assim que abrir
        self.player = made
        self.volume(volume)
        for event in ("<Configure>", "<Expose>"):
            self.bind(event, lambda _: self._call("UpdateVideo"), add="+")
        self.bind("<Destroy>", lambda _: self.close(), add="+")

    def _call(self, name, *args):
        """Devolve se deu certo: enquanto o vídeo abre, quase tudo é recusado."""
        if not self.player:
            return False
        try:
            getattr(self.player, name)(*args)
            return True
        except (COMError, OSError):
            return False

    def _time(self, name):
        value = _Value()
        return value.number / TICKS if self._call(name, byref(BY_TIME), byref(value)) else 0.0

    @property
    def state(self):
        value = c_int()
        self._call("GetState", byref(value))
        return value.value

    @property
    def position(self):
        return self._time("GetPosition")

    @property
    def length(self):
        return self._time("GetDuration")

    def seek(self, seconds):
        value = _Value(kind=20, number=int(max(0.0, seconds) * TICKS))  # 20: inteiro de 64 bits
        self._call("SetPosition", byref(BY_TIME), byref(value))

    def toggle(self):
        self._call("Pause" if self.state == PLAYING else "Play")

    def volume(self, value):
        self._call("SetVolume", float(value))

    def close(self):
        """Solta o arquivo, que assim pode ser movido ou apagado."""
        if self.player:
            self._call("Shutdown")
            self.player = None
