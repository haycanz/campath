"""Lê os códigos de mira do CS2: o atual (CS + 44 letras) e o antigo (CSGO-xxxxx-xxxxx-xxxxx-xxxxx-xxxxx).

O formato foi conferido com o projeto aberto akiver/csgo-sharecode.
"""
import re

LETTERS = "ABCDEFGHJKLMNOPQRSTUVWXYZabcdefhijkmnopqrstuvwxyz23456789"
CODE = re.compile(rf"(?<![A-Za-z0-9])(?:CSGO(?:-?[{LETTERS}]{{5}}){{5}}|CS[{LETTERS}]{{44}})(?![A-Za-z0-9])")
OLD_COLORS = {0: (250, 50, 50), 1: (50, 250, 50), 2: (250, 250, 50), 3: (50, 50, 250), 4: (50, 250, 250)}
OLD_PIXELS = 1080 / 480  # tamanho e espessura do código antigo, em pixels numa tela de 1080 linhas


def find(text):
    """O primeiro código de mira dentro de um texto, ou None."""
    m = CODE.search(text or "")
    return m[0] if m else None


def decode(code):
    """As opções da mira, com os nomes de game.CROSSHAIR. ValueError se o código não for válido."""
    if not CODE.fullmatch(code):
        raise ValueError("Isso não é um código de mira.")
    old = code.startswith("CSGO") and len(code) != 46
    n = 0
    for c in reversed(code[4:].replace("-", "") if old else code[2:]):
        n = n * len(LETTERS) + LETTERS.index(c)
    size = 18 if old else 32
    if n >= 256 ** size:
        raise ValueError("O código da mira está errado.")
    b = n.to_bytes(size, "big")
    if b[0] != sum(b[1:]) % 256:
        raise ValueError("O código da mira está errado. Copie de novo, inteiro.")
    if not old and b[1] == 1:
        return _current(b)
    if old and b[1] == 1:
        return _classic(b)
    if old and b[1] in (3, 4):
        return _pixels(b)
    raise ValueError("Esse código é de uma versão que o programa não conhece.")


def _screen(height):
    if not height:
        raise ValueError("O código da mira está errado.")
    return max(240, height)


def _flags(byte):
    return dict(dot=byte >> 6 & 1, t=byte >> 7)


def _current(b):
    bits = int.from_bytes(b[18:22], "little")
    gap = int.from_bytes(b[14:16], "little", signed=True)
    return dict(style=min(b[4] & 31, 9), recoil=b[4] >> 5 & 1, **_flags(b[4]), r=b[5], g=b[6], b=b[7], a=b[8],
                outline_r=b[9], outline_g=b[10], outline_b=b[11], outline_a=b[12], outline=min(b[13] >> 6, 2),
                thickness=min(b[13] & 63, 32), gap=min(3840, max(-3840, gap)), length=b[16], spread=b[17],
                split=bits & 127, inner=min(bits >> 7 & 127, 100) / 100, outer=(min(bits >> 14 & 127, 70) + 30) / 100,
                ratio=min(bits >> 21 & 127, 100) / 100, screen=_screen(int.from_bytes(b[2:4], "little")))


def _pixels(b):
    """Os códigos CSGO- que o CS2 gerou por poucos dias, já em pixels."""
    bits = int.from_bytes(b[10:14], "little")
    return dict(style=min(b[2] & 15, 9), recoil=b[2] >> 4 & 1, **_flags(b[2]), r=b[3], g=b[4], b=b[5], a=b[6],
                outline=min(b[13] >> 4 & 3, 2) if b[1] == 4 else b[2] >> 5 & 1, thickness=bits >> 23 & 31, gap=b[7],
                length=b[8], spread=b[9], split=bits & 127, inner=min(bits >> 7 & 31, 20) / 20,
                outer=min((bits >> 12 & 15) + 6, 20) / 20, ratio=min(bits >> 16 & 127, 100) / 100,
                screen=_screen(int.from_bytes(b[14:16], "little")))


def _classic(b):
    """O código do CS:GO, que o CS2 não importa mais: convertido para pixels, fica parecido, não idêntico."""
    signed = lambda x: x - 256 if x > 127 else x
    color = OLD_COLORS.get(b[10] & 7, (b[4], b[5], b[6]))
    style = (b[13] & 15) >> 1
    return dict(classic=True, style=style if style in (4, 5) else 2, recoil=b[8] >> 7, dot=b[13] >> 4 & 1, t=b[13] >> 7,
                r=color[0], g=color[1], b=color[2], a=b[7] if b[13] >> 6 & 1 else 200, outline=b[10] >> 3 & 1,
                thickness=min(32, max(1, round(b[12] / 10 * OLD_PIXELS))), length=min(255, round(b[14] / 10 * OLD_PIXELS)),
                gap=max(0, round(4 + signed(b[2]) / 10)), split=b[8] & 7, inner=min(10, b[10] >> 4) / 10,
                outer=min(10, max(3, b[11] & 15)) / 10, ratio=min(10, b[11] >> 4) / 10, screen=1080)
