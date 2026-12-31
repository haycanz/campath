"""Transição "Voo pelo mapa": um campath só, que sai de uma jogada e chega a outra no mesmo mapa.

O mapa é o mesmo nos dois lados, então a câmera faz um único caminho e cada demo (ou round) grava a sua parte dele. Na
troca as duas estão no mesmo ponto, com a mesma direção e o mesmo FOV: as paredes coincidem e só os jogadores mudam.

O ritmo foi medido no vídeo de referência (youtu.be/UjTeByMtx4Q, de 1:41 a 1:48): corte do POV para o jogador, de frente e com a imagem inclinada,
mostrando a kill de novo enquanto a câmera recua; subida por cima das paredes; uma pausa vendo o mapa do alto; a arrancada
em que o round troca; e a chegada, freando, no outro jogador, de onde corta para a visão dele.
"""
import numpy as np

import camera
from camera import _aim, _ease, _smooth, _wrap, smoke_cover
from demo import TICKRATE

TIME = 6.45      # segundos do voo, para um caminho de `USUAL` unidades; muda pouco com a distância
USUAL = 2600.0
# velocidade da câmera ao longo do voo: (parte do tempo, velocidade relativa)
PACE = np.array([(0.00, .10), (0.20, .13), (0.30, .55), (0.38, 1.0), (0.45, .85), (0.52, .28), (0.62, .22),
                 (0.68, .65), (0.73, 1.2), (0.79, .95), (0.85, .35), (0.91, .10), (1.00, .04)])
SWITCH = 0.73    # parte do tempo em que o round troca: o ponto mais rápido
OVER = 5         # ticks de fusão de cada lado da troca
REPLAY = 0.9     # segundos antes da última kill em que o voo começa: ela aparece de novo, de fora
CALM = 0.5       # segundos entre o corte para a visão do segundo jogador e o primeiro tiro dele
OPEN, LAND = 0.21, 0.83   # partes do tempo em que a câmera larga o primeiro jogador e já mira no segundo
LEAN = 14.0      # graus de inclinação no começo; na chegada é a metade, para o outro lado
BANK = 0.05      # quanto a imagem inclina nas curvas, por grau por segundo
FOVS = 52.0, 78.0, 48.0   # no primeiro jogador, no alto e no segundo
DOWN = 30.0      # inclinação para baixo quando a câmera está no alto
NEAR = 125       # distância até o jogador, no começo e na chegada
RUNWAYS = 210, 140, 80, 30  # quanto a câmera recua em linha reta antes de subir (e se aproxima antes de chegar)
CELL = 40        # tamanho da grade em que o caminho é procurado
# (quanto a grade passa das jogadas para os lados, para baixo e para cima; acima de quantos pontos ela fica mais larga).
# A segunda só é usada se não houver saída por perto, como dentro de um prédio
BOXES = (450, 40, 620, 420_000), (1700, 500, 620, 1_100_000)
SHORT = 1500.0   # jogadas mais próximas que isso, pelo caminho da câmera: ela dá a volta por um ponto no alto
HIGH = 230, 480  # alturas acima do chão ou do telhado entre as quais a câmera prefere voar
ROOM = 9         # folga entre a câmera e as paredes
KEY, SOFT = 6, 0.0001   # ticks entre os pontos do alisamento no tempo e o quanto eles ficam presos ao caminho
SPIN = 150.0     # graus por segundo que a câmera pode girar
TIGHT = "Lugar muito apertado: a câmera pode dar um tranco ou perder o jogador de vista. Assista antes de gravar."
GOOD = 0.12      # com uma nota (ver _flaws) menor que esta, não procura outro caminho
WORTH = 700.0    # unidades de caminho que valem um ponto de custo do enquadramento
WAYS = np.array([(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if (x, y, z) > (0, 0, 0)])


class Both:
    """As paredes das duas demos: uma porta aberta numa pode estar fechada na outra."""

    def __init__(self, *geos):
        self.geos = list({id(g): g for g in geos}.values())

    def _any(self, name, *args):
        out = getattr(self.geos[0], name)(*args)
        for g in self.geos[1:]:
            out = out | getattr(g, name)(*args)
        return out

    def crosses(self, a, b):
        return self._any("crosses", a, b)

    def hides(self, a, b):
        return self._any("hides", a, b)

    def tight(self, p, radius):
        return self._any("tight", p, radius)

    def ground(self, p, reach=4000.0):
        """Distância até o que há embaixo de cada ponto; NaN se não há nada."""
        return p[:, 2] - self.geos[0].touch(p, np.tile((0.0, 0.0, -1.0), (len(p), 1)), reach)[0][:, 2]


def _progress(n, whole, still):
    """Parte do caminho percorrida no tick `n` de `whole`. `still`: em que pontas a câmera parte ou chega parada."""
    fine = np.arange(whole + 1.0)
    speed = _smooth(np.interp(fine / whole, *PACE.T), 0.03 * whole)
    speed *= (_ease(fine / whole / 0.12) if still[0] else 1) * (_ease((1 - fine / whole) / 0.12) if still[1] else 1)
    way = np.append(0, np.cumsum((speed[1:] + speed[:-1]) / 2))
    return np.interp(n, fine, way / way[-1])


def _shots(side, geo, whole):
    """Lugares de onde filmar o jogador: (custo, [perto dele, fim do trecho em linha reta]), do melhor ao pior."""
    if side.base:
        return [(0.0, np.asarray(side.mine, float)[None])]
    near, span = float(side.edge), int((OPEN if side.out else 1 - LAND) * whole)
    when = near + (1 if side.out else -1) * np.linspace(0, span, 9)
    body, here = side.center(when), side.center(near)
    heading, wanted = float(side.yaw(near)), 35 if side.out else 140  # de frente na saída, por trás do ombro na chegada
    fog = [s for a, b, s in side.demo.smokes if a <= when.max() and b >= when.min()]
    moved = np.linspace(0, 1, len(when)) ** 1.3
    out = []
    for turn in range(-180, 180, 15):
        for rise in (4, 16, 30, 48):
            a, up = np.radians(heading + turn), np.radians(rise)
            way = np.array([np.cos(a) * np.cos(up), np.sin(a) * np.cos(up), np.sin(up)])
            for near_by in (NEAR, 0.7 * NEAR):
                close = here + (0, 0, 8) + near_by * way
                if geo.crosses(here[None], close[None])[0] or geo.tight(close[None], ROOM)[0]:
                    continue
                for run in RUNWAYS:
                    # a linha reta sobe um pouco, para a câmera já sair por cima
                    far = close + run * way * (1, 1, 1) + (0, 0, 0.2 * run)
                    line = close + np.linspace(0, 1, 9)[:, None] * (far - close)
                    if geo.crosses(close[None], far[None])[0] or geo.tight(line, ROOM).any():
                        continue
                    pos = close + moved[:, None] * (far - close)
                    gap = np.linalg.norm(pos - body, axis=1)
                    d = body - pos
                    look = np.unwrap(np.arctan2(d[:, 1], d[:, 0]))  # se ele passa colado, a câmera teria de rodopiar
                    spin = np.degrees(np.abs(np.diff(look)).max()) * (len(when) - 1) * TICKRATE / span
                    cost = 7 * geo.hides(pos, body + (0, 0, 15)).mean() + 3 * (gap < 60).mean() + 2 * (gap > 520).mean()
                    cost += max(0.0, spin - 70) / 40
                    cost += abs(abs(turn) - wanted) / 70 + rise / 60 + (RUNWAYS[0] - run) / 200 + (near_by < NEAR) * 0.3
                    cost += 0.5 * smoke_cover(pos, body, fog).mean()
                    out.append((float(cost), np.stack([close, far])))
                    break
    if not out:
        raise ValueError("Não há espaço livre em volta de um dos jogadores para o voo.")
    return sorted(out, key=lambda o: o[0])[:40]


class Grid:
    """O ar do mapa em volta das duas jogadas, para achar por onde a câmera passa."""

    def __init__(self, geo, points, wide, below, above, cells):
        low, high = points.min(0) - (wide, wide, below), points.max(0) + (wide, wide, above)
        self.cell = max(CELL, float(np.prod(high - low) / cells) ** (1 / 3))
        self.shape = tuple(np.ceil((high - low) / self.cell).astype(int) + 1)
        self.geo, self.low = geo, low
        p = low + self.cell * np.stack(np.meshgrid(*map(np.arange, self.shape), indexing="ij"), -1)
        self.nodes, flat = p, p.reshape(-1, 3)
        ground = geo.ground(flat)
        covered = geo.hides(flat, flat + (0, 0, 9000))
        cost = 1 + 1.5 * covered + 1.0 * np.clip(1 - ground / HIGH[0], 0, 1) + 0.8 * np.clip((ground - HIGH[1]) / 300, 0, 1)
        cost[np.isnan(ground)] = 5  # fora do mapa
        self.open = (~covered & (ground > HIGH[0]) & (ground < HIGH[1] + 100)).reshape(self.shape)
        cost, self.shut, rub = cost.reshape(self.shape), [], np.zeros(self.shape)
        for way in WAYS:
            here, there = self._pair(way)
            shut = geo.crosses(p[here], p[there])
            self.shut.append(shut)
            rub[here] += shut
            rub[there] += shut
        self.cost = cost + 1.5 * (rub > 0)

    def _pair(self, way):
        """Os pontos que têm vizinho na direção `way`, e esses vizinhos."""
        cut = [(slice(None, -1), slice(1, None)) if w > 0 else (slice(1, None), slice(None, -1)) if w < 0 else (slice(None),) * 2
               for w in way]
        return tuple(c[0] for c in cut), tuple(c[1] for c in cut)

    def around(self, p, reach=2):
        """Pontos da grade que se alcançam em linha reta a partir de `p`."""
        at = np.round((p - self.low) / self.cell).astype(int)
        box = [np.arange(max(0, a - reach), min(n, a + reach + 1)) for a, n in zip(at, self.shape)]
        index = np.stack(np.meshgrid(*box, indexing="ij"), -1).reshape(-1, 3)
        return index[~self.geo.crosses(np.asarray(p, float)[None], self.nodes[tuple(index.T)])]

    def spread(self, goals):
        """Custo de chegar de cada ponto ao melhor destino. `goals` são pares (custo, lugar)."""
        far = np.full(self.shape, np.inf)
        for cost, p in goals:
            index = tuple(self.around(p).T)
            far[index] = np.minimum(far[index], WORTH * cost + 1.5 * np.linalg.norm(self.nodes[index] - p, axis=1))
        if not hasattr(self, "steps"):
            self.steps = list(self._steps())
        while True:
            before = far.copy()
            for here, there, step in self.steps:
                np.minimum(far[here], far[there] + step, out=far[here])
                np.minimum(far[there], far[here] + step, out=far[there])
            if np.array_equal(before, far):
                return far

    def _steps(self):
        for way, shut in zip(WAYS, self.shut):
            here, there = self._pair(way)
            step = self.cell * np.linalg.norm(way) * (self.cost[here] + self.cost[there]) / 2
            step[shut] = np.inf
            yield here, there, step

    def path(self, start, far):
        """Desce por `far` a partir do ponto `start` da grade até um destino."""
        line, at = [start], start
        for _ in range(sum(self.shape) * 6):
            best = None
            for way, (here, there, step) in zip(WAYS, self.steps):
                for sign in (1, -1):
                    to = tuple(np.add(at, sign * way))
                    if min(to) < 0 or any(t >= n for t, n in zip(to, self.shape)):
                        continue
                    a = at if sign > 0 else to  # o ponto de onde `way` sai
                    value = far[to] + step[tuple(x - (w < 0) for x, w in zip(a, way))]
                    if best is None or value < best[0]:
                        best = value, to
            if best is None or best[0] > far[at] + 1e-6 * max(1, far[at]) or not np.isfinite(best[0]):
                break  # chegou ao lado de um destino
            at = best[1]
            line.append(at)
        return self.nodes[tuple(np.array(line).T)]


def _resample(line, step):
    length = np.append(0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1)))
    s = np.linspace(0, length[-1], max(8, round(length[-1] / step) + 1))
    return np.stack([np.interp(s, length, c) for c in line.T], 1)


def _relaxed(geo, line):
    for step in (10, 5, 2):  # pontos afastados podem cortar um canto
        p = _resample(line, step)
        if not geo.crosses(p[:-1], p[1:]).any():
            break
    return _elastic(geo, p, [size / step for size in (160, 160, 120, 120, 80, 80, 80, 60, 60, 60, 40, 40, 40, 40)])


def _elastic(geo, p, sigmas, room=ROOM):
    """Alisa a linha como um elástico, o quanto dá em cada trecho, sem encostar nas paredes. As pontas não saem do lugar."""
    for sigma in sigmas:
        # o espelho em volta das pontas as mantém no lugar e na direção certa
        pad = min(len(p) - 1, int(3 * sigma) + 1)
        wide = np.concatenate([2 * p[0] - p[pad:0:-1], p, 2 * p[-1] - p[-2:-pad - 2:-1]])
        goal = _smooth(wide, sigma)[pad:pad + len(p)]
        goal[0], goal[-1] = p[0], p[-1]
        part, narrow = np.ones(len(p)), geo.tight(p, room)
        for _ in range(10):
            # a força muda aos poucos de um ponto para o outro; de repente, faria um canto
            low = np.lib.stride_tricks.sliding_window_view(np.pad(part, 13, mode="edge"), 27).min(1)
            q = p + _smooth(low, 4)[:, None] * (goal - p)
            bad = geo.tight(q, room) & ~narrow
            cross = geo.crosses(q[:-1], q[1:])
            bad[1:] |= cross
            bad[:-1] |= cross
            if not bad.any():
                p = q
                break
            part[bad] = np.where(part[bad] < 0.1, 0, part[bad] / 2)
    return p


def _angles(side, pos, ticks, whole):
    """(pitch, yaw) para o jogador desse lado; num campath, a direção em que ele termina ou começa."""
    if side.base:
        return side.tilt(ticks), side.yaw(ticks)
    pitch, yaw = _aim(side.center(np.clip(ticks, side.edge - 1.5 * whole, side.edge + 1.5 * whole)) + (0, 0, 10) - pos)
    return pitch, np.unwrap(yaw, period=360)


def _camera(sides, geo, line, whole):
    """O voo inteiro, um ponto por tick: posição, pitch, yaw, FOV e inclinação."""
    a, b = sides
    n = np.arange(whole + 1.0)
    u = n / whole
    length = np.append(0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1)))
    way = _progress(n, whole, (a.base, b.base)) * length[-1]
    pos = np.stack([np.interp(way, length, c) for c in line.T], 1)
    # agora no tempo: a câmera não dá trancos nem nas curvas rápidas. O alvo é ela mesma: aqui só importam as paredes
    keys = np.linspace(0, whole, round(whole / KEY) + 1)
    at = lambda t: np.stack([np.interp(t, n, c) for c in pos.T], 1)
    fit, keys, linear = camera._smooth_path(geo, keys, at(keys), at, False, SOFT, (5 if a.base else 1, 5 if b.base else 1))
    if linear:  # passagem estreita: arredonda os cantos passando um pouco mais perto das paredes
        pos = _elastic(geo, _elastic(geo, pos, (9, 7, 5)), (7, 6, 5, 5, 4, 4, 3, 3), 0.4 * ROOM)
    else:
        pos = camera.spline(keys, fit, n)
    when = a.edge + n, b.edge - whole + n
    for side, t, part in ((a, when[0], 1 - _ease(u / 0.3)), (b, when[1], _ease((u - 0.7) / 0.3))):
        if side.base:  # sai (ou chega) no embalo do campath
            moved = pos + part[:, None] * (side.eye(t) - side.mine)
            if not geo.crosses(moved[:-1], moved[1:]).any():
                pos = moved
    (pitch_a, yaw_a), (pitch_b, yaw_b) = _angles(a, pos, when[0], whole), _angles(b, pos, when[1], whole)
    # perto de cada um segue o alvo; no meio gira de uma direção para a outra, sempre pelo lado mais curto
    leave, land = int(OPEN * whole), int(LAND * whole)
    freeze = lambda x, i, after: np.where(n > i, x[i], x) if after else np.where(n < i, x[i], x)
    # o alvo já ficou para trás: a direção para ele deixa de contar aos poucos, antes de a câmera passar por cima
    yaw_a, pitch_a = freeze(yaw_a, leave, True), freeze(pitch_a, leave, True)
    yaw_b, pitch_b = freeze(yaw_b, land, False), freeze(pitch_b, land, False)
    yaw_b = yaw_b + yaw_a[leave] + _wrap(yaw_b[land] - yaw_a[leave]) - yaw_b[land]
    turn = _ease((n - 0.8 * leave) / (land + 0.04 * whole - 0.8 * leave))
    yaw = yaw_a + turn * (yaw_b - yaw_a)
    high = _ease((u - OPEN) / 0.2) * (1 - _ease((u - 0.68) / 0.19))
    pitch = pitch_a + turn * (pitch_b - pitch_a)
    pitch = pitch + high * (DOWN - pitch)
    yaw, pitch = _smooth(yaw, 7), np.clip(_smooth(pitch, 7), -80, 80)
    for soft in (9, 12, 16, 20, 26, 32):  # onde o jogador passa colado na câmera, ele sai do centro em vez de a imagem rodopiar
        fast = np.abs(np.gradient(yaw)) * TICKRATE > SPIN
        if not fast.any():
            break
        part = np.minimum(1, 2 * _smooth(np.convolve(fast, np.ones(2 * soft + 1), "same") > 0, soft / 2))
        yaw = yaw + part * (_smooth(yaw, soft) - yaw)
    fov = [side.fov if side.base else wide for side, wide in ((a, FOVS[0]), (b, FOVS[2]))]
    up, down = _ease((u - 0.12) / 0.28), _ease((u - 0.70) / 0.25)
    fovs = fov[0] + up * (FOVS[1] - fov[0]) + down * (fov[1] - FOVS[1])
    # inclina para o lado da curva, como um avião
    rate = np.gradient(yaw) * TICKRATE
    hand = 1.0 if yaw[-1] < yaw[0] else -1.0
    lean = [side.roll if side.base else amount for side, amount in ((a, hand * LEAN), (b, -hand * LEAN / 2))]
    roll = lean[0] * (1 - _ease((u - 0.15) / 0.3)) + lean[1] * _ease((u - 0.72) / 0.2)
    edge = _ease(u / 0.2) * _ease((1 - u) / 0.12)
    roll = roll + edge * np.clip(_smooth(-BANK * rate, 14), -10, 10)
    if a.base or b.base:  # nas pontas, exatamente o quadro do campath
        for side, t, part in ((a, when[0], 1 - _ease(u / 0.1)), (b, when[1], _ease((u - 0.9) / 0.1))):
            if side.base:
                pitch = pitch + part * (side.tilt(t) - pitch)
                yaw = yaw + part * _wrap(side.yaw(t) - yaw)
    return when, np.column_stack([pos, pitch, yaw, fovs, roll])


def fly(sides):
    """O melhor voo entre os dois lados: (ticks da primeira demo, ticks da segunda, câmera em cada um, tick da troca, aviso)."""
    a, b = sides
    if a.demo.map != b.demo.map:
        raise ValueError("O Voo pelo mapa precisa de duas jogadas no mesmo mapa. Troque uma delas ou use outra transição.")
    geo = Both(a.geo, b.geo)
    whole = int(TIME * TICKRATE)
    if b.edge < 2 * whole:
        raise ValueError("A kill está perto demais do começo da demo.")
    shots = [_shots(s, geo, whole) for s in sides]
    for box in BOXES:
        grid, best = Grid(geo, np.concatenate([shot for found in shots for _, shot in found]), *box), None
        for k, line in enumerate(_lines(geo, grid, shots)):
            size = np.linalg.norm(np.diff(line, axis=0), axis=1).sum()
            whole = round(TIME * TICKRATE * float(np.clip((size / USUAL) ** 0.3, 0.85, 1.3)))
            when, rows = _camera(sides, geo, line, whole)
            if not geo.crosses(rows[:-1, :3], rows[1:, :3]).any():
                cost = _flaws(sides, geo, when, rows) + 0.05 * k
                if best is None or cost < best[0]:
                    best = cost, (*when, rows, round(SWITCH * whole), TIGHT if cost > 1 else "")
                if cost < GOOD:
                    break
        if best:
            return best[1]
    raise ValueError("Não há caminho livre entre as duas jogadas para a câmera. Tente outra câmera ou outra transição.")


def _rays(pitch, yaw, fov):
    """Direções espalhadas pela imagem."""
    y, p, half = np.radians(yaw), np.radians(pitch), np.tan(np.radians(fov / 2))
    ahead = np.array([np.cos(p) * np.cos(y), np.cos(p) * np.sin(y), -np.sin(p)])
    right = np.array([np.sin(y), -np.cos(y), 0.0])
    a, b = np.meshgrid(np.linspace(-1, 1, 7) * half * 4 / 3, np.linspace(-1, 1, 5) * half * 0.75)
    d = ahead + a.reshape(-1, 1) * right + b.reshape(-1, 1) * np.cross(right, ahead)
    return d / np.linalg.norm(d, axis=1)[:, None]


def _flaws(sides, geo, when, rows):
    """Nota do voo pronto, 0 = perfeito: jogador tapado ou fora do centro nas pontas, trancos e paredes coladas na lente."""
    whole, cost = len(rows) - 1, 0.0
    for side, t, part in zip(sides, when, (slice(0, int(0.2 * whole)), slice(int(0.84 * whole), None))):
        if side.base:
            continue
        pos, body = rows[part, :3], side.center(t[part]) + (0, 0, 15)
        pitch, yaw = _aim(body - pos)
        off = np.hypot(pitch - rows[part, 3], _wrap(yaw - rows[part, 4]))
        cost += 2 * geo.hides(pos, body).mean() + 1.5 * (off > 0.4 * rows[part, 5]).mean()
        cost += (np.linalg.norm(body - pos, axis=1) < 45).mean()
    jolt = np.linalg.norm(np.diff(rows[:, :3], 2, axis=0), axis=1).max() * TICKRATE  # quanto a velocidade muda num tick
    # na pausa do alto, um telhado colado na câmera não pode encher a imagem
    slow = rows[int(0.48 * whole):int(0.68 * whole):6]
    near = [geo.hides(x[None, :3], x[:3] + 260 * _rays(*x[3:6])).mean() for x in slow]
    cost += 0.6 * max(0.0, float(np.mean(near)) - 0.15)
    return cost + max(0.0, jolt - 40) / 100 + 2 * geo.tight(rows[:, :3], 5).mean()


def _lines(geo, grid, shots):
    """Caminhos de um jogador ao outro, do mais ao menos provável de ficar bom."""
    left = shots[1]
    for _ in range(4):
        far, starts = grid.spread([(cost, shot[-1]) for cost, shot in left]), []
        for cost, shot in shots[0]:
            index = grid.around(shot[-1])
            if len(index):
                total = far[tuple(index.T)] + 1.5 * np.linalg.norm(grid.nodes[tuple(index.T)] - shot[-1], axis=1)
                k = int(total.argmin())
                if np.isfinite(total[k]):
                    starts.append((WORTH * cost + total[k], len(starts), shot, tuple(int(i) for i in index[k])))
        starts.sort()
        if not starts:
            return
        # o melhor começo e outro que saia para um lado diferente
        first = starts[0][2]
        other = next((s for s in starts if np.linalg.norm(s[2][0] - first[0]) > 0.7 * NEAR), None)
        used = None
        for _, _, shot, start in filter(None, (starts[0], other)):
            middle = grid.path(start, far)
            ways = [middle]
            if np.linalg.norm(np.diff(middle, axis=0), axis=1).sum() < SHORT:
                up = _detour(grid, shot, middle, far)
                ways = [up, middle] if up is not None else ways
            for way in ways:
                ends = [(WORTH * cost + 1.5 * np.linalg.norm(way[-1] - s[-1]), i) for i, (cost, s) in enumerate(left)
                        if not geo.crosses(way[-1][None], s[-1][None])[0]]
                if ends:
                    end = left[min(ends)[1]][1]
                    used = end if used is None else used
                    yield _relaxed(geo, np.concatenate([shot, way, end[::-1]]))
        # da próxima vez, chega por outro lado
        left = [] if used is None else [(c, s) for c, s in left if np.linalg.norm(s[0] - used[0]) > 0.6 * NEAR]
        if not left:
            return


def _detour(grid, shot, middle, far):
    """Jogadas vizinhas: sobe até um ponto aberto e desce na outra, para a câmera mostrar o lugar do alto. None se não há céu."""
    back = grid.spread([(0.0, shot[-1])])
    p, ends = grid.nodes, (middle[0], middle[-1])
    flat = [np.linalg.norm(p[..., :2] - e[:2], axis=-1) for e in ends]
    ok = grid.open & np.isfinite(back) & np.isfinite(far) & (np.minimum(*flat) > 220)
    if not ok.any():
        return None
    a, b = back, far - far[ok].min()
    # as duas metades com o tamanho certo, e parecidas
    cost = np.where(ok, np.abs(a - SHORT / 2) + np.abs(b - b[ok].min() - SHORT / 2) + 0.3 * np.abs(flat[0] - flat[1]), np.inf)
    top = tuple(int(i) for i in np.unravel_index(cost.argmin(), cost.shape))
    return np.concatenate([grid.path(top, back)[::-1], grid.path(top, far)[1:]])
