"""Cria os campaths: escolhe onde a câmera passa, para onde olha e o FOV.

A câmera nunca atravessa o mapa: as posições possíveis são escolhidas em espaço aberto, todo trecho é
testado contra a geometria real (mapgeo) e a curva final, a mesma que o HLAE executa, é conferida tick a tick.
"""
from dataclasses import dataclass, field, replace
from itertools import groupby
from xml.sax.saxutils import quoteattr

import numpy as np

import routes
from ajustes import Tweak
from demo import DEFUSE, GRENADE, PICKUP, PLANT, SCOPE, SPRAY, TICKRATE

SMOKE_RADIUS = 160
EYE, DUCK = 64, 18
CENTER = 42            # meio do corpo: é o que fica no centro da imagem
CLEARANCE = 10         # distância mínima entre a câmera e qualquer superfície
STEP = 0.25            # segundos entre as posições escolhidas para a câmera
KEYS_PER_STEP = 2      # pontos do campath em cada intervalo desses
PRE, POST = 3.0, 2.0   # margem antes da primeira e depois da última kill
POV_POST = 1.0         # margem depois da última kill nos clipes de POV e fake POV; antes da primeira vale PRE
POST_DEATH = 1.5       # margem depois da morte, nos clipes de quem morreu
IDLE = 8.0             # segundos no mesmo lugar, sem fazer nada, para o POV do round cortar o trecho
IDLE_RADIUS = 48       # quanto ele pode se mexer e ainda contar como parado
IDLE_MARGIN = 1.0      # quanto do trecho parado fica antes e depois do corte
MAX_GAP = 8.0          # kills mais distantes que isso viram campaths separados
ZOOM = 0.76            # fração do FOV no instante da kill, com o zoom ligado
SLOW_ZOOM = 0.6        # fração do FOV com o zoom in/out todo fechado
TRACK_FOV = 32         # FOV do Corpo caindo quando há espaço para a câmera ficar longe
TRACK_MAX = 40         # o maior FOV dele, mesmo de perto
TRACK_VIEW = 125, 74   # altura da imagem nele, em unidades do jogo, no começo e no fim do zoom
TRACK_STILL = 100      # a mesma altura, fixa, com o zoom in desligado
BODY_VIEW = 64         # altura mínima da imagem, em unidades do jogo, para o corpo caindo caber nela
SWAP = 24.0            # a esta distância dos olhos o jogo troca o corpo do jogador pelas mãos
POV_FOV = 90.0         # FOV do jogo em primeira pessoa
FLIGHTS = 5            # caminhos testados no Voo antes de escolher o mais suave
DIVE = 1.1             # segundos que a câmera leva para entrar no jogador
POV_LEAD = 0.25        # chega aos olhos este tempo antes do primeiro tiro
QUIET_LEAD = 0.4       # em Inimigos a câmera chega aos olhos este tempo antes do primeiro tiro
ARRIVED = 6            # ticks entre essa chegada e o fim do clipe
CUT_LEAD = 0.5         # os estilos de introdução cortam para o POV este tempo antes do primeiro tiro

tweak = Tweak()        # ajustes pedidos por escrito para o clipe que está sendo refeito; ver remake

KILLER, VICTIMS, BOTH = "Quem fez as kills", "Quem morreu", "Ambos"
NOBODY = "Ninguém (só as ações marcadas)"
FRONT, SIDE = "De frente", "De lado"  # câmera nos sprays
POV = "Entra na primeira pessoa (POV)"
POV_ONLY = "POV do jogador (com killfeed)"  # sem campath: só a visão de quem fez as kills
FAKE_POV = "Fake POV (mirv_pov)"  # o mesmo trecho, com a demo aberta como se tivesse sido gravada por esse jogador
POVS = (POV_ONLY, FAKE_POV)
AUTO = "Automático"
APPROACH, PULL, ENEMIES, FLY = "Aproximação no rosto", "Recuo", "Inimigos até o POV", "Voo até o jogador"
GROUP, SHOULDER, TRACK, BOOTS = "Grupo (câmera baixa)", "Ombro (colado atrás)", "Corpo caindo", "Botas correndo"
SEQUENCE = "Sequência (volta no jogador)"  # ver sequencia.py
CHASE, ORBIT, FACE = "Perseguição (por trás)", "Órbita (gira em volta)", "Frontal (rosto do jogador)"


@dataclass(frozen=True)
class Look:
    """Movimento em volta de um jogador. Os pares são (início, fim)."""
    angles: tuple                   # 0 = de frente, 180 = atrás
    frame: tuple | None = None      # altura que cabe na imagem, em unidades do jogo (um jogador em pé tem 72)
    focus: tuple = ("body", "body")  # para onde olha: body, face, feet ou hands
    length: float | None = None     # segundos antes do corte para o POV; None = acompanha até depois das kills
    tilt: tuple = (0.0, 0.0)        # inclinação do horizonte, em graus
    lift: float = 15.0              # altura preferida da câmera em relação aos olhos
    heights: tuple = (-8, 18, 50)
    change: tuple = (0.0, 1.0)      # em que parte do clipe o movimento acontece
    lead: float = 0.0               # olha para a frente do jogador, que fica fora do centro


STYLES = {
    AUTO: None,
    APPROACH: Look((22, 12), (130, 38), ("body", "face"), 2.0, (0, 4), -4, (-20, -8, 4, 18)),
    PULL: Look((35, 25), (38, 170), ("face", "body"), 2.2, (-7, 0), -8, (-30, -14, 2, 18)),
    SEQUENCE: None,
    ENEMIES: None,
    FLY: None,
    GROUP: None,
    SHOULDER: Look((158, 158), (85, 85), ("face", "face"), lift=4, heights=(-8, 4, 16), lead=250),
    TRACK: None,
    BOOTS: Look((140, 115), (44, 44), ("feet", "feet"), 1.8, lift=-48, heights=(-52, -44, -34)),
    CHASE: Look((155, 155)),
    ORBIT: Look((170, 50)),
    FACE: Look((30, 30)),
    POV: Look((165, 170)),
    POV_ONLY: None,
    FAKE_POV: None,
}
HELP = {
    AUTO: "O programa olha cada jogada e escolhe o estilo que combina com ela.",
    APPROACH: "A câmera chega perto do rosto e o clipe acaba antes de ele atirar.",
    PULL: "Começa colada no jogador, se afasta e corta para a visão dele.",
    SEQUENCE: "Uma volta contínua no jogador: frente, alto, rosto, ombro e olhos. Depois da kill, mostra a vítima caindo.",
    ENEMIES: "Mostra quem vai morrer, voa até os olhos de quem mata e acaba antes do tiro.",
    FLY: "Vem voando de longe, por trás, e entra na visão do jogador.",
    GROUP: "Câmera baixa e quase parada, com os colegas que estiverem perto.",
    SHOULDER: "Segue colada no ombro, mostrando para onde ele atira.",
    TRACK: "Com FOV baixo, segue o corpo de quem morreu caindo. Você escolhe o lado da câmera e o zoom.",
    BOOTS: "Rente ao chão, mostra os pés e corta para a visão do jogador.",
    CHASE: "Segue o jogador por trás, ou do lado que você escolher nas setas.",
    ORBIT: "Gira em volta do jogador.",
    FACE: "Mostra o jogador de frente o tempo todo.",
    POV: "Segue por trás e entra nos olhos dele antes do primeiro tiro.",
    POV_ONLY: "A visão do jogador, de 3 s antes da primeira kill até 1 s depois da última, sem campath.",
    FAKE_POV: "O mesmo trecho do POV, como se o próprio jogador tivesse gravado a demo (mirv_pov), com a HUD normal do jogo. Recarrega a demo.",
}
# não valem com "Quem morreu": cortam para a primeira pessoa antes da morte, são a visão de quem matou ou (Frontal) o rosto
NOT_VICTIMS = (SEQUENCE, ENEMIES, FLY, GROUP, FACE, *POVS)
ONLY_VICTIMS = (TRACK,)  # filmam quem morreu: não valem com "Quem fez as kills"


def style_for(style, who):
    """O estilo pedido, ou o que entra no lugar dele se não servir para quem aparece."""
    if who == VICTIMS:
        return TRACK if style in NOT_VICTIMS else style
    return AUTO if style in ONLY_VICTIMS and who != BOTH else style


SPARE = (CHASE, ORBIT, FACE)  # usados quando o estilo pedido não cabe no lugar
# câmera das ações: movimento, segundos antes e depois
C4 = dict(frame=(40, 130), focus=("hands", "body"), change=(0.55, 0.9), lift=5, heights=(-20, 0, 18, 50))
SHOTS = {
    PICKUP: (Look((40, 25)), 2.5, 1.5),
    PLANT: (Look((45, 20), **C4), 1.0, 1.5),
    DEFUSE: (Look((60, 25), **C4), 1.0, 1.5),
    SPRAY: {FRONT: (Look((18, 18)), 1.0, 1.0), SIDE: (Look((90, 90)), 1.0, 1.0)},
    SCOPE: (Look((12, 12)), 0.0, 1.0),
}
SCOPE_MAX = 6.0        # segundos de scope mostrados antes da kill
SCOPE_ZOOM = 0.5       # fração do FOV no fim do zoom lento
GRENADE_NAME = "Segue a granada até a vítima"


@dataclass(frozen=True)
class Track:
    """Opções do Corpo caindo."""
    spot: int | None = None  # onde fica a câmera, em graus: 0 = na frente do jogador, 90 = à esquerda, -90 = à direita, 180 = atrás
    zoom: bool = True        # fecha a imagem durante o clipe
    speed: float = 1.0       # 1 = fecha ao longo do clipe todo; 2 = na metade do tempo, a partir da morte


SPOTS = {45: "na frente, à esquerda", 0: "na frente", -45: "na frente, à direita", 90: "à esquerda", -90: "à direita",
         135: "atrás, à esquerda", 180: "atrás", -135: "atrás, à direita"}
BEHIND = (90, -90, 135, 180, -135)
# setas que valem em cada estilo; Inimigos começa em quem vai morrer, então não tem lado do jogador
PLACES = {TRACK: tuple(SPOTS), PULL: tuple(SPOTS), GROUP: tuple(SPOTS), BOOTS: tuple(SPOTS), CHASE: tuple(SPOTS),
          ORBIT: tuple(SPOTS), APPROACH: (45, 0, -45, 90, -90), FACE: (45, 0, -45), SHOULDER: (135, -135),
          FLY: BEHIND, POV: BEHIND}
SWEEP = 120  # graus que a Órbita gira a partir da seta


@dataclass
class Campath:
    style: str
    role: str           # KILLER, VICTIMS ou o nome da ação
    player: str
    start_tick: int
    end_tick: int       # fim do clipe
    ticks: np.ndarray
    pos: np.ndarray
    angles: np.ndarray  # pitch, yaw
    fov: np.ndarray
    kills: list = field(default_factory=list)
    linear: bool = False         # pontos ligados por retas em vez de curva
    pov_tick: int | None = None  # tick em que a câmera chega aos olhos do jogador
    exit_tick: int | None = field(default=None, kw_only=True)  # antes dele o clipe é a visão do jogador
    slot: int = 0
    steamid: str = ""
    roll: np.ndarray | None = None  # inclinação do horizonte

    subject: object = None  # função tick -> ponto que fica no centro com "centralizar"
    fov_min: np.ndarray | None = None  # o zoom não fecha mais que isso: o corpo caindo precisa caber
    swap: int | None = None  # tick em que o corpo do jogador vira a visão dele; ver swap_tick
    stops: bool = False  # a demo pausa assim que o clipe acaba, sem mostrar nada do que vem depois
    body: tuple | None = None  # (steamid, tick da morte): a câmera mira no corpo de verdade; ver Game._follow_body
    note: str = ""  # aviso para mostrar junto do clipe
    recipe: object = None  # refaz só este clipe, com os ajustes de `tweak`; ver remake
    eyes: object = None  # função tick -> (olhos, yaw, pitch) segundo a demo, nos clipes em que a câmera chega aos olhos
    parts: list = field(default_factory=list)  # POV das kills: trechos que viram um vídeo só
    # só nas transições:
    dense: bool = False  # um ponto por tick, com cortes no meio: giro e FOV também em retas, para nada balançar em volta deles
    killfeed: bool | None = None  # mostra as kills do jogador enquanto a imagem é a visão dele; None = como nos outros clipes
    rush: tuple = ()     # ticks dos saltos rápidos da câmera, que levam borrão
    no_flash: bool = False  # sai da visão do jogador enquanto ele está cego: o clipe inteiro fica sem o clarão
    body_free: tuple | None = None  # (tick, ticks): quando a mira no corpo acaba e quanto leva para soltar
    # só na Sequência, que tem `pov_tick` e depois `exit_tick`: entra na visão do jogador e sai dela
    cuts: tuple = ()     # ticks em que a câmera corta de um lugar para outro

    @property
    def seconds(self):
        return sum((c.end_tick - c.start_tick) / TICKRATE for c in self.parts or [self])

    @property
    def pov_only(self):
        return self.style in POVS

    def path(self, ticks):
        """Posição da câmera nesses ticks, como o HLAE a calcula."""
        if self.linear:
            return np.stack([np.interp(ticks, self.ticks, c) for c in self.pos.T], 1)
        return spline(self.ticks, self.pos, ticks)

    def to_xml(self, time_offset):
        rows = []
        roll = np.zeros(len(self.ticks)) if self.roll is None else self.roll
        for t, p, a, f, lean in zip(self.ticks, self.pos, self.angles, self.fov, roll):
            v = dict(t=t / TICKRATE + time_offset, x=p[0], y=p[1], z=p[2], fov=f, rx=lean, ry=a[0], rz=a[1])
            rows.append("\t\t<p " + " ".join(f"{k}={quoteattr(f'{x:.6f}')}" for k, x in v.items()) + "/>")
        # hold: a câmera fica parada no primeiro/último ponto fora do trecho
        return ('<?xml version="1.0" encoding="utf-8"?>\n<campath hold=""' + (' positionInterp="linear"' if self.linear else "")
                + (' rotationInterp="sLinear" fovInterp="linear"' if self.dense else "") + '>\n\t<points>\n'
                + "\n".join(rows) + "\n\t</points>\n</campath>\n")


def smoke_cover(c, s, smokes):
    """Quanto da linha câmera-jogador passa por smoke, com peso extra se a câmera está dentro."""
    cost = np.zeros(len(c))
    line = c[:, None] + (s - c)[:, None] * np.linspace(0, 1, 9)[:, None]
    for center in smokes:
        cost += 8 * (np.linalg.norm(line - center, axis=-1) < SMOKE_RADIUS).mean(-1)
        cost += 8 * np.clip((SMOKE_RADIUS + 40 - np.linalg.norm(c - center, axis=-1)) / 40, 0, 1)
    return cost


def spline(t, y, q):
    """Spline cúbica natural, a mesma interpolação padrão do HLAE."""
    n, h = len(t), np.diff(t)
    a, r = np.eye(n), np.zeros_like(y)
    for i in range(1, n - 1):
        a[i, i - 1:i + 2] = h[i - 1], 2 * (h[i - 1] + h[i]), h[i]
        r[i] = 6 * ((y[i + 1] - y[i]) / h[i] - (y[i] - y[i - 1]) / h[i - 1])
    m = np.linalg.solve(a, r)
    i = np.clip(np.searchsorted(t, q, side="right") - 1, 0, n - 2)
    u, v, hi = (t[i + 1] - q)[:, None], (q - t[i])[:, None], h[i][:, None]
    return ((m[i] * u**3 + m[i + 1] * v**3) / (6 * hi)
            + (y[i] / hi - m[i] * hi / 6) * u + (y[i + 1] / hi - m[i + 1] * hi / 6) * v)


def split_clips(kills):
    groups = [[kills[0]]]
    for k in kills[1:]:
        if (k.tick - groups[-1][-1].tick) / TICKRATE > MAX_GAP:
            groups.append([])
        groups[-1].append(k)
    return groups


def _smooth(x, sigma):
    r = int(sigma * 3) + 1
    w = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    pad = np.pad(x, [(r, r)] + [(0, 0)] * (x.ndim - 1), mode="edge")
    return np.apply_along_axis(lambda c: np.convolve(c, w / w.sum(), "valid"), 0, pad)


def _wrap(deg):
    return (deg + 180) % 360 - 180


def build(demo, geo, highlight, who, style, fov=90.0, zoom=False, with_pov=False, kill_options=None, used=(),
          track=Track(), spots=None, with_fake=False, with_enemies=False):
    """Clipes do round: campaths de quem fez as kills, depois os de cada vítima e, no fim, o POV das kills num clipe só.

    `with_pov` e `with_fake` incluem todas as kills da jogada no POV normal e no fake POV; `with_enemies`, o fake POV de cada
    inimigo que ele matou, um clipe por morte.

    `used`: estilos que o Automático deixa para depois, por já estarem em outros clipes.
    `kill_options` troca as opções de kills específicas: {tick da kill: {"style", "who", "fov", "center",
    "zoom_in", "zoom_out", "track"}}, só com o que muda.
    `track` são as opções do Corpo caindo; `spots` ({estilo: graus}), de onde a câmera filma nos outros. Em
    `kill_options`, "track" serve para todos: fora do Corpo caindo, só o lugar da câmera conta.
    Kills próximas só ficam no mesmo clipe se tiverem as mesmas opções.
    """
    def option(name, default):
        return lambda k: (kill_options or {}).get(k.tick, {}).get(name, default)
    asked, who_of, fov_of = option("style", style), option("who", who), option("fov", fov)
    style_of = lambda k: style_for(asked(k), who_of(k))

    def track_of(k, st):
        """O lugar da câmera (e, no Corpo caindo, o zoom) para uma kill num estilo; None se ele não tem setas."""
        if st not in PLACES:
            return None
        own = option("track", None)(k)
        if st == TRACK:
            return own or track
        spot = own.spot if own else (spots or {}).get(st)
        return Track(spot if spot in PLACES[st] else None)
    extras = lambda k: (*(option(name, False)(k) for name in ("center", "zoom_in", "zoom_out")),
                        track_of(k, style_of(k)))

    def finish(clip, extra):
        role, sid, player, ks, st = clip.role, clip.steamid, clip.player, clip.kills, clip.style
        f = fov_of(ks[-1])

        def again():
            style = tweak.style or st
            if role == VICTIMS and style in NOT_VICTIMS and style != st:
                raise ValueError(f"{style.split(' (')[0]} não vale para quem morreu.")
            victim = style == TRACK and role == KILLER
            who = (VICTIMS, ks[-1].victim_id, ks[-1].victim, ks[-1:]) if victim else (role, sid, player, ks)
            return dress(_make(demo, geo, *who, style, f, zoom and not any(extra[1:3]), track_of(ks[-1], style)))

        def dress(clip):
            center, closes, opens = (old if new is None else new for old, new in
                                     zip(extra, (tweak.center, tweak.zoom_in, tweak.zoom_out)))
            if clip.style == TRACK:  # já olha para o corpo e tem o próprio zoom in
                center, closes, opens = False, False, bool(tweak.zoom_out)
            if clip.style == SEQUENCE:  # cada plano já tem o seu enquadramento
                return clip
            clip = _centered(demo, geo, clip) if center else clip
            return _zoomed(demo, clip, closes, opens) if closes or opens else clip
        clip = dress(clip)
        clip.recipe = again
        return clip
    shown = [k for k in highlight.kills if who_of(k) != NOBODY]
    if not highlight.kills or not (shown or with_pov or with_fake or with_enemies):
        return []
    pov = []
    for view, whole in ((POV_ONLY, with_pov), (FAKE_POV, with_fake)):
        if whole or (style == view and who not in (NOBODY, VICTIMS)):
            pov += _pov_clip(demo, highlight, highlight.kills, _play_spans(demo, highlight), view)
        else:  # só as kills marcadas uma a uma
            kills = [k for k in shown if style_of(k) == view]
            pov += _pov_clip(demo, highlight, kills, _kill_spans(demo, highlight, kills), view)
    if with_enemies:
        pov += _enemy_clips(demo, highlight)
    clips, used = [], list(used)
    for near in split_clips(highlight.kills):
        for (killer, st, f, extra), ks in groupby(near, lambda k: (who_of(k) in (KILLER, BOTH), style_of(k), fov_of(k),
                                                                   extras(k))):
            if killer and st not in POVS:
                made = _killer_clips(demo, geo, highlight, list(ks), st, f, zoom and not any(extra[1:3]), used, extra[3])
                clips += [finish(c, extra) for c in made]
    last = highlight.kills[-1]
    # o round termina com a queda do último, a não ser que a pessoa tenha pedido só quem matou nessa kill
    if style_of(last) == AUTO and who_of(last) == KILLER and option("who", None)(last) != KILLER:
        made = _optional(demo, geo, VICTIMS, last.victim_id, last.victim, [last], TRACK, fov_of(last), zoom, track_of(last, TRACK))
        clips += [finish(c, extras(last)) for c in made]
    for k in shown:
        st = style_of(k)
        # no "Ambos", a queda já entrou nos clipes de quem matou
        if who_of(k) == KILLER or st in POVS or (st == TRACK and who_of(k) == BOTH):
            continue
        st = TRACK if st in (AUTO, ENEMIES, FLY, GROUP) else st
        clip = _first_fit(demo, geo, VICTIMS, k.victim_id, k.victim, [k], [st], fov_of(k),
                          zoom and not any(extras(k)[1:3]), track_of(k, st))
        clips.append(finish(clip, extras(k)))
    for c in clips:
        _handoff(demo, c)
    return clips + pov


def _handoff(demo, clip):
    if clip.style == TRACK and clip.kills:
        clip.body = clip.steamid, clip.kills[-1].tick
    if clip.style == SEQUENCE and clip.exit_tick:
        clip.body = clip.kills[-1].victim_id, clip.kills[-1].tick
    clip.swap = swap_tick(demo, clip)
    if clip.style in (POV, ENEMIES, FLY, SEQUENCE):
        clip.eyes = eyes_of(demo, clip)


def remake(demo, geo, clip, wanted):
    """O mesmo clipe com os ajustes de `wanted` (ajustes.Tweak). ValueError se não couber no lugar."""
    global tweak
    if clip.recipe is None:
        raise ValueError("Esse clipe é a visão do jogador: não há câmera para ajustar.")
    before, tweak = tweak, wanted
    try:
        new = clip.recipe()
        if new is None:
            raise ValueError("Não há caminho livre de paredes com esses ajustes.")
        new.recipe = clip.recipe
        _refine(new)
        if verify(geo, new):
            raise ValueError("Com esses ajustes a câmera atravessaria uma parede.")
    finally:
        tweak = before
    _handoff(demo, new)
    return new


def _refine(clip):
    """Ajustes que não mudam o trajeto: FOV, inclinação e onde o clipe acaba."""
    if clip.style == SEQUENCE:
        return
    last = clip.pov_tick or clip.end_tick
    u = (clip.ticks - clip.start_tick) / (last - clip.start_tick)
    # quem voa até os olhos chega com o FOV do jogo e sem inclinação
    keep = 1 - _ease((u - 0.55) / 0.35) if clip.style in (POV, ENEMIES, FLY) else np.ones(len(u))
    scale = tweak.fov[0] * _zones(tweak.fov, u) * (tweak.fov_exact / clip.fov[0] if tweak.fov_exact else 1)
    clip.fov = np.clip(clip.fov * (1 + keep * (scale - 1)), 15, 130)
    if tweak.tilt:
        clip.roll = (0 if clip.roll is None else clip.roll) + keep * tweak.tilt
    if clip.pov_tick:
        kills = clip.kills or []
        if tweak.finish == "arrive":
            clip.end_tick, clip.stops = clip.pov_tick + ARRIVED, True
        elif tweak.finish == "kill" and kills:
            clip.end_tick, clip.stops = max(clip.end_tick, int(kills[-1].tick + POST * TICKRATE)), False
        if tweak.after:
            clip.end_tick = max(clip.pov_tick + ARRIVED, int(clip.end_tick + tweak.after * TICKRATE))


def _centered(demo, geo, clip):
    """O mesmo trajeto, com a câmera virada para o jogador o tempo todo.

    A mira do estilo, mais suave, volta a valer quando ele passa colado na câmera, para ela não rodopiar, e na
    chegada aos olhos dele nos estilos que entram no POV.
    """
    if clip.subject is None:
        return clip
    old, last = clip.ticks, clip.pov_tick or clip.end_tick
    keys = np.linspace(clip.start_tick, last, max(len(old), round((last - clip.start_tick) / 4) + 1))
    if clip.linear:  # os cantos do trajeto não podem sumir
        keys = np.union1d(keys, old)
    at = lambda v: np.interp(keys, old, v)
    pos = clip.path(keys)
    d = clip.subject(keys) - pos
    pitch, turn = _aim(d)
    near, far = (60, 200) if clip.style == ENEMIES else (10, 60)  # em Inimigos ela passa voando pela vítima
    free = _ease((np.hypot(d[:, 0], d[:, 1]) - near) / (far - near))
    if clip.style in (POV, ENEMIES, FLY):
        eye = _body(demo, clip.steamid, clip.start_tick, last)[0]
        free = free * _ease((np.linalg.norm(eye(keys) - pos, axis=1) - 70) / 110)
    free[free < 0.01] = 0
    old_pitch, old_turn = at(clip.angles[:, 0]), at(clip.angles[:, 1])
    gap = np.zeros(len(keys))
    for run in np.split(np.arange(len(keys)), np.nonzero(np.diff(free > 0))[0] + 1):
        g = np.unwrap(turn[run] - old_turn[run], period=360)  # sem trocar de lado no meio do giro
        gap[run] = g - 360 * np.round(g[free[run].argmin()] / 360)
    turn, pitch = old_turn + free * gap, old_pitch + free * (pitch - old_pitch)
    new = replace(clip, ticks=keys, pos=pos, angles=np.stack([pitch, turn], 1), fov=at(clip.fov),
                  roll=None if clip.roll is None else at(clip.roll),
                  fov_min=None if clip.fov_min is None else at(clip.fov_min))
    return clip if verify(geo, new) else new


def _zoomed(demo, clip, closes, opens):
    """Zoom lento: `closes` fecha até a última kill, `opens` abre até o fim; os dois juntos fecham e depois abrem."""
    if clip.pov_only:
        return clip
    keys, start, end = clip.ticks, clip.start_tick, clip.pov_tick or clip.end_tick
    peak = clip.kills[-1].tick if clip.kills else end
    if not start + 0.2 * (end - start) < peak <= end:  # a kill vem depois do trajeto, já no POV
        peak = end
    if closes and opens and peak > start + 0.8 * (end - start):
        peak = (start + end) / 2
    tight = np.ones(len(keys))  # 1 = todo fechado
    if closes:
        tight = _ease((keys - start) / (peak - start))
    if opens:
        since = peak if closes else start
        tight = tight * (1 - _ease((keys - since) / (end - since)))
    if clip.style in (POV, ENEMIES, FLY):  # chega aos olhos com o FOV do jogo
        eye = _body(demo, clip.steamid, start, end)[0]
        tight = tight * _ease((np.linalg.norm(eye(keys) - clip.pos, axis=1) - 70) / 110)
    scale = 1 - (1 - SLOW_ZOOM) * tight
    angles = clip.angles
    if clip.style in (SHOULDER, GROUP):  # quem está fora do centro fica no mesmo ponto da imagem, sem sair dela
        there = np.stack(_aim(clip.subject(keys) - clip.pos), 1)
        angles = angles + (1 - scale)[:, None] * _wrap(there - angles)
    fov = clip.fov * scale
    return replace(clip, fov=fov if clip.fov_min is None else np.maximum(fov, clip.fov_min), angles=angles)


def _killer_clips(demo, geo, hl, kills, style, fov, zoom, used, track=None):
    if style == TRACK:
        return [_first_fit(demo, geo, VICTIMS, k.victim_id, k.victim, [k], [style], fov, zoom, track) for k in kills]
    wanted = [style] if style != AUTO else choose(demo, hl, kills, used)
    clip = _first_fit(demo, geo, KILLER, hl.steamid, hl.player, kills, wanted, fov, zoom, track)
    used.append(clip.style)
    return [clip]


def choose(demo, hl, kills, used=()):
    """Estilos que combinam com a jogada, do melhor para o pior; os já usados no round ficam para depois."""
    tr, shot = demo.tracks[hl.steamid], _first_shot(demo, hl.steamid, kills[0].tick)
    ok = tr.alive & (tr.tick >= shot - 2 * TICKRATE) & (tr.tick <= shot)
    moved = float(np.linalg.norm(np.diff(tr.pos[ok], axis=0), axis=1).sum()) if ok.sum() > 1 else 0.0
    scoped = any(a.kills[0].tick == kills[0].tick for a in demo.actions_of(hl, (SCOPE,)))
    if scoped or moved < 80:
        order = [APPROACH, PULL, ENEMIES]
    elif len(kills) > 1:
        order = [ENEMIES, FLY, PULL]
    elif len(_mates(demo, hl.steamid, shot - TICKRATE)):
        order = [GROUP, PULL, SHOULDER]
    elif moved > 300:
        order = [FLY, SHOULDER, BOOTS]
    else:
        order = [PULL, APPROACH, SHOULDER]
    order += [st for st in (PULL, APPROACH, ENEMIES, FLY, SHOULDER) if st not in order]
    return sorted(order, key=list(used).count)


def _mates(demo, steamid, tick, reach=380):
    """Colegas vivos perto do jogador nesse momento, do mais próximo ao mais distante."""
    def state(t):
        j = min(np.searchsorted(t.tick, tick), len(t.tick) - 1)
        return t.alive[j] and abs(t.tick[j] - tick) < 32, t.team[j], t.pos[j]
    _, team, here = state(demo.tracks[steamid])
    found = []
    for sid, t in demo.tracks.items():
        alive, side, pos = state(t)
        if sid != steamid and alive and side == team and np.linalg.norm(pos - here) < reach:
            found.append((float(np.linalg.norm(pos - here)), sid))
    return [sid for _, sid in sorted(found)[:2]]


def _make(demo, geo, role, steamid, player, kills, style, fov, zoom, track=None):
    global tweak
    who = demo, geo, role, steamid, player, kills, style, fov, zoom
    if style == TRACK:
        return _track_clip(*who, track or Track())
    make, spot = SPECIAL.get(style, _build_clip), track.spot if track else None
    if spot not in PLACES.get(style, ()) or tweak.side or tweak.angle is not None:  # o pedido por escrito vale mais
        return make(*who)
    before = tweak
    tweak = replace(tweak, side=int(np.sign(spot)) if spot != 180 else 0, exact=True,
                    angle=158 if style == SHOULDER else abs(spot))  # no ombro a seta só escolhe o lado
    try:
        clip = make(*who)
        if verify(geo, clip):
            raise ValueError("Não há espaço para a câmera nessa direção.")
    except ValueError:
        clip = None
    finally:
        tweak = before
    if clip is None:  # melhor de outro lado do que trocar de estilo
        clip = make(*who)
        clip.note = "Sem espaço na direção pedida: o programa escolheu outro lado."
        return clip
    gone = _seen_from(demo, clip)
    if abs(_wrap(gone - spot)) > 35:
        clip.note = f"Sem espaço na direção pedida: a câmera ficou {SPOTS[min(SPOTS, key=lambda x: abs(_wrap(x - gone)))]}."
    return clip


def _seen_from(demo, clip):
    """De onde a câmera filma, em graus como em SPOTS. Nos estilos que se movem em volta dele, vale o começo."""
    last = clip.pov_tick or clip.end_tick
    part = {ORBIT: 0.12, FLY: 0.12, POV: 0.35}.get(clip.style, 1)
    ticks = np.linspace(clip.start_tick, clip.start_tick + part * (last - clip.start_tick), 24)
    if clip.kills and clip.role == VICTIMS:  # depois da morte ele não olha mais para lugar nenhum
        ticks = ticks[ticks <= clip.kills[-1].tick] if (ticks <= clip.kills[-1].tick).any() else ticks[:1]
    # o Voo mira no jogador como ele estará na chegada, e o Grupo, como ele está no meio do clipe
    at = {FLY: 0 * ticks + last, GROUP: 0 * ticks + (clip.start_tick + last) / 2}.get(clip.style, ticks)
    d = clip.path(ticks) - clip.subject(at if clip.style == FLY else ticks)
    yaw = _body(demo, clip.steamid, clip.start_tick, last)[2](at)
    turn = np.radians(np.degrees(np.arctan2(d[:, 1], d[:, 0])) - yaw)
    return float(np.degrees(np.arctan2(np.median(np.sin(turn)), np.median(np.cos(turn)))))


def _first_fit(demo, geo, role, steamid, player, kills, styles, fov, zoom, track=None):
    """O primeiro estilo que cabe no lugar sem atravessar paredes."""
    error = None
    for st in dict.fromkeys([*styles, *(s for s in SPARE if role != VICTIMS or s not in NOT_VICTIMS)]):
        try:
            clip = _make(demo, geo, role, steamid, player, kills, st, fov, zoom, track)
        except ValueError as e:
            error = error or e
            continue
        if not verify(geo, clip):
            return clip
    raise ValueError(str(error or f"Não há caminho livre de paredes para {player} nesse round."))


def _optional(demo, geo, role, steamid, player, kills, style, fov, zoom, track=None):
    try:
        clip = _make(demo, geo, role, steamid, player, kills, style, fov, zoom, track)
    except ValueError:
        return []
    return [] if verify(geo, clip) else [clip]


def build_action(demo, geo, action, fov=90.0, spray_side=FRONT):
    """Campath de uma ação do round; None se não houver caminho livre de paredes."""
    clip = _action_clip(demo, geo, action, fov, spray_side)
    if clip:
        clip.recipe = lambda: _action_clip(demo, geo, action, fov, spray_side)
    return clip


def _action_clip(demo, geo, action, fov, spray_side):
    try:
        if action.kind == GRENADE:
            clip = _grenade_clip(demo, geo, action, fov)
        else:
            shot = SHOTS[action.kind]
            look, pre, post = shot[spray_side] if action.kind == SPRAY else shot
            first = max(action.start, action.end - int(SCOPE_MAX * TICKRATE)) if action.kind == SCOPE else action.start
            span = first - pre * TICKRATE, action.end + post * TICKRATE
            clip = _build_clip(demo, geo, action.kind, action.steamid, action.player, action.kills, "", fov, False,
                               (look, *span))
            clip.style = spray_side if action.kind == SPRAY else "De frente, zoom lento" if action.kind == SCOPE else "Detalhe na C4"
            if action.kind == PICKUP:
                clip.style = FRONT
            if action.kind == SCOPE:  # aproxima devagar até o tiro
                s = np.clip((clip.ticks - clip.ticks[0]) / (action.end - clip.ticks[0]), 0, 1)
                clip.fov = fov * (1 - (1 - SCOPE_ZOOM) * s)
    except ValueError:
        return None
    return None if verify(geo, clip) else clip


def _grenade_clip(demo, geo, action, fov):
    """Mostra o arremesso, voa atrás da granada e termina em quem morreu, caindo no chão."""
    thrower, (gt, gp) = demo.tracks[action.steamid], action.flight
    t0, t1, death = int(gt[0]), int(gt[-1]), action.kills[-1].tick
    # se matou mais de um, mostra quem estava mais perto da explosão
    kill = min(action.kills, key=lambda k: np.linalg.norm(gp[-1] - k.victim_pos))
    victim = demo.tracks[kill.victim_id]
    start, end = max(0, t0 - int(2.0 * TICKRATE)), int(death + 2.0 * TICKRATE)
    dense = np.arange(start - 2 * TICKRATE, end + TICKRATE + 1, 2.0)

    def body(tr, until):
        ok = tr.alive & (tr.tick >= start - 640) & (tr.tick <= until)
        if ok.sum() < 2:
            raise ValueError("Sem posições do jogador.")
        feet = np.stack([np.interp(dense, tr.tick[ok], c) for c in tr.pos[ok].T], 1)
        duck = np.interp(dense, tr.tick[ok], tr.duck[ok])
        eye = feet + np.stack([0 * duck, 0 * duck, EYE - DUCK * duck], 1)
        return eye, _smooth(feet, 4) + (0, 0, CENTER), ok
    eye_a, center_a, ok = body(thrower, end)
    eye_v, center_v, _ = body(victim, kill.tick)
    fall = np.clip((dense - kill.tick) / (0.6 * TICKRATE), 0, 1)
    center_v[:, 2] -= 30 * fall
    blast = kill.weapon == "hegrenade"
    push = np.append((center_v[-1] - gp[-1])[:2], 0.0)
    push /= max(np.linalg.norm(push), 1e-6)
    if blast:  # a explosão arremessa o corpo para longe dela, até onde houver espaço
        body_at = np.array([np.interp(kill.tick, dense, c) for c in center_v.T])
        reach = body_at + push * np.arange(10, 101, 10)[:, None]
        free = int(np.argmax(np.append(geo.crosses(body_at, reach), True)))
        center_v += _ease(fall)[:, None] * push * max(0, 10 * free - 15)
    ball = np.stack([np.interp(dense, gt, c) for c in gp.T], 1)
    soft = _smooth(ball, 3)

    # para onde a câmera olha: jogador -> granada -> vítima
    leave = _ease((dense - t0) / (0.35 * TICKRATE))[:, None]
    lead = min(0.6 * TICKRATE, 0.4 * (t1 - t0))
    arrive = _ease((dense - (t1 - lead)) / lead)[:, None]
    center = center_a + leave * (soft - center_a)
    center = center + arrive * (center_v - center)
    # ponto que a câmera acompanha
    near = t1 - 0.25 * TICKRATE
    focus = np.where((dense < t0)[:, None], eye_a, np.where((dense < near)[:, None], ball, eye_v))
    at = lambda v, t: np.stack([np.interp(t, dense, c) for c in v.T], -1)

    keys0 = np.linspace(start, end, max(4, round((end - start) / TICKRATE / 0.15) + 1))
    yaw = np.interp(keys0, dense, _smooth(np.interp(dense, thrower.tick[ok], np.unwrap(thrower.yaw[ok], period=360)), 10))
    v = at(ball, np.clip(keys0 + 8, t0, t1)) - at(ball, np.clip(keys0 - 8, t0, t1))
    flying = (keys0 >= t0) & (keys0 < near)
    heading = np.where(flying & (np.hypot(v[:, 0], v[:, 1]) > 5), np.degrees(np.arctan2(v[:, 1], v[:, 0])), yaw)
    body_distance = float(np.clip(165 / np.tan(np.radians(fov / 2)), 115, 300)) * tweak.distance[0]
    distance = np.where(flying, 130.0 * tweak.distance[0], np.where((keys0 >= near) & blast, 1.4 * body_distance, body_distance))
    wanted = np.where(flying, 175.0, 150.0)
    if blast:  # de lado para a explosão: as chamas não tapam a queda
        heading = np.where(keys0 >= near, np.degrees(np.arctan2(push[1], push[0])), heading)
        wanted = np.where(keys0 >= near, 80.0, wanted)
    raw = _solve(demo, geo, action.steamid if t0 > start else "", keys0, lambda t: at(focus, t), lambda t: at(center, t),
                 heading, wanted, distance, None, side_weight=np.where(keys0 >= near, 2.0 * blast, 1.0),
                 ignore=(kill.victim_id,))
    keys = np.linspace(start, end, (len(keys0) - 1) * KEYS_PER_STEP + 1)
    guide = np.stack([np.interp(keys, keys0, c) for c in raw.T], 1)
    pos, keys, linear = _smooth_path(geo, keys, guide, lambda t: at(center, t), pinned=False)
    pitch, look = _aim(at(center, keys) - pos)
    return Campath(GRENADE_NAME, GRENADE, action.player, start, end, keys, pos, np.stack([pitch, look], 1),
                   np.full(len(keys), float(fov)), action.kills, linear, None, thrower.slot, action.steamid)


def _aim(d):
    pitch = -np.degrees(np.arctan2(d[:, 2], np.hypot(d[:, 0], d[:, 1])))
    return pitch, np.unwrap(np.degrees(np.arctan2(d[:, 1], d[:, 0])), period=360)


def _pov_clip(demo, hl, kills, spans, style=POV_ONLY):
    """Lista com um único clipe em primeira pessoa, feito dos trechos (início, fim) de `spans`."""
    if not spans:
        return []
    def clip(start, end, ks, parts=()):
        return Campath(style, KILLER, hl.player, start, end, *[np.zeros(0)] * 4, ks,
                       slot=demo.tracks[hl.steamid].slot, steamid=hl.steamid, parts=list(parts))
    parts = [clip(a, b, [k for k in kills if a <= k.tick <= b]) for a, b in spans]
    return parts if len(parts) == 1 else [clip(spans[0][0], spans[-1][1], kills, parts)]


def _enemy_clips(demo, hl):
    """O fake POV de cada inimigo morto na jogada: os últimos segundos dele, até `POV_POST` depois da morte."""
    out = []
    for k in hl.kills:
        track = demo.tracks.get(k.victim_id)
        if track is None or k.victim_id == "0":  # bot: não tem steamid para o mirv_pov
            continue
        start = max(demo.round_start[hl.round], int(k.tick - PRE * TICKRATE))
        out.append(Campath(FAKE_POV, VICTIMS, k.victim, start, int(k.tick + POV_POST * TICKRATE), *[np.zeros(0)] * 4, [k],
                           slot=track.slot, steamid=k.victim_id))
    return out


def all_moments(demo, player, steamid, joined):
    """O fake POV de todas as kills e mortes do jogador na demo: um clipe por round ou, com `joined`, um só com tudo.

    Devolve [(round, clipe)]; no clipe único, o round é None. As mortes contam mesmo sem alguém para levar a kill (queda, bomba);
    quem sai do servidor depois do fim da partida também "morre", e isso fica de fora.
    """
    track, rounds = demo.tracks[steamid], {}
    known = [k for ks in demo.kills_by_round.values() for k in ks if steamid in (k.attacker_id, k.victim_id)]
    for tick in {k.tick for k in known} | {t for t, weapon, _ in demo.deaths.get(steamid, ())
                                         if weapon != "world" or t <= demo.match_end}:
        number = demo.round_at(tick)
        if number is not None:
            rounds.setdefault(number, []).append(tick)

    def clip(start, end, kills, parts=()):
        return Campath(FAKE_POV, KILLER, player, start, end, *[np.zeros(0)] * 4, kills, slot=track.slot, steamid=steamid,
                       parts=list(parts))

    def join(parts):
        return parts[0] if len(parts) == 1 else clip(parts[0].start_tick, parts[-1].end_tick, [k for p in parts for k in p.kills], parts)
    out = []
    for number, ticks in sorted(rounds.items()):
        groups = []
        for t in sorted(ticks):
            if groups and t - groups[-1][-1] <= MAX_GAP * TICKRATE:
                groups[-1].append(t)
            else:
                groups.append([t])
        out.append((number, [clip(max(demo.round_start[number], int(g[0] - PRE * TICKRATE)), int(g[-1] + POV_POST * TICKRATE),
                                  [k for k in known if g[0] <= k.tick <= g[-1]]) for g in groups]))
    if joined:
        return [(None, join([p for _, parts in out for p in parts]))] if out else []
    return [(number, join(parts)) for number, parts in out]


def whole_demo(demo, player, steamid):
    """A demo inteira no fake POV desse jogador, só para assistir. Começa no fim do primeiro freeze time (tocar um clipe
    vai para 1 s antes do começo dele) e o fim fica além do último tick: nada a pausa no meio."""
    start = min(demo.round_start.values()) + TICKRATE - 8
    return Campath(FAKE_POV, KILLER, player, start, 1 << 30, *[np.zeros(0)] * 4, slot=demo.tracks[steamid].slot, steamid=steamid)


def _kill_spans(demo, hl, kills, post=POV_POST):
    if not kills:
        return []
    return [(max(0, int(ks[0].tick - PRE * TICKRATE)),
             _before_death(demo.tracks[hl.steamid], ks[-1].tick, int(ks[-1].tick + post * TICKRATE)))
            for ks in split_clips(kills)]


def _play_spans(demo, hl):
    """De pouco antes da primeira kill até logo depois da última (ou até a morte dele), sem o tempo parado."""
    first, last = hl.kills[0].tick, hl.kills[-1].tick
    return _active_spans(demo, hl, max(demo.round_start[hl.round], int(first - PRE * TICKRATE)), int(last + POV_POST * TICKRATE))


def _round_spans(demo, hl):
    """O round inteiro, do fim do freeze time ao fim dele: como os POVs eram gravados antes; ver povs.kills_from."""
    last = hl.kills[-1].tick
    return _active_spans(demo, hl, demo.round_start[hl.round],
                         int(max(demo.round_end.get(hl.round, last), last) + POST * TICKRATE))


def _active_spans(demo, hl, start, end):
    """Os trechos entre `start` e `end` em que o jogador faz alguma coisa."""
    tr = demo.tracks[hl.steamid]
    end = _before_death(tr, hl.kills[-1].tick, end)
    m = (tr.tick >= start) & (tr.tick <= end)
    ticks, pos = tr.tick[m], tr.pos[m]
    # o que ele faz sem sair do lugar também conta como ação
    busy = [(k.tick - PRE * TICKRATE, k.tick + POST * TICKRATE) for k in hl.kills]
    for when in (demo.shots, demo.throws):
        busy += [(t - 2 * TICKRATE, t + 1.5 * TICKRATE) for t in when.get(hl.steamid, []) if start <= t <= end]
    busy += [(a.start - TICKRATE, a.end + TICKRATE) for a in demo.actions_of(hl, (PLANT, DEFUSE))]
    active = np.zeros(len(ticks), bool)
    for a, b in busy:
        active |= (ticks >= a) & (ticks <= b)
    spans, begin, i = [], start, 0
    while i < len(ticks):
        far = np.nonzero(active[i:] | (np.linalg.norm(pos[i:] - pos[i], axis=1) > IDLE_RADIUS))[0]
        j = i + int(far[0]) if len(far) else len(ticks) - 1
        if ticks[j] - ticks[i] >= IDLE * TICKRATE:
            cut, back = int(ticks[i] + IDLE_MARGIN * TICKRATE), int(ticks[j] - IDLE_MARGIN * TICKRATE)
            if cut - begin >= TICKRATE:
                spans.append((begin, cut))
            begin, i = back, j
        i += 1
    return spans + [(begin, end)]


def _before_death(track, tick, end):
    """Se o jogador morre logo depois da última kill, acaba ali, antes de o jogo mudar para outra visão."""
    dead = track.tick[(track.tick > tick) & (track.tick <= end) & ~track.alive]
    return max(int(dead[0]), tick + TICKRATE // 4) if len(dead) else end


def _first_shot(demo, steamid, kill_tick):
    """Começo dos disparos que levaram à kill (ou, para a vítima, que ela fez antes de morrer)."""
    shots = demo.shots.get(steamid, np.array([]))
    near = shots[(shots >= kill_tick - 1.5 * TICKRATE) & (shots <= kill_tick)]
    return near[0] if len(near) else kill_tick - 0.5 * TICKRATE


def _quiet_shot(demo, steamid, kill_tick, seconds):
    """Como _first_shot, mas recua até um tiro sem nenhum outro nos `seconds` antes dele."""
    first = _first_shot(demo, steamid, kill_tick)
    for shot in demo.shots.get(steamid, np.array([]))[::-1]:
        if first - seconds * TICKRATE <= shot < first:
            first = shot
    return first


def _body_fall(demo, geo, steamid, dense):
    """(tick da morte, deslocamento do corpo em `dense`) se o jogador morre nesse trecho; senão None.

    É uma estimativa: o corpo segue no embalo do jogador, freando no chão, e é empurrado na direção do impacto.
    """
    tr = demo.tracks[steamid]
    death = next((d for d in demo.deaths.get(steamid, ()) if dense[0] < d[0] < dense[-1]), None)
    if death is None:
        return None
    tick, weapon, force = death
    before = tr.alive & (tr.tick <= tick) & (tr.tick >= tick - 16)
    dead = ~tr.alive & (tr.tick >= tick) & (tr.tick <= tick + 1.5 * TICKRATE)
    if before.sum() < 2:
        return None
    t, p = tr.tick[before], tr.pos[before]
    run = (p[-1] - p[0]) / (t[-1] - t[0]) * TICKRATE * (1, 1, 0)
    speed = float(np.linalg.norm(run))
    run, speed = run * min(1, 260 / max(speed, 1e-6)), min(speed, 260)
    power = float(np.linalg.norm(force))
    push = force * (1, 1, 0) / max(np.linalg.norm(force[:2]), 1e-6)
    push = push * (75 if weapon == "hegrenade" and power else 40 * min(1.4, power / 26000))
    after = np.clip((dense - tick) / TICKRATE, 0, None)
    slide = np.minimum(after, speed / 520)  # atrito: para sozinho em até meio segundo
    move = run * (slide - (slide * slide * 260 / max(speed, 1e-6)))[:, None]
    move = move + push * (1 - (1 - np.clip(after / 0.6, 0, 1)) ** 2)[:, None]
    # não atravessa paredes: para no último ponto livre
    waist = p[-1] + (0, 0, CENTER)
    blocked = np.nonzero(geo.crosses(waist, waist + move + 12 * move / np.maximum(np.linalg.norm(move, axis=1), 1e-6)[:, None]))[0]
    if len(blocked):
        move[blocked[0]:] = move[max(0, blocked[0] - 1)]
    drop = 32 * np.clip(after / 0.6, 0, 1) ** 2
    if dead.any():  # morto no ar: a demo mostra até onde ele desce
        drop = drop + np.interp(dense, np.append(t[-1], tr.tick[dead]), np.append(0, np.maximum(0, p[-1, 2] - tr.pos[dead][:, 2])))
    move[:, 2] = -drop
    return tick, _smooth(move, 1)


def _build_clip(demo, geo, role, steamid, player, kills, style, fov, zoom, shot=None):
    """`shot` = (movimento, início, fim) das ações; sem ele, o clipe vai da primeira à última kill."""
    first, last = (kills[0].tick, kills[-1].tick) if not shot else shot[1:]
    pov_tick, look = None, shot[0] if shot else STYLES[style]
    if tweak.angle is not None:
        # a Órbita sai do ângulo pedido e continua girando; os outros ficam nele
        turn = 0 if style != ORBIT or not tweak.exact else -SWEEP if tweak.angle >= 90 else SWEEP
        look = replace(look, angles=(tweak.angle, tweak.angle + turn))
    if tweak.height:
        look = replace(look, lift=look.lift + tweak.height, heights=tuple(h + tweak.height for h in look.heights))
    if look.length:
        look = replace(look, length=look.length / tweak.speed[0])
    diving = style == POV
    # a Aproximação acaba no rosto, sem mostrar nenhum tiro, a não ser que a pessoa peça para ver a kill
    stops = not shot and style == APPROACH and role == KILLER and tweak.finish != "kill"
    if shot:
        start, end = shot[1:]
    elif stops:
        fire = _quiet_shot(demo, steamid, first, look.length + tweak.before + CUT_LEAD)
        end = fire - CUT_LEAD * TICKRATE
        start, end = end - look.length * TICKRATE, min(end, fire - 2 - tweak.after * TICKRATE)
    elif look.length and role == KILLER:  # introdução curta e corte para o POV
        pov_tick = int(_first_shot(demo, steamid, first) - CUT_LEAD * TICKRATE)
        start, end = pov_tick - look.length * TICKRATE, last + POST * TICKRATE
    elif style == POV:
        pov_tick = int(_first_shot(demo, steamid, first) - POV_LEAD * TICKRATE)
        # em primeira pessoa o clipe da vítima acaba logo após a morte, antes de o jogo trocar de câmera
        start, end = pov_tick - PRE / tweak.speed[0] * TICKRATE, last + (0.5 if role == VICTIMS else POST) * TICKRATE
    else:
        start, end = first - PRE * TICKRATE, last + (POST_DEATH if role == VICTIMS else POST) * TICKRATE
    start, end = max(0, int(start - tweak.before * TICKRATE)), int(end + (0 if pov_tick else tweak.after * TICKRATE))
    if pov_tick and role == KILLER:
        end = _before_death(demo.tracks[steamid], last, end)
    path_end = pov_tick or end
    if path_end - start < (1 if shot or look.length else 2) * TICKRATE:
        raise ValueError("A kill está perto demais do começo da demo.")

    # trajetória do jogador, congelada no ponto da morte
    tr = demo.tracks[steamid]
    dense = np.arange(start - 2 * TICKRATE, path_end + TICKRATE + 1, 4.0)
    ok = tr.alive & (tr.tick >= start - 640) & (tr.tick <= path_end + TICKRATE)
    if ok.sum() < 2:
        raise ValueError(f"Não há posições de {player} nesse trecho da demo.")
    track = lambda v: np.interp(dense, tr.tick[ok], v[ok])
    at = lambda v, t: np.stack([np.interp(t, dense, c) for c in v.T], -1)
    feet = np.stack([track(tr.pos[:, i]) for i in range(3)], 1)
    yaw = np.interp(dense, tr.tick[ok], np.unwrap(tr.yaw[ok], period=360))
    eye = feet.copy()
    eye[:, 2] += EYE - DUCK * track(tr.duck)
    center = _smooth(feet, 2) + (0, 0, CENTER)
    exact = _smooth(feet, 1) + (0, 0, CENTER)  # mais fiel: é o alvo de quem pede o jogador no centro
    s = _ease(_warp(((dense - start) / (path_end - start) - look.change[0]) / (look.change[1] - look.change[0])))
    if shot:  # agachado para plantar ou defusar: mira mais baixo
        center[:, 2] -= 14 * _smooth(track(tr.duck), 3)
    if look.focus != ("body", "body"):
        ahead = np.stack([np.cos(np.radians(yaw)), np.sin(np.radians(yaw)), 0 * yaw], 1)
        spots = dict(body=center, face=_smooth(eye, 2) - (0, 0, 3), feet=_smooth(feet, 2) + (0, 0, 12),
                     hands=_smooth(feet + 20 * ahead, 3) + (0, 0, 20))
        center = spots[look.focus[0]] + s[:, None] * (spots[look.focus[1]] - spots[look.focus[0]])
        spots.update(body=exact, face=_smooth(eye, 1) - (0, 0, 3), feet=_smooth(feet, 1) + (0, 0, 12))
        exact = spots[look.focus[0]] + s[:, None] * (spots[look.focus[1]] - spots[look.focus[0]])
    # se o jogador morre no clipe, acompanha o corpo caindo
    fall = _body_fall(demo, geo, steamid, dense)
    if fall:  # a câmera anda junto com o corpo, sem baixar com ele
        center, exact, eye = center + fall[1], exact + fall[1], eye + fall[1] * (1, 1, 0)

    lean = s

    # caminho livre de colisão
    dive = pov_tick - DIVE * TICKRATE if diving else None
    solve_end = dive or path_end
    coarse = np.linspace(start, solve_end, max(4, round((solve_end - start) / TICKRATE / STEP) + 1))
    # com FOV menor (mais zoom) a câmera se afasta, para o jogador ocupar um tamanho parecido
    distance = float(np.clip(165 / np.tan(np.radians(fov / 2)), 115, 300)) * tweak.distance[0]
    heading = np.interp(coarse, dense, _smooth(yaw, 14))
    part = np.interp(coarse, dense, s)
    vary = lambda pair: pair[0] + part * (pair[1] - pair[0])
    if diving:  # termina atrás de onde ele vai mirar, mesmo que gire logo antes de atirar
        aim = np.interp(pov_tick, dense, yaw)
        near = _ease((coarse - dive) / TICKRATE / 1.5 + 1)
        heading = heading + near * _wrap(aim - heading)
    far = vary([_reach(fov, x) for x in look.frame]) if look.frame else np.full(len(coarse), distance)
    far = far * _zones(tweak.distance, (coarse - start) / (path_end - start))
    raw = _solve(demo, geo, steamid, coarse, lambda t: at(eye, t), lambda t: at(center, t),
                 heading, vary(look.angles), far, pov_tick if diving else None,
                 side_weight=np.full(len(coarse), 5.0 if role == SCOPE or tweak.exact else 2.0 if role == SPRAY else 1.0),
                 lift=look.lift, heights=look.heights, low=look.focus[0] == "feet")
    keys = np.linspace(start, solve_end, (len(coarse) - 1) * KEYS_PER_STEP + 1)
    guide = np.stack([np.interp(keys, coarse, c) for c in raw.T], 1)
    if diving:
        extra = np.linspace(dive, pov_tick, 25)[1:]
        guide = np.concatenate([guide, _dive(at(eye, extra), guide[-1] - at(eye, dive), extra, dive, pov_tick)])
        keys = np.concatenate([keys, extra])
    pos, keys, linear = _smooth_path(geo, keys, guide, lambda t: at(center, t), pinned=diving,
                                     soft=0.0005 if diving else 0.0012)

    # o jogador fica sempre no centro da imagem
    d = at(center, keys) - pos
    pitch, turn = _aim(d)
    if tweak.smooth > 1 and not diving:
        pitch, turn = _smooth(pitch, 1.5 * np.log(tweak.smooth)), _smooth(turn, 1.5 * np.log(tweak.smooth))
    if look.length:  # de perto qualquer passo vira um tranco
        pitch, turn = _smooth(pitch, 1), _smooth(turn, 1)
    if look.lead:  # olha para a frente dele, sem deixá-lo sair do quadro
        ahead = np.interp(keys, dense, _smooth(yaw, 6))
        far = at(eye, keys) + look.lead * np.stack([np.cos(np.radians(ahead)), np.sin(np.radians(ahead)), 0 * ahead], 1)
        _, there = _aim(far - pos)
        turn = turn + np.clip(_wrap(there - turn), -0.25 * fov, 0.25 * fov)
    fovs = np.full(len(keys), float(fov))
    if zoom:
        for k in kills:
            fovs = np.minimum(fovs, fov * (1 - (1 - ZOOM) * np.exp(-0.5 * ((keys - k.tick) / TICKRATE / 0.6) ** 2)))
    least = None
    if fall and not diving:  # perto demais, o corpo não caberia: abre um pouco a imagem depois da morte
        need = 2 * np.degrees(np.arctan(BODY_VIEW / 2 / (0.75 * np.maximum(np.linalg.norm(d, axis=1), 1))))
        least = np.minimum(_smooth(need, 2), 90) * _ease((keys - fall[0] + 0.2 * TICKRATE) / (0.6 * TICKRATE))
        fovs = np.maximum(fovs, least)
    if diving:  # direção e FOV também chegam iguais aos do jogador
        # a direção chega antes da posição: quando as mãos aparecem, a câmera já olha como ele
        s = _ease((keys - dive) / (pov_tick - dive) / 0.72)
        turn = turn + s * _wrap(np.interp(keys, dense, yaw) - turn)
        pitch = pitch + s * (np.interp(keys, dense, track(tr.pitch)) - pitch)
        trust, hold = np.maximum(s > 0.98, np.abs(s - 0.5) > 0.4), int((keys > pov_tick - 0.15 * TICKRATE).sum())
        turn, pitch = _calm(keys, turn, trust, 0.2 * fov, hold), _calm(keys, pitch, trust, 0.15 * fov, hold)
        fovs = fovs + s * (POV_FOV - fovs)
    return Campath(style, role, player, start, end, keys, pos, np.stack([pitch, turn], 1), fovs, kills,
                   linear, pov_tick, tr.slot, steamid, look.tilt[0] + np.interp(keys, dense, lean) * (look.tilt[1] - look.tilt[0]),
                   lambda t: at(exact, t), least, stops=stops)


def _body(demo, steamid, start, end, soft=2):
    """Olhos, centro do corpo, direção e inclinação do jogador, a cada 4 ticks."""
    tr = demo.tracks[steamid]
    dense = np.arange(start - TICKRATE, end + TICKRATE + 1, 4.0)
    ok = tr.alive & (tr.tick >= start - 640) & (tr.tick <= end + TICKRATE)
    if ok.sum() < 2:
        raise ValueError("Não há posições do jogador nesse trecho da demo.")
    track = lambda v: np.interp(dense, tr.tick[ok], v[ok])
    feet = np.stack([track(c) for c in tr.pos.T], 1)
    eye = feet + np.stack([0 * dense, 0 * dense, EYE - DUCK * track(tr.duck)], 1)
    yaw = np.interp(dense, tr.tick[ok], np.unwrap(tr.yaw[ok], period=360))
    at = lambda v: lambda t: np.stack([np.interp(t, dense, c) for c in v.T], -1)
    return at(eye), at(_smooth(feet, soft) + (0, 0, CENTER)), lambda t: np.interp(t, dense, yaw), \
        lambda t: np.interp(t, dense, track(tr.pitch))


def _gap(to, now):
    """Quanto falta girar, sempre para o mesmo lado e sem dar voltas no fim."""
    d = np.unwrap(to - now, period=360)
    return d - 360 * np.round(d[-1] / 360)


def _reach(fov, height):
    """Distância em que cabem `height` unidades na altura da imagem."""
    return float(np.clip(height / 2 / (0.75 * np.tan(np.radians(fov / 2))), 52, 300)) * tweak.distance[0]


def _spot(demo, geo, ticks, targets, anchor, side, wanted, distance, floor, heights, cast=(), clear=False,
          facing=None, within=180):
    """Melhor lugar para uma câmera parada: (posição, para onde pode deslizar).

    `targets` (tick, alvo, 3) é o que precisa aparecer; `wanted` o ângulo em relação a `side` (dois lados valem).
    """
    heights = [max(6, h + tweak.height) for h in heights]
    # `facing`: o ângulo exato pedido, com lado; `within`: quantos graus pode fugir dele
    az = np.radians(np.arange(0, 360, 15) + (0 if facing is None else side + facing))
    c = np.array([(r * np.cos(a), r * np.sin(a), h) for a in az for h in heights
                  for r in distance * np.array([0.6, 0.8, 1, 1.25] + [0.3, 0.45] * tweak.exact)])
    c = c + (anchor[0], anchor[1], floor)
    c = c[~geo.crosses(anchor, c)]
    c = c[~geo.tight(c, CLEARANCE)]
    if not len(c):
        raise ValueError("Não há espaço para a câmera nesse lugar.")
    flat = c - anchor
    angle = np.degrees(np.arctan2(flat[:, 1], flat[:, 0])) - side
    if facing is not None:
        away = np.abs(_wrap(angle - facing))
        cost = 12 * (away / 45) ** 2 + np.where(away > within, 1000.0, 0)
        if away.min() > within:
            raise ValueError("Não há espaço para a câmera nessa direção.")
    else:
        cost = (12 if tweak.exact else 1) * (_off_side(angle, tweak.angle if tweak.angle is not None else wanted) / 45) ** 2
    cost += ((np.linalg.norm(flat[:, :2], axis=1) - distance) / (distance / 2)) ** 2
    hidden = geo.hides(c[:, None, None], targets[None]).mean((1, 2))
    cost += 12 * hidden
    gap = np.linalg.norm(c[:, None, None] - targets[None], axis=-1).min((1, 2))
    cost += 8 * np.clip((80 - gap) / 80, 0, 1)
    fog = smoke_cover(c, targets[len(ticks) // 2, 0], [s for a, b, s in demo.smokes if a <= ticks[-1] and b >= ticks[0]])
    if clear:  # de longe qualquer smoke no meio esconde o jogador: vale o clipe todo
        for tick, target in zip(ticks[::4], targets[::4, 0]):
            fog = np.maximum(fog, smoke_cover(c, target, [s for a, b, s in demo.smokes if a <= tick <= b]))
        fog = 3 * fog
        d = targets[None, ::2, 0] - c[:, None]
        for sid, o in demo.tracks.items():  # nem alguém passando entre a câmera e ele
            if sid in cast:
                continue
            i = np.clip(np.searchsorted(o.tick, ticks[::2]), 0, len(o.tick) - 1)
            q = o.pos[i] + (0, 0, CENTER) - c[:, None]
            u = (q * d).sum(-1) / np.maximum((d * d).sum(-1), 1)
            off = q - np.clip(u, 0, 1)[..., None] * d
            cost += 10 * (o.alive[i] & (u > 0) & (u < 0.9) & (np.hypot(off[..., 0], off[..., 1]) < 30)
                          & (np.abs(off[..., 2]) < 48)).mean(1)
    cost += fog
    for sid, o in demo.tracks.items():  # ninguém na frente da lente
        near = o.alive & (o.tick >= ticks[0]) & (o.tick <= ticks[-1])
        if sid not in cast and near.any():
            d = np.linalg.norm(c[:, None] - o.pos[near][None, ::4] - (0, 0, CENTER), axis=-1).min(1)
            cost += 4 * np.clip((90 - d) / 90, 0, 1)
    best = int(cost.argmin())
    if hidden[best] > 0.5 or fog[best] > 4:
        raise ValueError("Não há lugar para ver o jogador.")
    start, away = c[best], np.cross((0, 0, 1), c[best] - anchor)
    away /= max(np.linalg.norm(away), 1e-6)
    for step in (30, -30, 15, -15):
        end = start + step * away
        if not geo.crosses(start, end) and not geo.tight(end, CLEARANCE):
            return start, end
    return start, start


def _still_clip(style, role, player, start, end, a, b, center_at, fov, kills, pov_tick, slot, steamid, tilt=0.0):
    path_end = pov_tick or end
    keys = np.linspace(start, path_end, max(4, round((path_end - start) / 8) + 1))
    pos = a + _ease((keys - start) / (path_end - start))[:, None] * (b - a)
    pitch, turn = _aim(center_at(keys) - pos)
    return Campath(style, role, player, start, end, keys, pos, np.stack([pitch, turn], 1), np.full(len(keys), float(fov)),
                   kills, False, pov_tick, slot, steamid, np.full(len(keys), float(tilt)))


def _cut_times(demo, steamid, kills, length, lead, quiet=False):
    """(início, chegada ao POV, fim) de um clipe de introdução. Com `quiet`, o jogador não atira nenhuma vez antes do POV."""
    first = _quiet_shot(demo, steamid, kills[0].tick, length + lead) if quiet else _first_shot(demo, steamid, kills[0].tick)
    pov_tick = int(first - lead * TICKRATE)
    start = int(pov_tick - max(1.0, length / tweak.speed[0] + tweak.before) * TICKRATE)
    if start < 0:
        raise ValueError("A kill está perto demais do começo da demo.")
    return start, pov_tick, _before_death(demo.tracks[steamid], kills[-1].tick, int(kills[-1].tick + POST * TICKRATE))


def _track_clip(demo, geo, role, steamid, player, kills, style, fov, zoom, track=Track()):
    """Corpo caindo, da direção pedida; em lugar apertado, de mais perto; sem espaço nela, da mais próxima que der."""
    if tweak.side or tweak.angle is not None:  # "pela esquerda", "por trás"... no pedido por escrito
        angle = tweak.angle if tweak.angle is not None else abs(track.spot or 90) if track.spot != 180 else 90
        spots = [tweak.side * angle] if tweak.side else [angle, -angle]
    else:
        spots = [track.spot]
    error = None
    for within in (22, 180) if spots[0] is not None else (180,):
        for near in (1, 0.62, 0.4):
            for spot in spots:
                try:
                    clip = _track_from(demo, geo, steamid, player, kills, style, near, track, spot, within)
                except ValueError as e:
                    error = error or e
                    continue
                if not verify(geo, clip):
                    return clip
    if spots[0] is not None:  # melhor de outro lado do que trocar de estilo
        clip = _track_clip(demo, geo, role, steamid, player, kills, style, fov, zoom, replace(track, spot=None)) \
            if not (tweak.side or tweak.angle is not None) else None
        if clip:
            clip.note = "Sem espaço na direção pedida: o programa escolheu outro lado."
            return clip
    raise error or ValueError("Não há lugar de onde ver o corpo cair.")


def _track_from(demo, geo, steamid, player, kills, style, near, track, spot, within):
    """De longe, com FOV baixo: a câmera quase não sai do lugar, gira com o corpo que cai e fecha devagar."""
    k = kills[-1]
    start, end = int(k.tick - max(0.3, 1.2 + tweak.before) * TICKRATE), int(k.tick + max(0.8, 2.4 + tweak.after) * TICKRATE)
    if start < 0:
        raise ValueError("A kill está perto demais do começo da demo.")
    _, center, yaw, _ = _body(demo, steamid, start, k.tick, 1)
    dense = np.arange(start - TICKRATE, end + TICKRATE + 1, 4.0)
    fall = _body_fall(demo, geo, steamid, dense)
    if fall is None:
        raise ValueError("A demo não mostra a queda desse jogador.")
    path = center(np.minimum(dense, k.tick)) + fall[1]
    follow = lambda t: np.stack([np.interp(t, dense, c) for c in path.T], -1)
    here, land = follow(float(k.tick)), follow(float(end))
    # sem direção pedida: de lado para a queda, que cruza a imagem; se ele cai no lugar, de lado para o tiro
    way = land - here
    if np.hypot(*way[:2]) < 10:
        way = np.subtract(k.victim_pos, k.attacker_pos)
    side = np.degrees(np.arctan2(way[1], way[0])) if spot is None else float(yaw(float(k.tick)))
    ticks = np.arange(start, end, 12.0)
    a, b = _spot(demo, geo, ticks, np.stack([follow(ticks), np.broadcast_to(land, (len(ticks), 3))], 1), here,
                 side, 90, near * _reach(TRACK_FOV, TRACK_VIEW[0]), here[2] - CENTER, (30, 44, 60), (steamid,), clear=True,
                 facing=spot, within=within)
    clip = _still_clip(style, VICTIMS, player, start, end, a, b, follow, TRACK_FOV, kills, None, demo.tracks[steamid].slot, steamid)
    clip.subject = follow
    if spot is not None:
        gone = _wrap(np.degrees(np.arctan2(*(clip.path(np.array([float(k.tick)]))[0] - here)[1::-1])) - side)
        if abs(_wrap(gone - spot)) > 30:
            clip.note = f"Sem espaço na direção pedida: a câmera ficou {SPOTS[min(SPOTS, key=lambda x: abs(_wrap(x - gone)))]}."
    after = clip.ticks >= k.tick
    if geo.hides(clip.pos[after], follow(clip.ticks[after])).mean() > 0.25:
        raise ValueError("Não há lugar de onde ver o corpo cair.")
    # o FOV sai da distância, para o corpo ter o mesmo tamanho em qualquer lugar, e só fecha
    keys = clip.ticks
    far = np.linalg.norm(follow(keys) - clip.pos, axis=1)
    fit = lambda height, d: 2 * np.degrees(np.arctan(height / 2 / 0.75 / d))
    wide = min(fit(TRACK_VIEW[0], far.mean()), TRACK_MAX if near == 1 else 60)
    tight = min(fit(TRACK_VIEW[1], far[-1]), 0.75 * wide)
    if tweak.zoom_in if tweak.zoom_in is not None else track.zoom and not tweak.zoom_out:
        pace = float(np.clip(track.speed * tweak.speed[0], 0.1, 5))
        # rápido, ele começa mais perto da morte e termina antes do fim; lento, o clipe acaba antes de fechar tudo
        u = np.clip(((keys - start) / (end - start) - (k.tick - start) / (end - start) * max(0, 1 - 1 / pace)) * pace, 0, 1)
        soft = np.clip(pace, 0.5, 1)
        clip.fov = wide + ((1 - soft) * u + soft * _ease(u)) * (tight - wide)
    else:
        clip.fov = np.full(len(keys), min(wide, fit(TRACK_STILL, far.mean())))
    clip.fov_min = np.minimum(fit(BODY_VIEW, far), clip.fov)
    return clip


def _group_clip(demo, geo, role, steamid, player, kills, style, fov, zoom):
    """Câmera baixa, quase parada, com o jogador e até dois colegas; depois corta para o POV."""
    start, pov_tick, end = _cut_times(demo, steamid, kills, 2.5, CUT_LEAD)
    middle, fov = (start + pov_tick) / 2, max(fov, 50)
    cast = [steamid, *_mates(demo, steamid, middle)]
    bodies = [_body(demo, sid, start, pov_tick) for sid in cast]
    ticks = np.arange(start, pov_tick + 1, 12.0)
    targets = np.stack([b[1](ticks) for b in bodies], 1)
    here = targets[len(ticks) // 2].mean(0)
    if geo.crosses(targets[len(ticks) // 2, 0], here):  # há uma parede entre eles
        targets = targets[:, :1]
        here = targets[len(ticks) // 2, 0]
    spread = np.linalg.norm(targets - here, axis=-1).max()
    a, b = _spot(demo, geo, ticks, targets, here, float(bodies[0][2](middle)), 25,
                 min(_reach(fov, 115) + 0.8 * spread, 420), here[2] - CENTER, (16, 26, 40), cast)
    n = targets.shape[1]
    look = lambda t: (np.sum([b[1](t) for b in bodies[:n]], 0) / n + bodies[0][1](t)) / 2 + (0, 0, 8)
    clip = _still_clip(style, role, player, start, end, a, b, look, fov, kills, pov_tick, demo.tracks[steamid].slot, steamid)
    clip.subject = _body(demo, steamid, start, pov_tick, 1)[1]
    return clip


def _travel(demo, geo, style, role, player, kills, steamid, start, pov_tick, end, line, frac, aim_at, fov, subject, blend):
    """Voa pela linha até os olhos do jogador. `frac(t)` é a fração percorrida; `blend(t)` a passagem para a mira dele."""
    eye, _, yaw, tilt = _body(demo, steamid, start, pov_tick, 1)
    mine = eye(float(pov_tick))
    line = _over_shoulder(geo, mine, float(yaw(float(pov_tick))), routes.of(demo, geo).tighten(line))
    keys = np.linspace(start, pov_tick, max(8, round((pov_tick - start) / 3) + 1))
    guide = routes.along(line, frac(keys))
    if tweak.height and style == FLY:  # nos outros a altura entra na escolha do lugar
        guide = _raised(geo, guide, tweak.height * (1 - _ease((keys - start) / (pov_tick - start) / 0.8)))
    # no fim anda junto com o jogador: se chegasse parada, a imagem daria um tranco ao virar a visão dele
    joined = guide + _ease((keys - (pov_tick - 0.7 * TICKRATE)) / (0.5 * TICKRATE))[:, None] * (eye(keys) - mine)
    if not geo.crosses(joined[:-1], joined[1:]).any():
        guide = joined
    at = lambda t: np.stack([np.interp(t, keys, c) for c in guide.T], -1)
    pos, keys, linear = _smooth_path(geo, keys, guide, at, pinned=False, soft=0.00025 * (3 / 8) ** 4, ends=(0, 4))
    aim = aim_at(keys, pos)
    s = blend(keys)
    pitch, turn = _view(geo, pos, aim, yaw(keys), tilt(keys), s, keys, fov)
    fovs = fov + s * (POV_FOV - fov)
    return Campath(style, role, player, start, end, keys, pos, np.stack([pitch, turn], 1), fovs, kills, linear, pov_tick,
                   demo.tracks[steamid].slot, steamid, subject=subject)


def _enemies_clip(demo, geo, role, steamid, player, kills, style, fov, zoom):
    """Mostra quem vai morrer e recua, ainda olhando para eles, até os olhos de quem mata."""
    start, pov_tick, _ = _cut_times(demo, steamid, kills, 3.9, QUIET_LEAD, True)
    end = pov_tick + ARRIVED  # acaba na chegada: o tiro não aparece
    net, fov = routes.of(demo, geo), max(fov, 50)
    mine = _body(demo, steamid, start, pov_tick)[0](float(pov_tick))
    ids = list(dict.fromkeys(k.victim_id for k in kills))
    foes = [_body(demo, sid, start, pov_tick)[1] for sid in ids]
    hold = start + 1.0 * TICKRATE
    now = np.stack([f(hold) for f in foes])
    keep = [i for i in range(len(foes)) if np.linalg.norm(now[i] - now[0]) < 350
            and (i == 0 or not geo.crosses(now[0], now[i]))]
    ticks = np.arange(start, hold + 1, 12.0)
    targets = np.stack([foes[i](ticks) for i in keep], 1)
    way = net.between(now[0] + (0, 0, 16), mine)
    if routes.size(way) < 250:
        raise ValueError("Os jogadores estão perto demais para esse estilo.")
    ahead = routes.along(way, min(1, 200 / routes.size(way))) - now[0]
    here = now[keep].mean(0)
    if len(keep) > 1 and geo.crosses(now[0], here):
        here = now[0]
    a, _ = _spot(demo, geo, ticks, targets, here, np.degrees(np.arctan2(ahead[1], ahead[0])), 0,
                 min(_reach(fov, 120), 0.5 * routes.size(way)), here[2] - CENTER, (30, 45, 60), [ids[i] for i in keep])
    line = net.between(a, mine)
    fly = float(np.clip(routes.size(line) / 380, 1.6, 2.9)) / tweak.speed[0] * TICKRATE
    frac = lambda t: _ease(_warp((t - (pov_tick - fly)) / fly))
    look = lambda t, pos: np.mean([foes[i](np.minimum(t, pov_tick)) for i in keep], 0)
    subject = _body(demo, ids[0], start, pov_tick, 1)[1]  # aqui quem aparece é a primeira vítima
    clip = _travel(demo, geo, style, role, player, kills, steamid, start, pov_tick, end, line, frac, look, fov, subject,
                   lambda t: _ease((t - (pov_tick - 0.8 * fly)) / (0.7 * fly)))
    if _smoked(demo, clip) > 0.15:
        raise ValueError("Há smoke no caminho da câmera.")
    clip.stops = True
    return clip


def _fly_clip(demo, geo, role, steamid, player, kills, style, fov, zoom):
    """Vem de longe, por trás, por um caminho livre, e entra nos olhos do jogador."""
    start, pov_tick, end = _cut_times(demo, steamid, kills, 1.9, POV_LEAD)
    net, fov = routes.of(demo, geo), max(fov, 60)
    eye, center, yaw, _ = _body(demo, steamid, start, pov_tick)
    mine, face = eye(float(pov_tick)), np.radians(yaw(float(pov_tick)))
    dist, back = net.spread(mine, 1300 * max(1, tweak.distance[0]))
    far = np.nonzero((dist > (300 if tweak.exact else 450) * min(1, tweak.distance[0])) & (dist < 1100 * tweak.distance[0]))[0]
    if not len(far):
        raise ValueError("Não há espaço para o voo.")
    d = net.nodes[far] - mine
    straight = np.linalg.norm(d, axis=1)
    behind = np.degrees(np.arccos(np.clip(-(d[:, 0] * np.cos(face) + d[:, 1] * np.sin(face))
                                          / np.maximum(np.hypot(d[:, 0], d[:, 1]), 1), -1, 1)))
    cost = (behind / 60) ** 2 + 4 * (dist[far] / np.maximum(straight, 1) - 1) + np.abs(dist[far] - 900 * tweak.distance[0]) / 500
    cost += 0.8 * geo.hides(net.nodes[far], mine) + np.abs(d[:, 2]) / 200
    if tweak.exact:
        way = np.degrees(np.arctan2(d[:, 1], d[:, 0]) - face)
        cost += 5 * (_off_side(way, tweak.angle) / 45) ** 2 - (behind / 60) ** 2
    elif tweak.side:
        cost += 1.5 * (np.sign(d[:, 1] * np.cos(face) - d[:, 0] * np.sin(face)) != tweak.side)
    cost[behind > 100] = np.inf
    if not np.isfinite(cost).any():
        raise ValueError("Não há espaço atrás do jogador para o voo.")
    u = lambda t: np.clip((t - start) / (pov_tick - start), 0, 1)
    frac = lambda t: 1 - (1 - _warp(u(t))) ** 1.6

    def look(t, pos):
        near = np.clip((np.linalg.norm(eye(t) - pos, axis=1) - 90) / 150, 0, 1)[:, None]
        front = pos + 200 * np.stack([np.cos(np.radians(yaw(t))), np.sin(np.radians(yaw(t))), 0 * t], 1)
        return front + near * (center(t) - front)
    # voa por alguns caminhos diferentes e fica com o mais suave
    made, subject = [], _body(demo, steamid, start, pov_tick, 1)[1]
    for _ in range(FLIGHTS):
        best = int(cost.argmin())
        if not np.isfinite(cost[best]) or made and cost[best] > made[0][2] + 2:
            break
        clip = _travel(demo, geo, style, role, player, kills, steamid, start, pov_tick, end,
                       net.walk(int(far[best]), back, mine), frac, look, fov, subject, lambda t: _ease((u(t) - 0.55) / 0.35))
        if not verify(geo, clip):
            made.append((_rough(clip) + 6 * _smoked(demo, clip) + cost[best], len(made), cost[best], clip))
        cost[np.linalg.norm(net.nodes[far] - net.nodes[far[best]], axis=1) < 180] = np.inf
    if not made:
        raise ValueError("Não há espaço para o voo.")
    return min(made)[3]


def _smoked(demo, clip):
    """Fração do trajeto até o POV que passa por dentro de smoke."""
    t = np.linspace(clip.start_tick, clip.pov_tick, 40)
    p, inside = clip.path(t), np.zeros(40, bool)
    for a, b, center in demo.smokes:
        inside |= (t >= a) & (t <= b) & (np.linalg.norm(p - center, axis=1) < SMOKE_RADIUS)
    return float(inside.mean())


def _rough(clip):
    """Quanto o trajeto até o POV tem de trancos, curvas e giros; 0 é um deslizar perfeito."""
    t = np.arange(clip.start_tick, clip.pov_tick + 0.1, 2.0)
    speed = np.diff(clip.path(t), axis=0) * TICKRATE / 2
    jolt = np.percentile(np.linalg.norm(np.diff(speed, axis=0), axis=1), 95) * TICKRATE / 2
    turned = np.abs(np.diff(clip.angles[:, 1])).sum()
    way = speed[np.linalg.norm(speed, axis=1) > 40]
    bend = np.degrees(np.abs(np.diff(np.unwrap(np.arctan2(way[:, 1], way[:, 0])))).sum()) if len(way) > 2 else 0.0
    return jolt / 800 + turned / 120 + bend / 90


def _sequence_clip(*who):
    import sequencia  # ele também usa este módulo
    return sequencia.build(*who)


SPECIAL = {SEQUENCE: _sequence_clip, TRACK: _track_clip, GROUP: _group_clip, ENEMIES: _enemies_clip, FLY: _fly_clip}


def _ease(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def _warp(x):
    """O tempo do movimento, de 0 a 1, com a velocidade pedida para o começo e para o fim."""
    x, a, b = np.clip(x, 0, 1), min(tweak.speed[1], 2.5), min(tweak.speed[2], 2.5)
    return x if a == b == 1 else ((a + b - 2) * x + 3 - 2 * a - b) * x * x + a * x


def _zones(values, u):
    """Fator do começo ao fim do clipe; o do clipe todo já foi aplicado."""
    return values[1] + _ease(u) * (values[2] - values[1])


def _off_side(side, wanted):
    """Quantos graus falta para o ângulo pedido; sem lado escolhido, valem os dois."""
    return np.abs(_wrap(side - tweak.side * wanted)) if tweak.side else np.abs(np.abs(_wrap(side)) - wanted)


def _raised(geo, guide, lift):
    for part in (1, 0.6, 0.3):
        up = guide + part * lift[:, None] * (0, 0, 1)
        if not geo.crosses(up[:-1], up[1:]).any() and not geo.crosses(guide, up).any():
            return up
    raise ValueError("Não há altura livre para subir ou descer a câmera.")


def _dive(eyes, offset, ticks, dive, pov_tick):
    """A câmera acompanha o jogador enquanto a distância até os olhos cai a zero, com um final rápido.

    O jogo troca o corpo pelas mãos a `SWAP` unidades dos olhos: se ela freasse ali, a arma ficaria solta na frente.
    """
    x = _warp((ticks - dive) / (pov_tick - dive))
    return eyes + ((1 - x * x) ** 1.7)[:, None] * offset


def _calm(ticks, angle, trust, spread, hold):
    """Direção da câmera sem tremidas nem voltas inúteis: a curva mais suave que respeita o alvo.

    `trust` (0 a 1) diz onde o alvo vale: escondido ou colado na câmera, ele só a faria girar à toa. `spread` é quantos
    graus ela pode se afastar do alvo sem tirá-lo da imagem. Os últimos `hold` pontos ficam exatos.
    """
    n, trust = len(ticks), np.array(trust, float)
    trust[n - hold:] = 1
    good = trust > 0.3
    # em cada trecho em que o alvo vale, entra pelo lado mais curto em relação ao trecho anterior
    target, last = np.array(angle, float), None
    for run in np.split(np.arange(n), np.nonzero(np.diff(good))[0] + 1):
        if good[run[0]]:
            target[run] = np.unwrap(target[run], period=360)
            if last is not None:
                target[run] -= 360 * np.round((target[run[0]] - last) / 360)
            last = target[run[-1]]
    dt = np.diff(ticks) / TICKRATE
    # aceleração em cada ponto; os pontos podem não ser igualmente espaçados
    bend = np.zeros((n - 2, n))
    for i in range(n - 2):
        a, b = dt[i], dt[i + 1]
        bend[i, i:i + 3] = 2 / (a * (a + b)), -2 / (a * b), 2 / (b * (a + b))
    bend *= np.sqrt((dt[:-1] + dt[1:]) / 2)[:, None]
    length = np.gradient(np.asarray(ticks, float)) / TICKRATE
    weight = 180 / tweak.smooth * trust * good * length
    weight[n - hold:] = 1e7
    for _ in range(25):
        out = np.linalg.solve(np.diag(weight + 1e-6) + bend.T @ bend, (weight + 1e-6) * np.where(good, target, 0.0))
        far = good & (np.abs(out - target) > spread * np.where(trust < 1, 1.5, 1))
        far[n - hold:] = False
        if not far.any():
            break
        weight[far] *= 2
    return out


def _view(geo, pos, aim, yaw, tilt, s, ticks, fov):
    """Mira a câmera em `aim` e passa, com `s` indo de 0 a 1, para a visão do jogador. Devolve (pitch, yaw)."""
    d = aim - pos
    pitch, turn = _aim(d)
    turn, pitch = turn + s * _wrap(yaw - turn), pitch + s * (tilt - pitch)
    # alvo atrás de parede ou colado na câmera não conta
    trust = _ease((np.hypot(d[:, 0], d[:, 1]) - 60) / 90) * ~geo.hides(pos, aim) * (np.abs(s - 0.5) > 0.4)
    trust, hold = np.maximum(s > 0.98, trust), max(3, int((ticks > ticks[-1] - 0.12 * TICKRATE).sum()))
    return _calm(ticks, pitch, trust, 0.2 * fov, hold), _calm(ticks, turn, trust, 0.3 * fov, hold)


def eyes_of(demo, clip):
    last = clip.pov_tick if clip.exit_tick and clip.pov_tick else int(clip.ticks[-1])
    eye, _, yaw, tilt = _body(demo, clip.steamid, int(clip.ticks[0]), last, 1)
    return lambda t: (eye(t), yaw(t), tilt(t))


def swap_tick(demo, clip):
    """Tick em que a imagem troca o corpo do jogador pela visão dele (na saída, o contrário)."""
    if clip.pov_only or not (clip.pov_tick or clip.exit_tick):
        return None
    if clip.pov_tick and clip.style in STYLES and clip.style not in (POV, ENEMIES, FLY, SEQUENCE):
        return clip.pov_tick  # estes cortam direto
    both = clip.pov_tick and clip.exit_tick  # aqui só interessa a entrada: a saída é um corte
    a, b = int(clip.ticks[0]), clip.pov_tick if both else int(clip.ticks[-1])
    t = np.arange(a, b + 1.0)
    inside = np.linalg.norm(_body(demo, clip.steamid, a, b, 1)[0](t) - clip.path(t), axis=1) < SWAP
    return int(t[inside][-1] if clip.exit_tick and not both else t[np.nonzero(~inside)[0][-1]]) if inside.any() and not inside.all() else clip.pov_tick


def _over_shoulder(geo, eye, yaw, line):
    """Troca o fim do trajeto para entrar por trás e um pouco acima da cabeça, quando ele já vem de trás."""
    look = np.array([np.cos(np.radians(yaw)), np.sin(np.radians(yaw)), 0.0])
    away = line[-2] - eye
    if away @ look > 0 or np.linalg.norm(away) < 110:
        return line
    for back, up in ((80, 26), (60, 18)):
        spot = eye - back * look + (0, 0, up)
        if not geo.crosses(np.stack([spot, line[-2]]), np.stack([eye, spot])).any() and not geo.tight(spot, CLEARANCE):
            return np.concatenate([line[:-1], spot[None], line[-1:]])
    return line


def _solve(demo, geo, steamid, ticks, eye_at, center_at, heading, angles, distance, pov_tick, side_weight=None,
           ignore=(), lift=15.0, heights=(-8, 18, 50), low=False):
    """Programação dinâmica: a sequência de posições livres de menor custo ao longo do clipe.

    `angles` é (início, fim) ou um ângulo por passo; `distance` também pode variar a cada passo.
    `low`: o alvo são os pés, então a altura da câmera se mede dos olhos, não dele.
    """
    n, dt = len(ticks), (ticks[1] - ticks[0]) / TICKRATE
    eyes, centers = eye_at(ticks), center_at(ticks)
    wanted = np.linspace(*angles, n) if len(angles) == 2 else angles
    distance = np.broadcast_to(distance, n)
    side_weight = np.ones(n) if side_weight is None else side_weight
    pace = np.linalg.norm(np.diff(eyes, axis=0), axis=1) / dt  # a câmera pode ir tão rápido quanto o alvo
    az = np.radians(np.arange(0, 360, 15))
    ring = lambda far: np.array([(r * np.cos(a), r * np.sin(a), h) for a in az for h in heights
                                 for r in (45, 70, far * 0.7, far, far * 1.3)])
    # em volta do jogador, só o que se alcança em linha reta a partir dos olhos: nunca do outro lado da parede
    around = []
    for e, c, far in zip(eyes, centers, distance):
        p = (e if low else c + (0, 0, EYE - CENTER)) + ring(far)
        p = p[~geo.crosses(e, p)]
        around.append(p[~geo.tight(p, CLEARANCE + 4)])
    cands, unary = [], []
    for i in range(n):
        # o rastro do próprio jogador é sempre um caminho possível
        trail = eye_at(ticks[i] - TICKRATE * np.array([0.25, 0.5, 0.75, 1.0, 1.25, 1.5]))
        c = np.concatenate([trail] + [around[j] for j in range(max(0, i - 2), min(n, i + 3))])
        e, m = eyes[i], centers[i]
        d = c - e
        flat = np.hypot(d[:, 0], d[:, 1])
        side = np.degrees(np.arctan2(d[:, 1], d[:, 0])) - heading[i]
        # aceita os dois lados do jogador; a continuidade mantém a câmera em um deles
        cost = side_weight[i] * (_off_side(side, wanted[i]) / 45) ** 2
        cost += ((np.linalg.norm(d, axis=1) - distance[i]) / (distance[i] / 2)) ** 2 + ((d[:, 2] - lift) / 60) ** 2
        cost += 6 * np.clip((50 - flat) / 50, 0, 1)
        cost += 9 * geo.hides(c, e) + 9 * geo.hides(c, m)  # ver o jogador vale mais que o ângulo ideal
        cost += smoke_cover(c, e, [s for a, b, s in demo.smokes if a <= ticks[i] <= b])
        for sid, o in demo.tracks.items():  # não encostar em outros jogadores
            j = min(np.searchsorted(o.tick, ticks[i]), len(o.tick) - 1)
            if sid != steamid and sid not in ignore and o.alive[j] and abs(o.tick[j] - ticks[i]) < 32:
                cost += 8 * np.maximum(0, 1 - np.linalg.norm(c - o.pos[j] - (0, 0, EYE), axis=1) / 90)
        if pov_tick and i == n - 1:  # daqui a câmera entra no jogador: a entrada inteira tem de estar livre
            t = np.linspace(ticks[-1], pov_tick, 24)
            es = eye_at(t)
            ways = np.stack([_dive(es, x, t, ticks[-1], pov_tick) for x in d])
            cost += 1000 * (geo.crosses(ways[:, :-1], ways[:, 1:]) | geo.crosses(es[1:], ways[:, 1:])).any(1)
            cost += 20 * geo.tight(ways[:, :18], CLEARANCE).mean(1)
        best = np.unique(np.concatenate([np.arange(len(trail)), np.argsort(cost)[:170]]))
        cands.append(c[best])
        unary.append(cost[best])
    side = np.array([(8, 0, 0), (-8, 0, 0), (0, 8, 0), (0, -8, 0), (0, 0, 8), (0, 0, -8)], float)
    total, back = unary[0], []
    for i in range(1, n):
        a, b = np.broadcast_arrays(cands[i - 1][:, None], cands[i][None])
        v = (b - a) / dt
        rel = np.linalg.norm(v - (centers[i] - centers[i - 1]) / dt, axis=-1)
        speed = np.linalg.norm(v, axis=-1)
        step = dt * (2 * (rel / 130) ** 2 + 2 * (np.maximum(0, speed - max(300, 1.2 * pace[i - 1])) / 60) ** 2)
        m = total[:, None] + step
        # testa colisão só nas transições que podem ganhar
        rows, cols = np.nonzero(m <= np.partition(m, min(40, len(m) - 1), axis=0)[min(40, len(m) - 1)])
        hit = geo.crosses(a[rows, cols], b[rows, cols])
        rub = geo.crosses(a[rows, cols][:, None] + side, b[rows, cols][:, None] + side).mean(1)
        full = np.full(m.shape, 1e6) + m
        full[rows, cols] = m[rows, cols] + 1e6 * hit + 12 * rub
        back.append(full.argmin(0))
        total = full.min(0) + unary[i]
    j = int(total.argmin())
    if total[j] >= 1000:
        # sem caminho melhor: segue exatamente por onde o jogador passou, meio segundo atrás
        return eye_at(ticks - 0.5 * TICKRATE)
    out = [cands[-1][j]]
    for i in range(n - 1, 0, -1):
        j = back[i - 1][j]
        out.append(cands[i - 1][j])
    return np.array(out[::-1])


def _smooth_path(geo, keys, guide, center_at, pinned, soft=0.0012, ends=(0, 0)):
    """Suaviza o caminho o quanto o mapa permite. Devolve (posições, ticks, ligar por retas?).

    `ends` é quantos pontos do começo e do fim não podem sair do lugar.
    """
    n, soft = len(keys), soft / tweak.smooth
    fine = np.arange(keys[0], keys[-1] + 0.5, 1.0)
    owner = np.clip(np.searchsorted(keys, fine), 1, n - 1)
    base = np.stack([np.interp(fine, keys, c) for c in guide.T], 1)
    target = center_at(fine)
    # onde o próprio guia já passa rente (porta estreita, entrada nos olhos) não dá para exigir folga
    narrow, unseen = geo.tight(base, CLEARANCE), geo.hides(base, target)
    bend = np.diff(np.eye(n), 2, axis=0)
    weight = np.full(n, soft)
    if pinned:
        weight[-2:] = 1e4
    weight[:ends[0]] = weight[n - ends[1]:] = 1e4
    for _ in range(60):
        pos = np.linalg.solve(np.diag(weight) + bend.T @ bend, weight[:, None] * guide)
        curve = spline(keys, pos, fine)
        bad = (geo.tight(curve, CLEARANCE) & ~narrow) | (geo.hides(curve, target) & ~unseen)
        cross = geo.crosses(curve[:-1], curve[1:])
        cross |= geo.crosses(base[1:], curve[1:]) & narrow[1:]
        bad[1:] |= cross
        if not bad.any():
            return pos, keys, False
        # aproxima do guia só os pontos em volta do problema
        hit = np.zeros(n, bool)
        for k in np.unique(owner[bad]):
            hit[max(0, k - 2):k + 2] = True
        weight[hit] = np.minimum(weight[hit] * 3, 1e4)
    if not cross.any() and not (geo.tight(curve, CLEARANCE / 2) & ~narrow).any():
        return pos, keys, False  # só perde o jogador de vista ou a folga por instantes
    return guide, keys, True


def verify(geo, clip):
    """Quantos ticks do trajeto final atravessam o mapa (tem de ser zero)."""
    if clip.pov_only:
        return 0
    if clip.pov_tick and clip.exit_tick:
        spans = (clip.start_tick, clip.pov_tick), (clip.exit_tick, clip.end_tick)
    else:
        spans = (clip.exit_tick or clip.start_tick, clip.pov_tick or clip.end_tick),
    hits = 0
    for a, b in spans:
        t = np.arange(a, b + 0.25, 0.5)
        curve = clip.path(t)
        jump = np.isin(t[:-1], clip.cuts)  # num corte a câmera não anda de um lugar ao outro
        hits += int((geo.crosses(curve[:-1], curve[1:]) & ~jump).sum())
    return hits
