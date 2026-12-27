"""Ajustes pedidos por escrito: entende frases como "mais devagar no começo e um pouco mais longe"."""
import re
import unicodedata
from dataclasses import dataclass, replace

START, END = "start", "end"


@dataclass(frozen=True)
class Tweak:
    """O que muda num campath em relação ao que o estilo faria sozinho."""
    speed: tuple = (1.0, 1.0, 1.0)     # clipe todo, começo, fim
    distance: tuple = (1.0, 1.0, 1.0)
    fov: tuple = (1.0, 1.0, 1.0)
    fov_exact: float | None = None
    height: float = 0.0                # unidades do jogo; um jogador em pé tem 72
    side: int = 0                      # 1 = à esquerda do jogador, -1 = à direita
    angle: float | None = None         # 0 = de frente para ele, 90 = de lado, 180 = atrás
    exact: bool = False                # o lado e o ângulo vêm de uma seta: valem mais que a distância ideal
    smooth: float = 1.0
    tilt: float = 0.0                  # graus
    before: float = 0.0                # segundos a mais no começo
    after: float = 0.0                 # segundos a mais no fim
    finish: str | None = None          # "arrive" acaba quando a câmera chega aos olhos; "kill" mostra a kill
    center: bool | None = None
    zoom_in: bool | None = None
    zoom_out: bool | None = None
    style: str | None = None


LIMITS = dict(speed=(0.35, 2.5), distance=(0.4, 3.0), fov=(0.4, 1.8), height=(-70, 220), smooth=(0.25, 20), tilt=(-30, 30),
              before=(-4, 8), after=(-4, 8))


def plain(text):
    return unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()


# palavra -> (o que muda, sentido). O sentido é o de pedir "mais" aquilo.
WORDS = [
    (r"devagar|lent[oa]s?|lentamente|calm[oa]", "speed", -1), (r"rapid[oa]s?|rapidamente|veloz|depressa|corrid[oa]", "speed", 1),
    (r"velocidade", "speed", 1),
    (r"longe|afastad[oa]|distante|distancia", "distance", 1), (r"pert[oi]nho|perto|proxim[oa]|colad[oa]|coladinh[oa]", "distance", -1),
    (r"alt[oa]|altura|elevad[oa]|(?:de|pra|para|por) cima", "height", 1), (r"baix[oa]|rente|(?:de|por) baixo", "height", -1),
    (r"zoom|fechad[oa]", "fov", -1), (r"fov|abert[oa]|campo de visao", "fov", 1),
    (r"suav\w*|smooth|lis[oa]|fluid[oa]|estavel", "smooth", 1),
    (r"trem\w*|zig\w*(?:[ -]?zag\w*)?|tranco\w*|sacud\w*|balanc\w*|brusc[oa]s?|sec[oa]|gir\w*|rodopi\w*|rodando|voltas|curvas?|travad\w*", "smooth", -1),
    (r"inclina\w*|tort[oa]|tombad[oa]", "tilt", 1), (r"ret[oa]|nivelad[oa]", "tilt", -1),
    (r"long[oa]|comprid[oa]|duracao|dur\w+", "length", 1), (r"curt[oa]|breve", "length", -1),
]
# verbos que já dizem a direção
VERBS = [
    (r"afast\w+|recu[ae]\w*", "distance", 1), (r"aproxim\w+|chega\w* (?:mais )?(?:perto|junto)", "distance", -1),
    (r"sub[aei]\w*|sobe\w*|sobir|levant\w+|ergu\w+", "height", 1), (r"desc[ae]\w*|abaix\w+", "height", -1),
    (r"desaceler\w+|fre[ai]\w*|segur\w+", "speed", -1), (r"aceler\w+|apress\w+", "speed", 1),
    (r"suaviz\w+|alis\w+|estabiliz\w+", "smooth", 1), (r"encurt\w+", "length", -1), (r"along\w+|estic\w+|prolong\w+", "length", 1),
    (r"abr[aei]\w* (?:mais )?(?:a |o )?(?:imagem|camera|fov|visao|zoom)", "fov", 1), (r"fech[ae]\w* (?:mais )?(?:a |o )?(?:imagem|camera|fov|visao|zoom)", "fov", -1),
]
MORE = r"\b(?:aument\w+|sub[ai]r? [ao]|mais|bota\w*|coloca\w*|quero|queria|deix\w+|fa[zc]\w*|pod\w+|dev\w+|poe|precis\w+)\b"
LESS = r"\b(?:diminu\w+|reduz\w*|menos|tir[ae]\w*|remov\w+|sem|evit\w+|par[ae] de|corrig\w+|corrij\w+|arrum\w+)\b"
COMPLAINT = r"\b(?:demais|tao|tanto|ta|esta|estava|tava|ficou|fica|ficando|exagerad\w+|excessiv\w+)\b"
HEAD = r"\b(?:no|do|ao|pro|para o|na|logo no|so no) (?:comeco|inicio|comecinho|entrada|partida)\b|\b(?:inicial|quando comeca|assim que comeca)\b"
TAIL = r"\b(?:no|do|ao|pro|para o|na|so no|perto do) (?:fim|final|finalzinho|chegada)\b|\b(?:quando chega|ao chegar|antes de chegar)\b"
NAMES = dict(speed="velocidade", distance="distância", fov="FOV", height="altura", smooth="suavidade", tilt="inclinação")
EXAMPLES = ("mais devagar no começo", "um pouco mais longe e mais alto", "está girando demais", "FOV 70",
            "pela esquerda", "começar 1 segundo antes", "acabar antes do tiro", "trocar para Órbita")


def _number(text):
    m = re.search(r"(\d+(?:[.,]\d+)?)", text)
    return float(m[1].replace(",", ".")) if m else None


def _strength(text):
    if re.search(r"\b(?:um pouc\w+|pouquinho|levemente|leve|ligeiramente|tiquinho|so um)\b", text):
        return 0.5
    return 2.0 if re.search(r"\b(?:muito mais|bem mais|bastante|muito menos|bem menos|dobro|bem|extremamente|mt)\b", text) else 1.0


def _wish(text, last):
    """+1 se a frase pede mais daquilo que nomeia, -1 se pede menos ou reclama; None se não diz."""
    if re.search(r"\b(?:pouc[oa]|falta\w*)\b", text) and not re.search(r"\bum pouc", text):
        return 1
    if re.search(r"\bnao\b", text):
        return -1
    if re.search(LESS, text):
        return -1
    # "mais longe", mesmo em "ficou ruim, deixa mais longe", é pedido; "está longe demais" é reclamação
    if re.search(r"\bmais\b", text) and not re.search(r"\b(?:demais|tao|tanto)\b", text):
        return 1
    if re.search(COMPLAINT, text) or re.search(r"\bmuit[oa]s?\b", text):
        return -1
    return 1 if re.search(MORE, text) else last


def _scale(old, zone, factor, limits):
    spot, out = {None: 0, START: 1, END: 2}[zone], list(old)
    out[spot] = min(limits[1], max(limits[0], out[spot] * factor))
    return tuple(out)


def _percent(now, before):
    return f"{(now / before - 1) * 100:+.0f}%".replace("-", "−")


def parse(text, tweak=Tweak(), styles=()):
    """Lê o pedido. Devolve (novo Tweak, lista do que entendeu, trechos que não entendeu)."""
    done, lost, last = [], [], None
    # vírgula entre números é decimal
    pieces = re.split(r"(?<!\d),|,(?!\d)|[;\n!?]|\.(?!\d)|\b(?:mas|porem|porém|e tamb[eé]m|e|al[eé]m disso)\b", text)
    for raw in pieces:
        s = plain(raw).strip()
        if len(s) < 3:
            continue
        zone = START if re.search(HEAD, s) else END if re.search(TAIL, s) else None
        where = {None: "", START: " no começo", END: " no fim"}[zone]
        old, said = tweak, None
        value, size = _number(s), _strength(s)
        wish = _wish(s, last)
        minus = wish == -1

        style = next((name for name in styles if re.search(rf"\b{re.escape(plain(name.split(' (')[0]))}\b", s)), None)
        shot = r"(?:tir\w+|dispar\w+|kill|atir\w+|mat\w+)"
        if style and re.search(r"\b(?:troc\w+|mud\w+|us[ae]\w*|estilo|vir\w+|coloc\w+|bot\w+)\b", s) or style and plain(style.split(" (")[0]) == s:
            tweak, said = replace(tweak, style=style), f"estilo {style.split(' (')[0]}"
        elif re.search(rf"\b(?:antes d[aeo]\w*(?: \w+){{0,5}} {shot}|sem (?:mostrar )?(?:o |a |os )?{shot}|nao (?:mostr\w+|apare\w+|quero ver)(?: \w+)? {shot}|"
                       r"(?:assim que|quando) (?:a camera )?cheg\w+(?: \w+){0,3} (?:nele|jogador|olhos|player|pov))\b", s) \
                and re.search(r"acab\w+|termin\w+|par[ae]\w*|cort\w+|sem|nao|fim|encerr\w+", s):
            tweak, said = replace(tweak, finish="arrive", after=0.0), "acaba quando a câmera chega aos olhos, antes do tiro"
        elif re.search(rf"\b(?:mostr\w+|ver|apare\w+|inclu\w+|ate)\b(?: \w+){{0,2}} {shot}\b", s):
            tweak, said = replace(tweak, finish="kill"), "continua até depois da kill"
        elif re.search(r"\b(?:comec\w+|inici\w+)\b", s) and re.search(r"\b(?:antes|cedo|depois|tarde|atrasad\w+)\b", s):
            t = (value or size) * (-1 if re.search(r"depois|tarde|atrasad", s) else 1)
            tweak, said = replace(tweak, before=_clip(tweak.before + t, "before")), f"começa {abs(t):g} s {'antes' if t > 0 else 'depois'}"
        elif re.search(r"\b(?:termin\w+|acab\w+|encerr\w+|par[ae]r?|dur\w+)\b", s) and re.search(r"\b(?:antes|cedo|depois|tarde)\b", s):
            t = (value or size) * (-1 if re.search(r"antes|cedo", s) else 1)
            tweak, said = replace(tweak, after=_clip(tweak.after + t, "after")), f"acaba {abs(t):g} s {'depois' if t > 0 else 'antes'}"
        elif re.search(r"\b(?:centr\w+|enquadr\w+|fora d[oa] (?:tela|quadro|imagem)|meio da (?:tela|imagem))\b", s):
            off = bool(re.search(r"\b(?:nao precis\w+|sem|tir\w+|descentr\w+)\b", s))
            tweak, said = replace(tweak, center=not off), "jogador " + ("livre do centro" if off else "no centro da tela")
        elif re.search(r"\bzoom in\b|\bfech\w+ (?:o zoom |a imagem )?(?:aos poucos|devagar|lentamente)", s):
            tweak, said = replace(tweak, zoom_in=not minus), "sem zoom in" if minus else "zoom in até a kill"
        elif re.search(r"\bzoom out\b|\babr\w+ (?:o zoom |a imagem )?(?:aos poucos|devagar|lentamente)", s):
            tweak, said = replace(tweak, zoom_out=not minus), "sem zoom out" if minus else "zoom out até o fim"
        elif re.search(r"\bfov\b", s) and value and 20 <= value <= 130 and not re.search(r"%|graus a|por cento", s):
            tweak, said = replace(tweak, fov_exact=min(120, max(30, value)), fov=(1.0, 1.0, 1.0)), f"FOV {min(120, max(30, value)):g}"
        elif re.search(r"\besquerd[ao]\b", s) or re.search(r"\bdireita\b|\b(?:lado|pelo) direito\b", s):
            left = bool(re.search(r"\besquerd", s)) != minus  # "não pela esquerda" é pela direita
            if re.search(r"inclin\w+|tomb\w+", s):
                t = (value or 6 * size) * (-1 if left else 1)
                tweak, said = replace(tweak, tilt=_clip(tweak.tilt + t, "tilt")), f"inclinada {abs(t):g}° para a {'esquerda' if left else 'direita'}"
            else:
                tweak = replace(tweak, side=1 if left else -1)
                said = f"câmera à {'esquerda' if left else 'direita'} do jogador"
        elif re.search(r"\b(?:outro lado|lado (?:oposto|contrario))\b", s):
            tweak, said = replace(tweak, side=-tweak.side or 1), "câmera do outro lado do jogador"
        elif not minus and (m := re.search(r"\b(de|pela|por|mais (?:de|pela|por)|na) (frente|tras|costas|lado)\b|\b(atras)\b", s)):
            angle = {"frente": 15.0, "lado": 90.0}.get(m[2], 170.0)
            tweak, said = replace(tweak, angle=angle), {15.0: "câmera de frente", 90.0: "câmera de lado"}.get(angle, "câmera por trás")
        else:
            found = [(k, d, False) for w, k, d in VERBS if re.search(rf"\b(?:{w})\b", s)][:1] \
                or [(k, d, True) for w, k, d in WORDS if re.search(rf"\b(?:{w})\b", s)][:1]
            for kind, sense, word in found:
                # verbo: "não sobe tanto" inverte; palavra: vale o pedido ou a reclamação
                way = sense * ((wish or 1) if word else (-1 if re.search(r"\bnao\b|\bmenos\b|demais|\btanto\b", s) else 1))
                if kind == "smooth" and word and sense < 0 and wish != 1:
                    way = 1  # falar de giro ou tremida, sem pedir mais, é reclamar
                factor = 2.0 if re.search(r"\bdobr\w+\b", s) else 0.5 if re.search(r"\bmetade\b", s) else None
                if factor:  # "metade" e "dobro" já dizem o sentido
                    way = 1 if factor > 1 else -1
                percent = value / 100 if value and re.search(r"%|por cento|porcento", s) else None
                step = percent or 0.35 * size
                if kind in ("speed", "distance", "fov"):
                    f = factor or (1 + step if way > 0 else 1 / (1 + step) if not percent else max(0.2, 1 - percent))
                    if kind == "fov" and not percent and not factor:
                        f = 1 + 0.2 * size if way > 0 else 1 / (1 + 0.2 * size)
                    was = getattr(tweak, kind)
                    tweak = replace(tweak, **{kind: _scale(was, zone, f, LIMITS[kind])})
                    i = {None: 0, START: 1, END: 2}[zone]
                    said = f"{NAMES[kind]}{where} {_percent(getattr(tweak, kind)[i], was[i])}"
                elif kind == "height":
                    t = way * (value if value and not percent else 28 * size)
                    tweak, said = replace(tweak, height=_clip(tweak.height + t, "height")), f"câmera {'mais alta' if t > 0 else 'mais baixa'}"
                elif kind == "smooth":
                    tweak = replace(tweak, smooth=_clip(tweak.smooth * (2.5 ** size if way > 0 else 2.5 ** -size), "smooth"))
                    said = "movimento mais suave, com menos giros" if way > 0 else "movimento mais solto"
                elif kind == "tilt":
                    t = 0.0 if way < 0 else _clip(tweak.tilt + (value or 6 * size), "tilt")
                    tweak, said = replace(tweak, tilt=t), "sem inclinação" if t == 0 else f"inclinada {t:g}°"
                else:
                    t = way * (value if value and "seg" in s else size)
                    tweak, said = replace(tweak, before=_clip(tweak.before + t, "before")), f"{abs(t):g} s mais {'longo' if t > 0 else 'curto'}"
        last = wish
        if said is None:
            lost.append(raw.strip())
        elif tweak == old and said not in done:
            done.append(said + " (já estava assim ou no limite)")
        elif said not in done:
            done.append(said + (" (vale no clipe todo)" if where and where not in said and said.startswith(("câmera", "movimento", "inclinada")) else ""))
    return tweak, done, lost


def _clip(value, name):
    return min(LIMITS[name][1], max(LIMITS[name][0], value))


def between(old, new, part):
    """Só uma parte da mudança: usado quando ela inteira não cabe no lugar."""
    mix = lambda a, b: a + (b - a) * part
    changes = {}
    for name in ("speed", "distance", "fov"):
        changes[name] = tuple(mix(a, b) for a, b in zip(getattr(old, name), getattr(new, name)))
    for name in ("height", "smooth", "tilt", "before", "after"):
        changes[name] = mix(getattr(old, name), getattr(new, name))
    return replace(new, **changes)
