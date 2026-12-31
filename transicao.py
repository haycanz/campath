"""Transição entre mapas: um campath sai dos olhos de um jogador numa demo e outro entra nos olhos de um jogador em outra.

No instante da troca as duas câmeras têm a mesma velocidade (vista da própria câmera), a mesma inclinação, o mesmo giro e
o mesmo FOV, então o movimento de uma continua na outra. As duas passam `over` ticks do ponto de troca, com o movimento
ainda igual: é nesse trecho que os vídeos se fundem.

Os dois lados são calculados do mesmo jeito, do ponto de troca até os olhos; na saída o tempo corre ao contrário.

Cada lado pode ser a visão do jogador ou um campath (Corpo caindo, Ombro...). Nesse caso a câmera sai do último ponto do
campath, ou chega ao primeiro, em vez dos olhos. No estilo GTA não há caminho até lá: a imagem corta para cima do jogador.

O Voo pelo mapa é diferente: serve para duas jogadas no mesmo mapa, e os dois lados são pedaços do mesmo campath; ver voo.py.
"""
from dataclasses import dataclass, replace

import numpy as np

import camera
import routes
import voo
from camera import (KILLER, POST, POV_FOV, PRE, Campath, _aim, _body, _ease, _first_shot, _over_shoulder,
                    _smooth_path, _before_death, _view, _wrap, smoke_cover, split_clips, swap_tick, verify, eyes_of)
from demo import TICKRATE

AUTO, WALL, SPIN, SKY = "Automática", "Objeto na frente", "Giro rápido", "Pelo céu"
GROUND = "Pelo chão"
GTA = "GTA (visto de cima)"
FLIGHT = "Voo pelo mapa"
HELP = {
    AUTO: "Testa parede, giro e céu nos dois mapas e usa a melhor. Se nenhuma couber, usa a GTA.",
    WALL: "A câmera passa colada numa parede e sai de trás de outra, já no segundo mapa.",
    SPIN: "Um giro rápido começa num mapa e termina no outro.",
    SKY: "Sobe olhando para o céu num mapa e desce do céu no outro.",
    GROUND: "Mergulha até o chão tapar a imagem e sai do chão do outro mapa. Combina com a Sequência e o Corpo caindo.",
    GTA: "Como a troca de personagem do GTA: sobe em três saltos vendo tudo de cima, corre para o lado e desce no outro mapa.",
    FLIGHT: "Só para duas jogadas no mesmo mapa: mostra a kill de fora, voa por cima das paredes e chega à outra jogada.",
}
VIEW = "Visão do jogador (POV)"
# câmeras de cada lado. Na saída não entram as que terminam na visão do jogador: seriam iguais a ela
OUT_VIEWS = (VIEW, camera.SEQUENCE, camera.TRACK, camera.SHOULDER, camera.CHASE, camera.ORBIT, camera.FACE)
IN_VIEWS = (*OUT_VIEWS, camera.APPROACH, camera.PULL, camera.BOOTS, camera.GROUP, camera.ENEMIES, camera.FLY, camera.POV)
CALM = 1.5       # segundos entre a chegada da câmera ao segundo jogador e o primeiro tiro dele
LEAVE = 0.45     # segundos entre a última kill e a saída dos olhos
LOW = 24         # altura da câmera quando o chão tapa a imagem
TOUCH = 22       # distância entre a câmera e a parede que tapa a imagem
KEY = 3          # ticks entre os pontos do campath
TRIES = 12       # pares de lugares testados até o fim antes de desistir de um tipo
UP = np.array([0.0, 0.0, 1.0])


@dataclass(frozen=True)
class Plan:
    time: float      # segundos entre a troca e os olhos
    speed: float     # velocidade na troca
    over: int        # ticks que cada lado passa do ponto de troca
    turn: float      # segundos que o giro leva
    pitch: float
    fov: float
    bias: float      # quanto o Automático evita este tipo


PLANS = {
    WALL: Plan(1.5, 420.0, 8, 0.9, 0.0, 90.0, 0.0),
    SKY: Plan(2.0, 0.0, 16, 1.7, -75.0, 70.0, 0.7),
    SPIN: Plan(1.25, 350.0, 8, 0.4, 0.0, 90.0, 1.6),
    GROUND: Plan(1.2, 300.0, 10, 0.7, 78.0, 85.0, 0.0),
}


@dataclass(frozen=True)
class Pick:
    """O que a pessoa escolheu para um lado."""
    demo: object
    geo: object
    highlight: object
    kill: object = None    # None = a jogada inteira
    view: str = VIEW


def quiet_tick(demo, steamid, kill, travel, calm=CALM):
    """Tick em que a transição deve acabar: `calm` segundos antes de o jogador começar a atirar para fazer a kill.

    Se ele já vinha atirando, recua até uma pausa entre os tiros. De preferência a pausa cabe também a viagem da câmera
    (`travel` segundos); sem nenhuma pausa assim nos 8 segundos antes da kill, vale a mais longa.
    """
    first, shots = int(_first_shot(demo, steamid, kill)), np.asarray(demo.shots.get(steamid, ()))
    limit, need = kill - 8 * TICKRATE, calm * TICKRATE
    before = lambda t: int(max(shots[shots < t], default=-1 << 30))
    starts = [first]  # tiros que podem ser o primeiro visto, do último ao mais antigo
    while before(starts[-1]) >= limit:
        starts.append(before(starts[-1]))
    for room, back in ((need + travel * TICKRATE, 4 * TICKRATE), (need, 8 * TICKRATE)):
        for t in starts:
            if t >= kill - back and t - before(t) >= room:
                return int(t - need)
    t = max(starts, key=lambda t: t - before(t))
    return int(before(t) + 0.2 * (t - before(t)))


class Side:
    """Um lado da transição: a jogada e por onde a câmera pode andar em volta dela.

    `top`: é para o estilo GTA, que fica mais tempo vendo o jogador de cima. `flight`: é para o Voo pelo mapa. `fov`, `track` e `spots` são as opções
    gerais dos campaths; ver camera.build.
    """

    def __init__(self, pick, out, top=False, fov=POV_FOV, track=camera.Track(), spots=None, flight=False):
        demo, geo, highlight = pick.demo, pick.geo, pick.highlight
        self.demo, self.geo, self.out, self.player = demo, geo, out, highlight.player
        self.steamid = sid = highlight.steamid
        if not highlight.kills:
            raise ValueError("A jogada da transição precisa ter pelo menos uma kill.")
        groups, track_ = split_clips(highlight.kills), demo.tracks[sid]
        self.kills = [pick.kill] if pick.kill else groups[-1] if out else groups[0]
        self.base, self.fov, self.roll = None, POV_FOV, 0.0
        longest = int(max([sum(TOP_IN) + 1, *(p.time for p in PLANS.values())]) * TICKRATE) + 32
        self.travel = sum(TOP_IN) if top else max(p.time for p in PLANS.values())
        self.calm = CALM
        if flight:
            longest, self.travel, self.calm = int(2 * voo.TIME * TICKRATE), voo.TIME * (1 - voo.LAND), voo.CALM
        if pick.view != VIEW:
            self._from_campath(highlight, pick.view, fov, track, spots or {})
            self.edge = self.tick
            return
        track = track_
        first, last = self.kills[0].tick, self.kills[-1].tick
        if out:
            self.start = max(0, int(first - PRE * TICKRATE))
            self.tick = int(last + LEAVE * TICKRATE)
            # se ele morre em seguida, sai dos olhos antes disso
            self.tick = max(last + 4, min(self.tick, _before_death(track, last, self.tick + 8) - 8))
            self.end = None
        else:
            self.start = None
            self.tick = quiet_tick(demo, sid, first, self.travel, self.calm)
            self.end = _before_death(track, last, int(last + POST * TICKRATE))
        if not out and self.tick < longest:
            raise ValueError("A kill está perto demais do começo da demo.")
        self.eye, self.center, self.yaw, self.tilt = _body(demo, sid, self.tick - longest, self.tick + longest)
        self.mine = self.eye(float(self.tick))
        # onde o Voo começa ou acaba; na saída ele volta um pouco no tempo, para a kill aparecer de novo
        self.edge = max(self.start, int(last - voo.REPLAY * TICKRATE)) if out else self.tick

    def _from_campath(self, highlight, style, fov, track, spots):
        """O lado é um campath: a transição parte do último quadro dele ou chega ao primeiro."""
        demo, geo, out = self.demo, self.geo, self.out
        kills = self.kills[-1:] if out and style == camera.TRACK else self.kills[:1] if style == camera.TRACK else self.kills
        spot = spots.get(style)
        track = track if style == camera.TRACK else camera.Track(spot if spot in camera.PLACES.get(style, ()) else None)
        make = lambda: camera._killer_clips(demo, geo, highlight, kills, style, float(fov), False, [], track)[0]
        clip = make()
        if not out:  # o campath também precisa começar antes dos tiros
            late = (clip.start_tick - quiet_tick(demo, highlight.steamid, kills[0].tick, self.travel, self.calm)) / TICKRATE
            if late > 0:
                old, camera.tweak = camera.tweak, replace(camera.tweak, before=late)
                try:
                    clip = make()
                finally:
                    camera.tweak = old
        self.base = clip
        camera._handoff(demo, clip)
        self.player, self.steamid, self.kills = clip.player, clip.steamid, clip.kills
        self.start, self.end = clip.start_tick, clip.end_tick
        self.tick = t = clip.end_tick if out else clip.start_tick
        self.pose = pose = _sampled(clip, np.arange(clip.start_tick, (clip.end_tick if clip.exit_tick else clip.pov_tick or clip.end_tick) + 1.0))
        edge, near = (-1, -5) if out else (0, 4)
        self.mine, self.fov, self.roll = pose[edge, :3], float(pose[edge, 5]), float(pose[edge, 6])
        rate = (pose[edge] - pose[near]) / (4 if out else -4)  # por tick, no sentido da demo

        def held(when):
            """Depois da ponta o campath segue no embalo e para em instantes, para a câmera não dar um tranco."""
            gap = np.asarray(when, float) - t
            go = np.sign(gap) * 12 * (1 - np.exp(-np.abs(gap) / 12))
            return pose[edge] + rate * go[..., None]
        self.eye, self.yaw, self.tilt = lambda x: held(x)[..., :3], lambda x: held(x)[..., 4], lambda x: held(x)[..., 3]
        self.center = clip.subject or _body(demo, clip.steamid, clip.start_tick - 400, clip.end_tick + 400)[1]

    def explore(self):
        """Por onde dá para andar em volta da câmera."""
        self.net = routes.of(self.demo, self.geo)
        self.dist, self.back = self.net.spread(self.mine, 1200)

    def at(self, tau):
        """Tick da demo a `tau` segundos da troca, no sentido troca -> olhos."""
        return self.cut - tau * TICKRATE if self.out else self.cut + tau * TICKRATE

    def set_time(self, seconds):
        gap = int(seconds * TICKRATE)
        self.cut = self.tick + gap if self.out else self.tick - gap

    def nodes(self, near, far):
        return np.nonzero((self.dist >= near) & (self.dist <= far))[0]

    def fog(self, p):
        now = [s for a, b, s in self.demo.smokes if a <= self.tick <= b or a <= self.cut <= b]
        return smoke_cover(p, np.broadcast_to(self.mine, p.shape), now)

    def behind(self, p):
        """0 = atrás do jogador, 180 = na frente dele."""
        d = p - self.mine
        return np.abs(_wrap(np.degrees(np.arctan2(d[:, 1], d[:, 0])) - float(self.yaw(float(self.tick))) - 180))

    def toward(self, p):
        """Direção em que a câmera olha para o jogador a partir de `p`, na hora da troca."""
        d = self.center(float(self.cut)) - p
        return float(np.degrees(np.arctan2(d[1], d[0])))


@dataclass
class Spot:
    """Um lugar onde a troca pode acontecer."""
    line: np.ndarray  # da troca até os olhos
    move: np.ndarray  # direção em que a câmera sai do ponto, no sentido troca -> olhos
    base: float       # direção (yaw) da câmera olhando para o jogador
    face: float       # direção exigida na troca; no giro ela é livre
    cost: float
    hand: int = 0     # 1 = a câmera anda para a direita dela, -1 = para a esquerda


def view_rays(yaw, pitch, fov, n=(9, 7)):
    """Direções que cobrem a imagem 16:9 inteira. O FOV do jogo é o de uma tela 4:3."""
    y, p, half = np.radians(yaw), np.radians(pitch), np.tan(np.radians(fov / 2))
    ahead = np.array([np.cos(p) * np.cos(y), np.cos(p) * np.sin(y), -np.sin(p)])
    right = np.array([np.sin(y), -np.cos(y), 0.0])
    up = np.cross(right, ahead)
    a, b = np.meshgrid(np.linspace(-1, 1, n[0]) * half * 4 / 3, np.linspace(-1, 1, n[1]) * half * 0.75)
    d = ahead + a.reshape(-1, 1) * right + b.reshape(-1, 1) * up
    return d / np.linalg.norm(d, axis=1)[:, None]


def covered(geo, points, yaw, pitch, fov, reach):
    """Fração da imagem tapada por algo opaco a menos de `reach`, para cada ponto."""
    return geo.hides(points[:, None], points[:, None] + reach * view_rays(yaw, pitch, fov)[None]).mean(1)


def _unit(v):
    return v / max(np.linalg.norm(v), 1e-6)


def _length_cost(length, plan, ideal):
    return abs(length - ideal) / 400 + 3 * max(0.0, plan.speed * plan.time / 3 - length) / 100


def _spin_spots(side, plan):
    found = side.nodes(200, 1000)
    if not len(found):
        return []
    p = side.net.nodes[found]
    cost = (side.behind(p) / 70) ** 2 + np.abs(side.dist[found] - 450) / 400 + side.fog(p)
    cost += 0.8 * side.geo.hides(p, side.mine)
    out, tail = [], plan.speed * plan.over / TICKRATE + 20
    for i in np.argsort(cost)[:70]:
        line = side.net.walk(int(found[i]), side.back, side.mine)
        length, move = routes.size(line), _unit(line[1] - line[0])
        if (np.linalg.norm(line[1] - line[0]) < 90 or abs(move[2]) > 0.35 or length < plan.speed * plan.time / 3
                or not side.net.free(line[0], line[0] - tail * move)):
            continue
        base = side.toward(line[0])
        out.append(Spot(line, move, base, base, float(cost[i]) + move[2] ** 2))
    return out


def _wall_spots(side, plan):
    """Pontos colados numa parede que tapa a imagem inteira e termina adiante."""
    geo, net, found = side.geo, side.net, side.nodes(120, 900)
    if not len(found):
        return []
    turn = np.radians(np.arange(0, 360, 22.5))
    rays = np.stack([np.cos(turn), np.sin(turn), 0 * turn], 1)
    here = np.repeat(net.nodes[found], len(rays), 0)
    hit, normal = geo.touch(here, np.tile(rays, (len(found), 1)), 150)
    ok = (hit[:, 0] == hit[:, 0]) & (np.abs(normal[:, 2]) < 0.1)
    here, hit, normal = here[ok], hit[ok], normal[ok]
    if not len(hit):
        return []
    normal = normal * (1, 1, 0)
    normal /= np.linalg.norm(normal, axis=1)[:, None]
    p = hit + TOUCH * normal
    _, first = np.unique(np.concatenate([np.floor(p / 30), np.round(4 * normal[:, :2])], 1), axis=0, return_index=True)
    p, normal = p[first], normal[first]
    cost = np.linalg.norm(p - side.mine, axis=1) / 500 + (side.behind(p) / 110) ** 2 + side.fog(p)
    out, tail = [], plan.speed * plan.over / TICKRATE
    for i in np.argsort(cost)[:220]:
        face = float(np.degrees(np.arctan2(-normal[i, 1], -normal[i, 0])))
        for sign in (1, -1):
            move = sign * np.cross(UP, normal[i])
            a, b = p[i] - (tail + 12) * move, p[i] + 120 * move
            if not net.free(a, b) or geo.tight(np.linspace(a, b, 7), 11).any():
                continue
            # durante a fusão a parede precisa tapar tudo, nos dois mapas
            full = covered(geo, p[i] + np.linspace(-tail, tail, 5)[:, None] * move, face, plan.pitch, plan.fov, 420).min()
            if full < 0.93:
                continue
            try:
                line = np.concatenate([p[i][None], net.walk(net.entry(b), side.back, side.mine)])
            except ValueError:
                continue
            line = np.concatenate([line[:1], b[None], net.pull(np.concatenate([b[None], line[1:]]))[1:]])
            length = routes.size(line)
            if not np.isfinite(side.dist[net.entry(b)]) or not plan.speed * plan.time / 3 < length < 1300:
                continue
            right = np.array([np.sin(np.radians(face)), -np.cos(np.radians(face)), 0])
            hand = int(np.sign(right @ move)) * (-1 if side.out else 1)
            out.append(Spot(line, move, side.toward(p[i]), face,
                            float(cost[i]) + 12 * (1 - full) + _length_cost(length, plan, 450), hand))
        if len(out) >= 40:
            break
    return out


def _sky_spots(side, plan):
    """Pontos no alto, em lugar aberto, de onde só se vê céu."""
    geo, net, found = side.geo, side.net, side.nodes(0, 700)
    out = []
    if not len(found):
        return out
    found = found[np.argsort((side.behind(net.nodes[found]) / 90) ** 2 + side.dist[found] / 400)[:120]]
    for up in (320, 220, 140):
        p = net.nodes[found] + (0, 0, up)
        ok = np.nonzero(net.free(net.nodes[found], p) & ~geo.tight(p, 16))[0]
        for i in ok:
            base = side.toward(p[i])
            for off in (0, 40, -40, 80, -80, 130, -130, 180):
                shade = covered(geo, p[i][None], base + off, plan.pitch, plan.fov, 9000)[0]
                if shade < 0.02:
                    break
            else:
                continue
            node = int(found[i])
            line = net.pull(np.concatenate([p[i][None], net.nodes[node][None], net.walk(node, side.back, side.mine)[1:]]))
            cost = (side.behind(p[i][None])[0] / 90) ** 2 + (off / 120) ** 2 + 8 * shade + (320 - up) / 300
            out.append(Spot(line, _unit(line[1] - line[0]), base, base + off,
                            float(cost + side.fog(p[i][None])[0] + abs(routes.size(line) - 500) / 500)))
        if len(out) >= 30:
            break
    return out


def _ground_spots(side, plan):
    """Pontos rentes ao chão, onde ele tapa a imagem inteira durante a fusão."""
    geo, net, found = side.geo, side.net, side.nodes(60, 700)
    if not len(found):
        return []
    p = net.nodes[found]
    hit, normal = geo.touch(p, np.tile(-UP, (len(p), 1)), 110)
    ok = (hit[:, 0] == hit[:, 0]) & (normal[:, 2] > 0.97)
    found, p = found[ok], hit[ok] + (0, 0, LOW)
    if not len(found):
        return []
    cost = np.abs(side.dist[found] - 200) / 250 + side.fog(p) + 1.5 * geo.hides(net.nodes[found], side.mine)
    out, tail = [], plan.speed * plan.over / TICKRATE
    for i in np.argsort(cost)[:60]:
        line = net.walk(int(found[i]), side.back, side.mine)
        line = net.pull(np.concatenate([p[i][None], line]))
        ahead, base, length = line[1] - line[0], side.toward(p[i]), routes.size(line)
        if np.hypot(*ahead[:2]) < 5 or length < 40:
            continue
        move = _unit(ahead * (1, 1, 0))
        a, b = p[i] - (tail + 8) * move, p[i] + (tail + 8) * move
        if geo.crosses(a, b) or geo.tight(np.linspace(a, b, 5), 9).any():
            continue
        full = covered(geo, p[i] + np.linspace(-tail, tail, 5)[:, None] * move, base, plan.pitch, plan.fov, 260).min()
        if full > 0.98:
            out.append(Spot(line, move, base, base, float(cost[i]) + abs(length - 220) / 300))
        if len(out) >= 25:
            break
    return out


FIND = {WALL: _wall_spots, SPIN: _spin_spots, SKY: _sky_spots, GROUND: _ground_spots}


def _pair(kind, plan, a, b):
    """(custo, graus que A gira até a troca, graus que B gira depois dela), com os dois giros para o mesmo lado."""
    best = None
    for way in (1, -1):
        if kind == SPIN:
            # o giro total faz a direção do movimento, vista da câmera, ser a mesma nos dois mapas
            leaving = np.degrees(np.arctan2(-a.move[1], -a.move[0])) - a.base
            coming = np.degrees(np.arctan2(b.move[1], b.move[0])) - b.base
            total = (way * (leaving - coming) - 150) % 360 + 150
            half = total / 2, total / 2
            cost = ((total - 190) / 110) ** 2 + 3 * abs(a.move[2] + b.move[2])
        elif kind == GROUND:
            # o chão tem de correr para o mesmo lado da imagem nos dois mapas; o que falta, a câmera gira
            leaving = np.degrees(np.arctan2(-a.move[1], -a.move[0])) - a.base
            coming = np.degrees(np.arctan2(b.move[1], b.move[0])) - b.base
            total = way * _wrap(leaving - coming)
            half = total / 2, total / 2
            cost = (total / 90) ** 2 + 0.5 * (total < 0)
        elif kind == WALL:
            if a.hand != b.hand:
                return None
            half = (way * (a.face - a.base)) % 360, (way * (b.base - b.face)) % 360
            cost = sum(((x - 110) / 90) ** 2 for x in half)
        else:
            half = way * _wrap(a.face - a.base), way * _wrap(b.base - b.face)
            cost = sum(0.5 * (x < 0) for x in half)
        if best is None or cost < best[0]:
            best = cost, way * half[0], way * half[1]
    return best[0] + a.cost + b.cost, best[1], best[2]


def _pin(x, tau, value, rate, span, over):
    """Muda `x` para valer `value` na troca e andar em velocidade constante durante toda a fusão (`over` segundos de cada
    lado). Depois disso volta ao que era em `span` segundos."""
    x, now = np.asarray(x, float), int(np.searchsorted(tau, over - 1e-6))
    value, tau = value + np.asarray(rate) * tau[now], tau - tau[now]
    was, flat = x[now], (len(tau),) + (1,) * (x.ndim - 1)
    slope = (x[now + 1] - x[now]) / (tau[now + 1] - tau[now])
    u = np.clip(tau / span, 0, 1).reshape(flat)
    bent = x + (value - was) * (2 * u**3 - 3 * u**2 + 1) + (rate - slope) * span * (u**3 - 2 * u**2 + u)
    t = tau.reshape(flat)
    return np.where(t < 0, value + rate * t, bent)


def _leg(side, spot, plan, turned, spin, climb):
    """Campath de um lado. `turned` é quanto a câmera está girada na troca em relação à mira normal dela."""
    n, over = round((plan.time * TICKRATE) / KEY), plan.over / TICKRATE
    before = np.linspace(-over, 0, max(3, round(plan.over / KEY) + 1))[:-1]
    tau = np.concatenate([before, np.linspace(0, int(plan.time * TICKRATE) / TICKRATE, n + 1)])
    ticks, u = side.at(tau), np.clip(tau / tau[-1], 0, 1)
    line = spot.line
    if len(line) > 2 and not side.base:
        line = _over_shoulder(side.geo, side.mine, float(side.yaw(float(side.tick))), line)
    length = routes.size(line)
    way = length * (3 * u**2 - 2 * u**3) + plan.speed * tau[-1] * (u**3 - 2 * u**2 + u)
    guide = routes.along(line, np.clip(way / length, 0, 1))
    # perto dos olhos anda junto com o jogador, para a imagem não dar um tranco
    joined = guide + _ease((tau - tau[-1] + 0.6) / 0.45)[:, None] * (side.eye(ticks) - side.mine)
    if not side.geo.crosses(joined[:-1], joined[1:]).any():
        guide = joined
    flat = _unit(spot.move * (1, 1, 0)) * plan.speed
    guide = _pin(guide, tau, spot.line[0], flat + (0, 0, climb), 0.5, over)
    fixed = 2 * len(before) + 3
    if side.out:
        track = lambda t: np.stack([np.interp(t, ticks[::-1], c[::-1]) for c in guide.T], -1)
        pos, keys, linear = _smooth_path(side.geo, ticks[::-1], guide[::-1], track, False, 0.0012 * (KEY / 8) ** 4,
                                         (4, fixed))
        pos = pos[::-1]
    else:
        track = lambda t: np.stack([np.interp(t, ticks, c) for c in guide.T], -1)
        pos, keys, linear = _smooth_path(side.geo, ticks, guide, track, False, 0.0012 * (KEY / 8) ** 4, (fixed, 4))

    # olha para o jogador e, perto dele, para onde ele olha
    yaw = side.yaw(ticks)
    near = np.clip((np.linalg.norm(side.mine - pos, axis=1) - 90) / 150, 0, 1)[:, None]
    front = pos + 200 * np.stack([np.cos(np.radians(yaw)), np.sin(np.radians(yaw)), 0 * yaw], 1)
    pitch, turn = _view(side.geo, pos, front + near * (side.center(ticks) - front), yaw, side.tilt(ticks),
                        _ease((u - 0.55) / 0.35), tau * TICKRATE, plan.fov)
    zero = int(np.searchsorted(tau, 0))
    # o alvo foi escolhido com a mira aproximada: mantém a direção e o número de voltas
    off = turned + _wrap(spot.base - turn[zero])
    turn = _pin(turn, tau, turn[zero] + off, spin, plan.turn, over)
    pitch = _pin(pitch, tau, plan.pitch, 0.0, plan.turn if plan.pitch else 0.6, over)
    fov = _pin(np.full(len(tau), side.fov), tau, plan.fov, 0.0, 0.8 * plan.time, over)
    angles = np.stack([pitch, turn], 1)
    order = slice(None, None, -1) if side.out else slice(None)
    sid, slot = side.steamid, side.demo.tracks[side.steamid].slot
    if side.base:  # só o trecho entre a troca e o campath; os dois são unidos em `_attach`
        a, b = (side.tick, side.cut + plan.over) if side.out else (side.cut - plan.over, side.tick)
        return Campath("Saída" if side.out else "Entrada", side.base.role, side.player, a, b, ticks[order], pos[order],
                       angles[order], fov[order], side.kills, linear, None, slot, sid, side.roll * _ease((u - 0.6) / 0.4)[order])
    start = side.start if side.out else side.cut - plan.over
    end = side.cut + plan.over if side.out else side.end
    return Campath("Saída" if side.out else "Entrada", KILLER, side.player, start, end, ticks[order], pos[order],
                   angles[order], fov[order], side.kills, linear, None if side.out else side.tick, slot, sid,
                   np.zeros(len(tau)), exit_tick=side.tick if side.out else None, killfeed=True)


def _sampled(clip, ticks):
    """(x, y, z, pitch, yaw, fov, inclinação) da câmera em cada tick, como o HLAE os calcula."""
    roll = np.zeros(len(clip.ticks)) if clip.roll is None else clip.roll
    rest = np.column_stack([clip.angles[:, 0], np.unwrap(clip.angles[:, 1], period=360), clip.fov, roll])
    return np.column_stack([clip.path(ticks), camera.spline(clip.ticks, rest, ticks)])


def _attach(side, ticks, moves, rush=(), free=24):
    """O lado inteiro num campath só: o trecho da transição (`moves`, como em `_sampled`) emendado no campath escolhido.

    `free`: em quantos ticks a câmera para de mirar no corpo que cai; ver BODY_SCRIPT.
    """
    base = side.base
    if base:
        own, pose = np.arange(base.start_tick, base.start_tick + len(side.pose), 1.0), side.pose
        if base.dense:  # já tem os cortes no lugar exato
            own = base.ticks
            pose = np.column_stack([base.pos, base.angles[:, 0], np.unwrap(base.angles[:, 1], period=360), base.fov, base.roll])
        # sem intervalo entre os dois trechos, para nenhum quadro cair no meio do corte
        ticks, keep = np.asarray(ticks, float), (ticks > side.tick) if side.out else (ticks < side.tick)
        ticks, moves = ticks[keep], moves[keep].copy()
        moves[:, 4] += 360 * np.round((pose[-1 if side.out else 0, 4] - moves[0 if side.out else -1, 4]) / 360)
        parts = [(own, pose), (ticks, moves)][::1 if side.out else -1]
        ticks, moves = np.concatenate([p[0] for p in parts]), np.concatenate([p[1] for p in parts])
    start = side.start if side.out else int(np.ceil(ticks[0]))
    end = int(ticks[-1]) if side.out else side.end
    made = Campath("Saída" if side.out else "Entrada", base.role if base else KILLER, side.player, start, end, ticks,
                   moves[:, :3], moves[:, 3:5], moves[:, 5], side.kills, True, None if side.out or base else side.tick,
                   side.demo.tracks[side.steamid].slot, side.steamid, moves[:, 6], dense=True, rush=tuple(rush),
                   exit_tick=side.tick if side.out and not base else None, killfeed=not base)
    if base:
        made.pov_tick, made.swap, made.eyes, made.body, made.note = base.pov_tick, base.swap, base.eyes, base.body, base.note
        made.exit_tick, made.cuts = base.exit_tick, base.cuts
        made.stops = base.stops and not side.out
        made.killfeed = bool(base.pov_tick)  # estes entram na visão do jogador antes da kill
        if side.out and base.body:
            made.body_free = side.tick + (free if free > 1 else 0), free
    return made


# ---- estilo GTA ------------------------------------------------------------
# medidos no vídeo de referência; segundos em cada altura e na corrida, contados a partir do jogador
TOP_OUT, TOP_IN = (0.6, 0.6, 1.1, 0.55), (1.2, 0.95, 0.5, 1.3)
TOP_HIGH = (200, 380, 720)   # alturas acima do chão
TOP_SPEED, TOP_TURN = 3600.0, 90.0  # na troca de mapa: velocidade para o lado e graus por segundo
TOP_CURVE = 2, 3             # como a corrida arranca na saída e freia na entrada; maior = mais no fim
TOP_OVER = 8                 # ticks de fusão de cada lado
JUMP = 0.14                  # segundos de cada salto de altura
DRIFT = 1.5                  # graus por segundo que a imagem gira nas paradas
DOWN = 89.0                  # inclinação da câmera
NOW = 0.02                   # ticks que um corte leva


def _run(s, times, power):
    """Quanto a corrida para o lado já andou, em segundos na velocidade cheia, a `s` segundos do jogador."""
    u = (s - sum(times[:3])) / times[3]
    return times[3] * np.where(u < 1, np.clip(u, 0, 1) ** (power + 1) / (power + 1), 1 / (power + 1) + u - 1)


def _levels(side, top):
    """(as três alturas, se dá para subir de cada uma à seguinte sem atravessar nada), em cima do jogador."""
    geo, body = side.geo, side.center(float(side.tick))
    head, floor = body + (0, 0, 25), body[2] - camera.CENTER
    at = lambda z: np.array([body[0], body[1], z])
    out = []
    for high in (*TOP_HIGH[:2], top):
        tries = np.arange(high, 129, -10) if high == TOP_HIGH[0] else [high]  # em lugar baixo, fica logo abaixo do teto
        z = next((floor + h for h in tries if not geo.crosses(head[None], at(floor + h)[None])[0]
                  and not geo.tight(at(floor + h)[None], 12)[0]), None)
        if z is None:  # há um teto em cima: vai para fora, acima dele
            for z in floor + np.arange(high, high + 900, 30):
                p = at(z)[None]
                if not geo.tight(p, 14)[0] and not geo.hides(p, p + (0, 0, 9000))[0] and not geo.hides(p, p - (0, 0, 90))[0]:
                    break
        out.append(float(z if not out else max(z, out[-1])))
    return out, [not geo.crosses(at(a)[None], at(b)[None])[0] for a, b in zip(out, out[1:])]


def _top_leg(side, high, clear, yaw, hand, times, power, follow=1.0):
    """A câmera vista de cima, do jogador até a troca: (ticks, posições como em `_sampled`, ticks dos saltos).

    `follow`: quanto ela acompanha o jogador andando.
    """
    way = 1 if side.out else -1
    last = round(sum(times) * TICKRATE) + TOP_OVER
    edges = [round(sum(times[:i + 1]) * TICKRATE) for i in range(2)]
    n = np.arange(last + 1.0)
    for edge, free in zip(edges, clear):
        if not free:  # atravessaria o teto: corta
            n = np.append(n, edge + NOW)
    n = np.unique(n)
    s = n / TICKRATE
    # acompanha o jogador no começo e larga dele antes de subir de vez
    seen, here = np.minimum(np.arange(last + 1.0), edges[1]), side.center(float(side.tick))
    walk = here + follow * (camera._smooth(side.center(side.tick + way * seen), 12) - here)
    flat = np.stack([np.interp(n, np.arange(last + 1.0), c) for c in walk.T], 1)[:, :2]
    z = np.full(len(n), high[0])
    for edge, free, a, b in zip(edges, clear, high, high[1:]):
        z += (b - a) * (_ease((s - edge / TICKRATE) / JUMP + 0.5) if free else n > edge)
    far = _run(s, times, power)
    turn = yaw + way * hand * TOP_TURN * far
    whole = sum(times)
    at_cut = np.radians(yaw + way * (hand * TOP_TURN * float(_run(np.array(whole), times, power)) + DRIFT * whole) + 90 * hand)
    move = np.stack([np.cos(at_cut), np.sin(at_cut)])
    pos = np.column_stack([flat + way * TOP_SPEED * far[:, None] * move, z + 8 * s])  # sobe devagar, para nunca parecer foto
    made = np.column_stack([pos, np.full(len(n), DOWN), turn + way * DRIFT * s, np.full(len(n), POV_FOV), 0 * n])
    rush = [side.tick + way * e for e, free in zip(edges, clear) if free]
    order = slice(None, None, way)
    return (side.tick + way * n)[order], made[order], rush


def _free_jumps(side, high, clear, times, power, follow):
    """`clear` conferido por onde a câmera passa de fato: andando com o jogador, um salto pode atravessar um arco."""
    ticks, made, _ = _top_leg(side, high, clear, 0.0, 1, times, power, follow)
    s, p, out = np.abs(ticks - side.tick) / TICKRATE, made[:, :3], []
    for i, free in enumerate(clear):
        near = p[np.abs(s - sum(times[:i + 1])) <= JUMP / 2 + 0.05]
        out.append(bool(free and not side.geo.crosses(near[:-1], near[1:]).any() and not side.geo.tight(near, 14).any()))
    return out


def _follow(side, high, clear, times, power):
    """Quanto acompanhar o jogador para ele não sumir atrás de um arco nem sair da imagem."""
    def cost(part):
        ticks, made, _ = _top_leg(side, high, clear, 0.0, 1, times, power, part)
        near = np.abs(ticks - side.tick) < sum(times[:2]) * TICKRATE
        pos, body = made[near, :3], side.center(ticks[near]) + (0, 0, 20)
        out = np.linalg.norm((pos - body)[:, :2], axis=1) > 0.6 * (pos - body)[:, 2]
        close = side.geo.hides(pos, pos - (0, 0, 80))  # algo colado na lente é pior do que perder o jogador de vista
        # parada numa altura, não pode entrar em nada; os saltos são conferidos em `_free_jumps`
        s = np.abs(ticks[near] - side.tick) / TICKRATE
        still = np.abs(s[:, None] - np.cumsum(times[:2])).min(1) > JUMP / 2 + 0.05
        inside = side.geo.tight(pos[still], 14) | side.geo.hides(pos[still], pos[still] - (0, 0, 80))
        through = (side.geo.crosses(pos[:-1], pos[1:]) & still[1:]).any()
        return (side.geo.hides(pos, body) | out).mean() + 4 * close.mean() + 4 * inside.mean() + 9 * through + 0.1 * (1 - part)
    return min((1.0, 0.5, 0.0), key=cost)


def _gta(sides):
    """Escolhe altura, lado da corrida e direção da imagem que não batem em prédios nem mostram o vazio fora do mapa."""
    plans, best = ((TOP_OUT, TOP_CURVE[0]), (TOP_IN, TOP_CURVE[1])), None
    if sides[1].tick < (sum(TOP_IN) + 0.5) * TICKRATE:
        raise ValueError("A kill está perto demais do começo da demo.")
    for extra in (0, 180, 380):
        levels = [_levels(s, TOP_HIGH[2] + extra) for s in sides]
        follows = [_follow(s, *level, *plan) for s, level, plan in zip(sides, levels, plans)]
        levels = [(high, _free_jumps(s, high, clear, *plan, follow))
                  for s, (high, clear), plan, follow in zip(sides, levels, plans, follows)]
        for hand in (1, -1):
            legs, total = [], extra / 300
            for side, (high, clear), plan, follow in zip(sides, levels, plans, follows):
                found = []
                for off in (0, 45, -45, 90, -90, 135, -135, 180):
                    leg = _top_leg(side, high, clear, float(side.yaw(float(side.tick))) + off, hand, *plan, follow)
                    p = leg[1][np.abs(leg[0] - side.tick) > sum(plan[0][:2]) * TICKRATE + 8, :3]
                    hit = side.geo.crosses(p[:-1], p[1:]).mean() > 0
                    void = 1 - side.geo.hides(p, p - (0, 0, 4000)).mean()
                    found.append((4 * hit + 3 * void + abs(off) / 180, len(found), leg))
                cost, _, leg = min(found)
                legs.append(leg)
                total += cost
            if best is None or total < best[0]:
                best = total, legs
    leave, enter = (_attach(side, *leg, free=1) for side, leg in zip(sides, best[1]))
    return Transition(GTA, leave, enter, TOP_OVER)


def _flight(first, second, look):
    """O Voo pelo mapa: um caminho só, dividido entre as duas demos no tick da troca."""
    sides = Side(first, True, flight=True, **look), Side(second, False, flight=True, **look)
    before, after, rows, cut, note = voo.fly(sides)
    leave, enter = slice(None, cut + voo.OVER + 1), slice(cut - voo.OVER, None)
    a, intro = sides[0], None
    if not a.base:  # a visão do jogador vai num trecho à parte, porque o voo volta no tempo
        intro = camera._pov_clip(a.demo, first.highlight, a.kills, [(a.start, a.tick)])[0]
        a.start = a.edge
    made = _attach(a, before[leave], rows[leave], free=24)
    if not a.base:
        made.exit_tick, made.killfeed = None, False
    return Transition(FLIGHT, made, _attach(sides[1], after[enter], rows[enter]), voo.OVER, intro, note)


@dataclass
class Transition:
    kind: str
    leave: Campath   # na primeira demo
    enter: Campath   # na segunda
    over: int        # ticks de fusão de cada lado da troca
    intro: Campath | None = None  # visão do jogador que vem antes de `leave`, gravada à parte
    note: str = ""   # aviso para mostrar junto

    @property
    def cuts(self):
        return self.leave.end_tick - self.over, self.enter.start_tick + self.over

    @property
    def seconds(self):
        return self.leave.seconds + self.enter.seconds - 2 * self.over / TICKRATE + (self.intro.seconds if self.intro else 0)


def _make(kind, sides, pairs, spots):
    plan = PLANS[kind]
    a, b = sides
    for s in sides:
        s.set_time(plan.time)
    for cost, i, j, turn_a, turn_b in pairs[:TRIES]:
        p, q = spots[0][i], spots[1][j]
        way = np.sign(turn_a + turn_b) or 1.0
        if kind in (SKY, GROUND):
            rate = 20.0
        else:
            rate = min({SPIN: 700.0, WALL: 240.0}[kind], 2.2 * max(20, min(abs(turn_a), abs(turn_b))) / plan.turn)
        steep = lambda s: s.move[2] / max(np.hypot(*s.move[:2]), 1e-6) * plan.speed
        climb = (steep(q) - steep(p)) / 2 if plan.speed else 0.0
        try:  # na saída o tempo do cálculo corre ao contrário, e as velocidades trocam de sinal
            leave = _leg(a, p, plan, turn_a, -way * rate, -climb)
            enter = _leg(b, q, plan, -turn_b, way * rate, climb)
        except ValueError:
            continue
        if not verify(a.geo, leave) and not verify(b.geo, enter):
            made = []
            for side, clip in ((a, leave), (b, enter)):
                if side.base:
                    ticks = np.arange(clip.start_tick, clip.end_tick + 1.0)
                    clip = _attach(side, ticks, _sampled(clip, ticks))
                else:
                    clip.swap, clip.eyes = swap_tick(side.demo, clip), eyes_of(side.demo, clip)
                made.append(clip)
            return Transition(kind, *made, plan.over)
    return None


def build(first, second, kind=AUTO, **look):
    """`first` e `second` são `Pick`: o que termina e o que começa. `look` são as opções gerais dos campaths; ver Side."""
    if kind == FLIGHT:
        return _flight(first, second, look)
    made = None
    if kind != GTA:
        try:
            made = _through(first, second, kind, look)
        except ValueError:
            if kind != AUTO:
                raise
    made = made or _gta((Side(first, True, True, **look), Side(second, False, True, **look)))
    leave = made.leave
    if leave.exit_tick:
        # só dá para tirar os clarões do clipe inteiro: tira se algum aparecer no campath
        leave.no_flash = any(a <= leave.end_tick and b > leave.exit_tick
                             for a, b in first.demo.blinds.get(leave.steamid, ()))
    return made


def _through(first, second, kind, look):
    """As transições em que a câmera voa até o ponto de troca."""
    sides, ranked = (Side(first, True, **look), Side(second, False, **look)), []
    try:
        for s in sides:
            s.explore()
    except ValueError:
        raise ValueError("Não há caminho livre entre a câmera escolhida e o resto do mapa. Tente a GTA ou outra câmera.") from None
    for k in (WALL, SPIN, SKY) if kind == AUTO else (kind,):
        for s in sides:
            s.set_time(PLANS[k].time)
        spots = [FIND[k](s, PLANS[k]) for s in sides]
        pairs = []
        for i, p in enumerate(spots[0]):
            for j, q in enumerate(spots[1]):
                match = _pair(k, PLANS[k], p, q)
                if match:
                    pairs.append((match[0], i, j, *match[1:]))
        if pairs:
            pairs.sort()
            ranked.append((pairs[0][0] + PLANS[k].bias, k, pairs, spots))
    for _, k, pairs, spots in sorted(ranked, key=lambda r: r[0]):
        made = _make(k, sides, pairs, spots)
        if made:
            return made
    raise ValueError({
        WALL: "Não há parede adequada perto das duas jogadas. Tente a GTA ou a Automática.",
        GROUND: "Não há chão livre perto de uma das jogadas. Tente a GTA ou a Automática.",
        SKY: "Uma das jogadas não tem céu aberto por perto. Tente a GTA ou a Automática.",
    }.get(kind, "Não há espaço livre para a câmera perto de uma das jogadas. Tente a GTA ou escolha outra."))
