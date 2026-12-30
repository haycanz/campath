"""Leitura da demo: rounds com 3+ kills por jogador, ações do round e trajetórias dos jogadores."""
from dataclasses import dataclass, field

import numpy as np
from demoparser2 import DemoParser

TICKRATE = 64
STEP = 4  # guardamos 1 posição a cada 4 ticks (16 por segundo)

# ações que podem virar campath
GRENADE, PICKUP, PLANT, DEFUSE, SPRAY, SCOPE = (
    "Granada que matou", "Pegou a C4 do chão", "Plantou a C4", "Defusou a C4", "Spray", "AWP com scope antes da kill")
ACTIONS = [GRENADE, PICKUP, PLANT, DEFUSE, SPRAY, SCOPE]
SPRAY_SHOTS = 8      # tiros seguidos para contar como spray
SPRAY_GAP = 16       # ticks entre um tiro e outro do mesmo spray
SCOPE_TIME = 2.0     # segundos com o scope aberto antes da kill
GROUND_TIME = 0.5    # segundos que a C4 precisa ter ficado no chão
AUTOMATIC = {"weapon_" + w for w in ("ak47 m4a1 m4a1_silencer galilar famas aug sg556 mac10 mp9 mp7 mp5sd ump45 p90 "
                                     "bizon negev m249 cz75a").split()}


@dataclass
class Kill:
    tick: int
    attacker: str
    attacker_id: str
    victim: str
    victim_id: str
    weapon: str
    headshot: bool
    attacker_pos: tuple
    victim_pos: tuple
    wallbang: bool


@dataclass
class Highlight:
    """Um jogador que fez `min_kills` ou mais num round."""
    round: int
    player: str
    steamid: str
    kills: list = field(default_factory=list)


@dataclass
class Track:
    tick: np.ndarray
    pos: np.ndarray    # (n,3) pés do jogador
    yaw: np.ndarray    # graus
    pitch: np.ndarray
    duck: np.ndarray   # 0 em pé, 1 agachado
    alive: np.ndarray
    slot: int          # número usado por spec_player
    scoped: np.ndarray
    defusing: np.ndarray
    team: np.ndarray


@dataclass
class Action:
    """Algo que o jogador fez no round, de `start` a `end` (ticks)."""
    kind: str
    round: int
    player: str
    steamid: str
    start: int
    end: int
    kills: list = field(default_factory=list)
    flight: tuple | None = None  # granada: (ticks, posições) do arremesso até parar ou explodir


class Demo:
    def __init__(self, path):
        self.path = path
        self.parser = DemoParser(str(path))
        self.map = self.parser.parse_header().get("map_name", "?")
        self.kills_by_round = self._read_kills()
        self.tracks = None
        self.actions = []
        self.shots = {}   # steamid -> ticks dos tiros
        self.deaths = {}  # steamid -> [(tick, arma, força do impacto no corpo)]
        self.blinds = {}  # steamid -> [(tick em que uma flashbang o cegou, tick em que passa)]
        self.smokes = []  # (início, fim, centro)
        self.time_offset = 0.0

    def _read_kills(self):
        freeze = self.parser.parse_event("round_freeze_end", other=["total_rounds_played", "is_warmup_period"])
        if len(freeze) == 0:
            raise ValueError("A demo não contém rounds completos.")
        # O round vai de um fim de freeze time até o próximo, para que as kills após o
        # fim do round (quando o placar já mudou) não caiam no round seguinte. Se um
        # número se repete (round de faca, restart, backup), vale a última ocorrência.
        starts = [(int(r.tick), int(r.total_rounds_played) + 1)
                  for r in freeze.itertuples() if not r.is_warmup_period]
        starts.sort()
        last = {number: i for i, (_, number) in enumerate(starts)}
        ticks = np.array([s[0] for s in starts])

        def round_at(tick):
            i = int(np.searchsorted(ticks, tick, side="right")) - 1
            return starts[i][1] if i >= 0 and last[starts[i][1]] == i else None
        self.round_at = round_at
        self.round_start = {number: starts[i][0] for number, i in last.items()}
        ends = self.parser.parse_event("round_end")
        ends = np.sort(ends["tick"].to_numpy()) if len(ends) else np.array([], int)
        self.round_end = {}  # tick em que o round foi decidido
        for number, i in last.items():
            after = ends[(ends > starts[i][0]) & (ends < (starts[i + 1][0] if i + 1 < len(starts) else 1 << 30))]
            if len(after):
                self.round_end[number] = int(after[0])

        deaths = self.parser.parse_event(
            "player_death", player=["X", "Y", "Z", "team_num"], other=["is_warmup_period"])
        rounds = {number: [] for number in sorted(last)}
        for d in deaths.sort_values("tick").to_dict("records"):
            if d["is_warmup_period"] or not d["attacker_steamid"] or not d["user_steamid"]:
                continue
            if d["attacker_steamid"] == d["user_steamid"] or d["attacker_team_num"] == d["user_team_num"]:
                continue
            number = round_at(d["tick"])
            if number is None:
                continue
            rounds[number].append(Kill(
                tick=int(d["tick"]),
                attacker=str(d["attacker_name"]), attacker_id=str(d["attacker_steamid"]),
                victim=str(d["user_name"]), victim_id=str(d["user_steamid"]),
                weapon=str(d["weapon"]), headshot=bool(d["headshot"]),
                attacker_pos=(d["attacker_X"], d["attacker_Y"], d["attacker_Z"]),
                victim_pos=(d["user_X"], d["user_Y"], d["user_Z"]),
                wallbang=bool(d["penetrated"])))
        return rounds

    @property
    def match_end(self):
        """Tick em que o último round foi decidido."""
        return self.round_end.get(max(self.round_start), 1 << 30)

    def freezes(self):
        """(começo, fim, fim da apresentação dos times) de cada freeze time, em ticks; sem apresentação, o último é 0."""
        ticks = lambda name: sorted({int(t) for t in df["tick"]}) if len(df := self.parser.parse_event(name)) else []
        starts, out, last = ticks("round_start") or ticks("round_officially_ended"), [], 0
        for end in ticks("round_freeze_end"):
            before = [t for t in starts if last < t < end]
            if before:
                out.append((before[-1], end))
            last = end
        field, intro = "CCSGameRulesProxy.CCSGameRules.m_bTeamIntroPeriod", []
        try:
            df = self.parser.parse_ticks([field], ticks=[t for a, b in out for t in range(a, b, 8)])
            intro = sorted({int(t) for t, on in zip(df["tick"], df[field]) if on is True or on == 1})
        except Exception:  # demo antiga, sem esse campo
            pass
        return [(a, b, max((t + 8 for t in intro if a <= t < b), default=0)) for a, b in out]

    def steps(self):
        """Pequenos deslocamentos dos jogadores (a, b), na altura da cintura."""
        a, b = [], []
        for t in self.tracks.values():
            ok = t.alive[:-1] & t.alive[1:] & (np.diff(t.tick) == STEP)
            ok &= np.linalg.norm(np.diff(t.pos, axis=0), axis=1) < 30
            a.append(t.pos[:-1][ok])
            b.append(t.pos[1:][ok])
        return np.concatenate(a) + (0, 0, 40), np.concatenate(b) + (0, 0, 40)

    def _read_shots(self):
        df = self.parser.parse_event("weapon_fire")
        self.auto_shots, self.throws = {}, {}
        if not len(df):
            return {}
        for (sid, name), g in df[df["weapon"].isin(AUTOMATIC)].groupby(["user_steamid", "user_name"]):
            self.auto_shots[str(sid), str(name)] = np.sort(g["tick"].to_numpy())
        thrown = df[df["weapon"].str.contains("grenade|flashbang|molotov|decoy", na=False)]
        self.throws = {str(sid): np.sort(g["tick"].to_numpy()) for sid, g in thrown.groupby("user_steamid")}
        guns = df[~df["weapon"].str.contains("knife|bayonet|grenade|flashbang|molotov|decoy|c4|taser", na=True)]
        return {str(sid): np.sort(g["tick"].to_numpy()) for sid, g in guns.groupby("user_steamid")}

    def _read_blinds(self):
        df = self.parser.parse_event("player_blind")
        if not len(df):
            return {}
        return {str(sid): [(int(t), int(t + s * TICKRATE)) for t, s in zip(g["tick"], g["blind_duration"])]
                for sid, g in df.groupby("user_steamid")}

    def _read_smokes(self):
        events = {}
        for name in ("smokegrenade_detonate", "smokegrenade_expired"):
            df = self.parser.parse_event(name)
            events[name] = df.to_dict("records") if len(df) else []
        out = []
        for s in events["smokegrenade_detonate"]:
            limit = s["tick"] + 23 * TICKRATE
            end = min((e["tick"] for e in events["smokegrenade_expired"]
                       if e["entityid"] == s["entityid"] and s["tick"] < e["tick"] < limit), default=limit)
            out.append((s["tick"], end, np.array([s["x"], s["y"], s["z"] + 50], float)))
        return out

    def highlights(self, min_kills=3):
        out = []
        for number, kills in self.kills_by_round.items():
            players = {}
            for k in kills:
                players.setdefault(k.attacker_id, []).append(k)
            for sid, ks in players.items():
                if len(ks) >= min_kills:
                    out.append(Highlight(number, ks[0].attacker, sid, ks))
        return out

    def action_rounds(self, kinds):
        """Um item por jogador e round em que houve alguma dessas ações."""
        found = {}
        for a in self.actions:
            if a.kind in kinds and (a.round, a.steamid) not in found:
                kills = [k for k in self.kills_by_round.get(a.round, []) if k.attacker_id == a.steamid]
                found[a.round, a.steamid] = Highlight(a.round, a.player, a.steamid, kills)
        return [found[k] for k in sorted(found)]

    def actions_of(self, highlight, kinds=ACTIONS):
        return [a for a in self.actions
                if a.kind in kinds and a.round == highlight.round and a.steamid == highlight.steamid]

    # ---- ações do round ---------------------------------------------------
    def _events(self, name):
        df = self.parser.parse_event(name)
        if not len(df):
            return []
        rows = [r for r in df.sort_values("tick").to_dict("records") if r.get("user_steamid")]
        return [r for r in rows if self.round_at(r["tick"]) is not None and str(r["user_steamid"]) in self.tracks]

    def _read_actions(self):
        out = [*self._grenades(), *self._bomb(), *self._sprays(), *self._scopes()]
        self.actions = sorted(out, key=lambda a: a.start)

    def _bomb(self):
        drops = [d["tick"] for d in self._events("bomb_dropped")]
        for e in self._events("bomb_pickup"):
            number, tick = self.round_at(e["tick"]), int(e["tick"])
            before = [d for d in drops if self.round_start[number] < d < tick]
            if before and tick - before[-1] >= GROUND_TIME * TICKRATE and not self._respawned(e["user_steamid"], tick):
                yield Action(PICKUP, number, str(e["user_name"]), str(e["user_steamid"]), tick, tick)
        for e in self._events("bomb_planted"):  # plantar leva 3,2 s
            tick = int(e["tick"])
            yield Action(PLANT, self.round_at(tick), str(e["user_name"]), str(e["user_steamid"]),
                         tick - int(3.2 * TICKRATE), tick)
        for e in self._events("bomb_defused"):
            tick, sid = int(e["tick"]), str(e["user_steamid"])
            t = self.tracks[sid]
            idle = t.tick[(t.tick < tick - 2 * STEP) & ~t.defusing]
            begin = max(int(idle[-1]) if len(idle) else 0, tick - 10 * TICKRATE - STEP)
            yield Action(DEFUSE, self.round_at(tick), str(e["user_name"]), sid, begin, tick)

    def _respawned(self, sid, tick):
        """No começo do round o jogo entrega a C4 a alguém: isso não é pegar do chão."""
        t = self.tracks[str(sid)]
        near = np.abs(t.tick - tick) <= TICKRATE
        return not t.alive[near].all() or (np.linalg.norm(np.diff(t.pos[near], axis=0), axis=1) > 200).any()

    def _sprays(self):
        for (sid, name), ticks in self.auto_shots.items():
            for burst in np.split(ticks, np.nonzero(np.diff(ticks) > SPRAY_GAP)[0] + 1):
                number = self.round_at(burst[0])
                if len(burst) >= SPRAY_SHOTS and number is not None and sid in self.tracks:
                    a, b = int(burst[0]), int(burst[-1])
                    kills = [k for k in self.kills_by_round[number] if k.attacker_id == sid and a <= k.tick <= b + 8]
                    yield Action(SPRAY, number, name, sid, a, b, kills)

    def _scopes(self):
        for number, kills in self.kills_by_round.items():
            for k in kills:
                t = self.tracks.get(k.attacker_id)
                if k.weapon != "awp" or t is None:
                    continue
                # o scope fecha no próprio tiro: olha até o último instante antes dele
                closed = t.tick[(t.tick < k.tick - 2 * STEP) & ~t.scoped]
                opened = (int(closed[-1]) if len(closed) else 0) + STEP
                if k.tick - opened >= SCOPE_TIME * TICKRATE:
                    yield Action(SCOPE, number, k.attacker, k.attacker_id, opened, k.tick, [k])

    def _grenades(self):
        types = {"hegrenade": "CHEGrenadeProjectile", "inferno": "CMolotovProjectile"}
        kills = [(n, k) for n, ks in self.kills_by_round.items() for k in ks if k.weapon in types]
        if not kills:
            return
        df = self.parser.parse_grenades()
        df = df[df["grenade_type"].isin(types.values())].dropna(subset=["x", "y", "z"])
        flights = []
        for (kind, _, sid), g in df.groupby(["grenade_type", "grenade_entity_id", "steamid"]):
            g = g.sort_values("tick")
            ticks, pos = g["tick"].to_numpy(), g[["x", "y", "z"]].to_numpy(float)
            # o mesmo número de entidade é reaproveitado por outras granadas
            for part in np.split(np.arange(len(ticks)), np.nonzero(np.diff(ticks) > 8)[0] + 1):
                flights.append((kind, str(sid), ticks[part], pos[part]))
        used = {}
        for number, k in kills:
            best = None
            for i, (kind, sid, ticks, pos) in enumerate(flights):
                if kind != types[k.weapon] or sid != k.attacker_id or ticks[0] >= k.tick:
                    continue
                if k.weapon == "hegrenade":
                    # explode no tick da kill; o objeto ainda existe por alguns segundos depois
                    moving = ticks[1:][np.linalg.norm(np.diff(pos, axis=0), axis=1) > 0.1]
                    off = abs(int(moving[-1]) - k.tick) if len(moving) else 1e9
                    if off > 0.5 * TICKRATE and not ticks[0] <= k.tick <= ticks[-1]:
                        continue
                else:
                    off = np.linalg.norm(pos[-1] - k.victim_pos)
                    if off > 500 or k.tick - ticks[-1] > 8 * TICKRATE:
                        continue
                if best is None or off < best[0]:
                    best = off, i
            if best:
                used.setdefault((number, best[1]), []).append(k)
        for (number, i), ks in used.items():
            _, sid, ticks, pos = flights[i]
            keep = ticks <= ks[0].tick
            yield Action(GRENADE, number, ks[0].attacker, sid, int(ticks[0]), ks[-1].tick, ks, (ticks[keep], pos[keep]))

    def _read_deaths(self):
        """Mortes de todos, com a força que empurra o corpo. A queda em si não está na demo: o jogo a calcula na hora."""
        field = "CCSPlayerPawn.m_vRagdollDamageForce"
        events, found, force = self.parser.parse_event("player_death"), {}, {}
        try:
            df = self.parser.parse_ticks([field], ticks=sorted({int(t) for t in events["tick"]}))
            force = {(int(t), str(s)): v for t, s, v in zip(df["tick"], df["steamid"], df[field])}
        except Exception:  # demo antiga, sem esse campo: sobra o embalo do jogador
            pass
        for tick, sid, weapon in zip(events["tick"], events["user_steamid"], events["weapon"]):
            v = force.get((int(tick), str(sid)))
            v = np.zeros(3) if v is None or np.size(v) != 3 else np.nan_to_num(np.asarray(v, float))
            found.setdefault(str(sid), []).append((int(tick), str(weapon), v))
        return found

    def load_tracks(self):
        """Trajetória de todos os jogadores; usada para seguir o alvo e para saber onde há espaço livre."""
        if self.tracks is not None:
            return
        last_tick = max((k.tick for ks in self.kills_by_round.values() for k in ks), default=0) + 10 * TICKRATE
        df = self.parser.parse_ticks(["X", "Y", "Z", "yaw", "pitch", "duck_amount", "is_alive",
                                      "game_time", "user_id", "is_scoped", "is_defusing", "team_num"],
                                     ticks=list(range(0, last_tick, STEP)))
        df = df.dropna(subset=["X", "Y", "Z", "yaw", "pitch", "game_time", "user_id"])
        # game_time = tick/64 + constante
        self.time_offset = float(np.median(df["game_time"] - df["tick"] / TICKRATE))
        self.smokes = self._read_smokes()
        self.shots = self._read_shots()
        self.blinds = self._read_blinds()
        self.deaths = self._read_deaths()
        self.tracks = {}
        for sid, g in df.groupby("steamid"):
            g = g.sort_values("tick")
            self.tracks[str(sid)] = Track(
                g["tick"].to_numpy(), g[["X", "Y", "Z"]].to_numpy(float),
                g["yaw"].to_numpy(float), g["pitch"].to_numpy(float),
                g["duck_amount"].fillna(0).to_numpy(float), g["is_alive"].to_numpy(bool),
                int(g["user_id"].iloc[-1]) + 1,
                *(g[c].fillna(False).to_numpy(bool) for c in ("is_scoped", "is_defusing")),
                g["team_num"].fillna(0).to_numpy(int))
        self._read_actions()
