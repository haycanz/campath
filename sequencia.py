"""Estilo Sequência: a câmera dá uma volta no jogador, entra nos olhos dele e, depois da kill, mostra a vítima caindo.

Tudo em velocidade constante, sem câmera lenta, arrancadas nem borrão: quem edita o vídeo escolhe o ritmo. O jogador fica no
centro da imagem do começo até os olhos, e a vítima, da kill até o fim.

A câmera fica na ponta de um braço que sai do jogador. Perto de uma parede o braço encurta, então ela nunca a atravessa nem
perde o jogador de vista, e a volta não precisa de cortes. O único corte é o da visão do jogador para a vítima.
"""
from dataclasses import replace

import numpy as np

import camera
from ajustes import Tweak
from camera import CENTER, POV_FOV, POV_LEAD, Campath, _aim, _body, _body_fall, _ease, _smooth, _wrap, smoke_cover
from demo import TICKRATE

LAP = 4.6       # segundos da volta, até os olhos
PLUNGE = 1.0    # quanto disso ela leva do ombro até os olhos
# a volta: parte do tempo, ângulo (0 = na frente dele, 180 = atrás), distância e graus acima dele
PATH = np.array([(0.00, 15, 150, 4),    # de frente
                 (0.28, 48, 125, 46),   # do alto
                 (0.56, 82, 66, 6),     # rosto
                 (0.80, 135, 82, 9),    # ombro
                 (1.00, 172, 80, 12)])  # atrás da cabeça, de onde entra nos olhos
SOFT = 0.3      # segundos em que uma parte da volta se mistura com a outra
FOCUS = 18      # altura do alvo em relação ao meio do corpo: entre o peito e o rosto
FOV = 80.0
AFTER = 6       # ticks entre a última kill e a saída dos olhos
FALL = 2.2      # segundos mostrados depois da última kill
DRIFT = 26      # quanto a câmera se afasta da vítima nesse tempo
ROOM = 8        # folga entre a câmera e as paredes
NEAR = 28       # menor braço aceito
NOW = 0.02      # ticks que um corte leva


def _turned(way, degrees):
    a = np.radians(degrees)
    return np.array([way[0] * np.cos(a) - way[1] * np.sin(a), way[0] * np.sin(a) + way[1] * np.cos(a), 0.0])


def _reach(geo, goal, way, far):
    """Até onde o braço chega em cada instante sem encostar em nada."""
    part = np.linspace(0.2, 1, 17)
    tips = goal[:, None] + (part * far[:, None])[..., None] * way[:, None]
    bad = geo.crosses(goal[:, None], tips) | geo.tight(tips, ROOM)
    first = np.where(bad.any(1), bad.argmax(1), len(part))
    return np.where(first > 0, part[np.maximum(first - 1, 0)], 0) * far


def _lap(demo, geo, steamid, start, pov_tick):
    """Do começo até os olhos: (ticks, posições e ângulos como em transicao._sampled, função do alvo)."""
    eye, center, yaw, tilt = _body(demo, steamid, start, pov_tick, 2)
    t = np.arange(start, pov_tick + 0.5, 1.0)
    # a direção dele, bem suavizada: a câmera não copia cada mexida da mira, mas termina atrás de onde ele vai atirar
    wide = np.arange(start - TICKRATE, pov_tick + TICKRATE + 1, 4.0)
    heading = np.interp(t, wide, _smooth(yaw(wide), 18))
    heading += _ease((t - pov_tick) / (2.5 * TICKRATE) + 1) * _wrap(float(yaw(float(pov_tick))) - heading[-1])
    goal = center(t) + (0, 0, FOCUS)
    # as pontas seguem no mesmo ritmo, para a câmera já começar andando
    u, keys = (t - start) / (pov_tick - start), np.vstack([2 * PATH[0] - PATH[1], PATH, 2 * PATH[-1] - PATH[-2]])
    more = np.concatenate([u - u[-1] - u[1], u, u + u[-1] + u[1]])
    blend = lambda k: _smooth(np.interp(more, keys[:, 0], keys[:, k]), SOFT * TICKRATE)[len(u):2 * len(u)]
    turn, far, lift = (blend(k) for k in (1, 2, 3))
    fog = [s for a, b, s in demo.smokes if a <= pov_tick and b >= start]
    few, window = slice(None, None, 3), 7  # confere 1 a cada 3 ticks
    best = None
    tries = [(3 * (1 - lap) + 0.8 * (1 - high) + (turn[-1] - last) / 35 + tie, side, lap, high, last)
             for tie, side in ((0, 1), (0.001, -1))
             for lap in (1.0, 0.75, 0.5, 0.25, 0.0)       # sem espaço para a volta toda, começa mais perto do fim dela
             for high in (1.0, 0.5, 0.0)
             for last in (turn[-1], 140.0, 105.0, 70.0)]  # com parede nas costas dele, entra pelo lado
    for extra, side, lap, high, last in sorted(tries):
        if best and extra >= best[0]:  # daqui em diante nenhuma seria melhor
            break
        around = np.radians(heading + side * (last - lap * (last - turn[0]) * (turn[-1] - turn) / (turn[-1] - turn[0])))
        up = np.radians(8 + high * (lift - 8))
        way = np.stack([np.cos(around) * np.cos(up), np.sin(around) * np.cos(up), np.sin(up)], 1)
        free = _reach(geo, goal[few], way[few], far[few])
        # encurta antes de chegar à parede e volta depois dela, aos poucos
        pad = np.pad(free, window, mode="edge")
        low = np.lib.stride_tricks.sliding_window_view(pad, 2 * window + 1).min(1)
        arm = np.interp(t, t[few], _smooth(low, window / 3))
        if arm.min() < NEAR:
            continue
        # do ombro até os olhos: o braço vai a zero sem parar de girar
        x = np.clip((t - pov_tick) / (PLUNGE * TICKRATE) + 1, 0, 1)
        pos = eye(t) + ((1 - x * x) ** 1.15)[:, None] * (goal + arm[:, None] * way - eye(t))
        if geo.crosses(pos[:-1], pos[1:]).any():
            continue
        cost = extra + 4 * (1 - arm / far).mean()
        cost += smoke_cover(pos[::12], goal[::12], fog).mean() if fog else 0
        if best is None or cost < best[0]:
            best = cost, pos, x, lap
    if best is None:
        raise ValueError("Não há espaço livre em volta do jogador para a sequência.")
    _, pos, x, lap = best
    pitch, look = _aim(goal - pos)
    s = _ease(x / 0.72)  # a direção chega antes da posição, para as mãos aparecerem já no lugar
    look, pitch = look + s * _wrap(yaw(t) - look), pitch + s * (tilt(t) - pitch)
    look = np.unwrap(look, period=360)
    return t, np.column_stack([pos, pitch, look, FOV + s * (POV_FOV - FOV), 0 * t]), center, lap


def _ending(demo, geo, kill, out, end):
    """A vítima caindo, sempre no centro: (ticks, posições e ângulos, função do corpo)."""
    center = _body(demo, kill.victim_id, out - 2 * TICKRATE, kill.tick, 1)[1]
    dense = np.arange(kill.tick - TICKRATE, end + TICKRATE + 1, 4.0)
    fall = _body_fall(demo, geo, kill.victim_id, dense)
    if fall is None:
        raise ValueError("A demo não mostra a queda da vítima.")
    path = center(np.minimum(dense, kill.tick)) + fall[1]
    follow = lambda t: np.stack([np.interp(t, dense, c) for c in path.T], -1)
    t = np.append(out + NOW, np.arange(out + 1.0, end + 0.5, 1.0))
    body, here = follow(t), follow(float(kill.tick + 12))
    away = np.subtract(kill.victim_pos, kill.attacker_pos) * (1, 1, 0)
    away = away / np.linalg.norm(away) if np.linalg.norm(away) > 1 else np.array([1.0, 0, 0])
    floor, whole = follow(float(kill.tick))[2] - CENTER, (t - out) / (end - out)
    smokes, best = [s for a, b, s in demo.smokes if a <= end and b >= out], None
    for angle in (20, -20, 45, -45, 75, -75, 110, -110, 150, -150):
        for far in (135, 110, 85):
            for high in (26, 40, 58):
                spot = here * (1, 1, 0) + far * _turned(away, angle) + (0, 0, floor + high)
                back = (spot - here) * (1, 1, 0) / far
                pos = spot + (DRIFT * whole)[:, None] * back
                if geo.crosses(here, spot) or geo.crosses(pos[0], pos[-1]) or geo.tight(pos[::8], ROOM).any():
                    continue
                cost = 12 * geo.hides(pos, body).mean() + abs(angle) / 60 + (135 - far) / 60 + abs(high - 26) / 60
                cost += smoke_cover(pos[-1:], body[-1:], smokes)[0]
                if best is None or cost < best[0]:
                    best = cost, pos
    if best is None:
        raise ValueError("Não há espaço livre em volta da vítima.")
    pitch, yaw = _aim(body - (0, 0, 6) - best[1])
    return t, np.column_stack([best[1], pitch, yaw, np.full(len(t), FOV), 0 * t]), follow


def build(demo, geo, role, steamid, player, kills, style, fov, zoom):
    """Ver camera._make. `fov` e `zoom` não contam: a volta tem o seu enquadramento."""
    asked = camera.tweak
    plain = replace(asked, speed=(asked.speed[0], 1.0, 1.0), distance=(asked.distance[0], 1.0, 1.0), fov=(asked.fov[0], 1.0, 1.0))
    if plain != asked or plain != Tweak(speed=plain.speed, distance=plain.distance, fov=plain.fov, fov_exact=asked.fov_exact,
                                        tilt=asked.tilt, before=asked.before, after=asked.after, style=asked.style):
        raise ValueError("Na Sequência só dá para mudar a velocidade, a distância, o FOV, a inclinação, o começo e o fim.")
    last = kills[-1]
    pov_tick = int(camera._first_shot(demo, steamid, kills[0].tick) - POV_LEAD * TICKRATE)
    start = int(pov_tick - max(2.0, LAP / asked.speed[0] + asked.before) * TICKRATE)
    if start < TICKRATE:
        raise ValueError("A kill está perto demais do começo da demo.")
    ticks, rows, center, lap = _lap(demo, geo, steamid, start, pov_tick)
    note = "Sem espaço para a volta toda: a câmera começa mais perto do ombro dele." if lap < 1 else ""
    out, end, cuts, body = last.tick + AFTER, int(last.tick + max(0.6, FALL + asked.after) * TICKRATE), (), center
    try:
        t, away, follow = _ending(demo, geo, last, out, end)
        eye, _, yaw, tilt = _body(demo, steamid, pov_tick, last.tick)
        held = np.array([pov_tick + 1.0, out])  # na visão do jogador o campath fica desligado
        eyes = np.column_stack([eye(held), tilt(held), yaw(held), [POV_FOV] * 2, [0.0] * 2])
        ticks, rows, cuts = np.concatenate([ticks, held, t]), np.concatenate([rows, eyes, away]), (out,)
        body = lambda t: np.where((np.asarray(t, float) > out)[..., None], follow(t), center(t))
    except ValueError as e:  # sem lugar para ver a queda: termina na visão do jogador
        note = " ".join(filter(None, [note, f"{e} O clipe termina na visão do jogador."]))
        out, end = None, camera._before_death(demo.tracks[steamid], last.tick, end)
    rows[:, 4] = np.unwrap(rows[:, 4], period=360)
    # ajustes por escrito que não mexem no caminho; perto dos olhos e na visão do jogador não valem
    keep = np.where(ticks > (out or np.inf), 1.0, _ease((pov_tick - ticks) / (PLUNGE * TICKRATE)))
    wide = asked.fov[0] * asked.distance[0] ** 0.5 * (asked.fov_exact / FOV if asked.fov_exact else 1)
    rows[:, 5] = np.clip(rows[:, 5] * (1 + keep * (wide - 1)), 30, 120)
    rows[:, 6] += keep * asked.tilt
    return Campath(style, role, player, start, end, ticks, rows[:, :3], rows[:, 3:5], rows[:, 5], kills, True, pov_tick,
                   demo.tracks[steamid].slot, steamid, rows[:, 6], body, exit_tick=out, dense=True, killfeed=True,
                   cuts=cuts, note=note)
