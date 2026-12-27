"""Caminhos livres pelo mapa, montados com os lugares por onde os jogadores passaram na demo."""
import heapq

import numpy as np

CELL = 40        # tamanho da grade
REACH = 90       # distância máxima entre dois pontos vizinhos
HEIGHT = 58      # altura da câmera acima do chão
ROOM = 12        # folga em volta de cada ponto
SIDES = np.array([(8, 0, 0), (-8, 0, 0), (0, 8, 0), (0, -8, 0), (0, 0, 8), (0, 0, -8)], float)


class Routes:
    def __init__(self, demo, geo):
        self.geo = geo
        pts = np.concatenate([t.pos[t.alive] for t in demo.tracks.values()]) + (0, 0, HEIGHT)
        cells, first = np.unique(np.floor(pts / CELL).astype(int), axis=0, return_index=True)
        ok = ~geo.tight(pts[first], ROOM)
        self.nodes, cells = pts[first][ok], cells[ok]
        index = {tuple(c): i for i, c in enumerate(cells)}
        a, b = [], []
        near = [(x, y, z) for x in range(-2, 3) for y in range(-2, 3) for z in range(-2, 3) if (x, y, z) > (0, 0, 0)]
        for (x, y, z), i in index.items():
            for dx, dy, dz in near:
                j = index.get((x + dx, y + dy, z + dz))
                if j is not None:
                    a.append(i)
                    b.append(j)
        a, b = np.array(a, int), np.array(b, int)
        p, q = self.nodes[a], self.nodes[b]
        dist = np.linalg.norm(p - q, axis=1)
        ok = (dist < REACH) & self.free(p, q)
        self.links = [[] for _ in self.nodes]
        for i, j, d in zip(a[ok].tolist(), b[ok].tolist(), dist[ok].tolist()):
            self.links[i].append((j, d))
            self.links[j].append((i, d))

    def free(self, a, b):
        """O segmento passa com folga?"""
        a, b = np.asarray(a, float), np.asarray(b, float)
        return ~self.geo.crosses(a, b) & ~self.geo.crosses(a[..., None, :] + SIDES, b[..., None, :] + SIDES).any(-1)

    def entry(self, p):
        """Ponto da rede mais próximo que se alcança em linha reta a partir de `p`."""
        d = np.linalg.norm(self.nodes - p, axis=1)
        near = np.argsort(d)[:40]
        near = near[(d[near] < 250) & ~self.geo.crosses(np.asarray(p, float)[None], self.nodes[near])]
        if not len(near):
            raise ValueError("Sem caminho livre até o jogador.")
        return int(near[0])

    def spread(self, p, limit=6000.0, goal=None):
        """Distância andando de `p` até cada ponto da rede e de onde se veio."""
        start = self.entry(p)
        dist, back = np.full(len(self.nodes), np.inf), np.full(len(self.nodes), -1)
        dist[start] = 0
        queue = [(0.0, start)]
        while queue:
            d, i = heapq.heappop(queue)
            if d > dist[i]:
                continue
            if i == goal or d > limit:
                break
            for j, w in self.links[i]:
                if d + w < dist[j]:
                    dist[j], back[j] = d + w, i
                    heapq.heappush(queue, (d + w, j))
        return dist, back

    def walk(self, node, back, end):
        """Linha de `node` até `end`, seguindo `back` e cortando as curvas desnecessárias."""
        line = [node]
        while back[line[-1]] >= 0:
            line.append(int(back[line[-1]]))
        return self.pull(np.concatenate([self.nodes[line], np.asarray(end, float)[None]]))

    def between(self, a, b):
        a, b = np.asarray(a, float), np.asarray(b, float)
        if self.free(a, b):
            return np.stack([a, b])
        goal = self.entry(a)
        dist, back = self.spread(b, goal=goal)
        if not np.isfinite(dist[goal]):
            raise ValueError("Sem caminho livre entre os jogadores.")
        return self.tighten(np.concatenate([a[None], self.walk(goal, back, b)]))

    def pull(self, line):
        out, i = [line[0]], 0
        while i < len(line) - 1:
            ahead = np.arange(i + 1, len(line))
            ok = np.nonzero(self.free(np.broadcast_to(line[i], (len(ahead), 3)), line[ahead]))[0]
            i = int(ahead[ok[-1]]) if len(ok) else i + 1
            out.append(line[i])
        return np.array(out)

    def tighten(self, line):
        """Encurta a linha cortando as curvas também pelo meio dos trechos: menos zigue-zague."""
        for _ in range(3):
            before = size(line)
            for _ in range(2):  # de uma ponta e depois da outra
                corners = np.append(0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1)))
                n = max(2, min(60, int(corners[-1] / 40)))
                line = self.pull(along(line, np.union1d(np.linspace(0, 1, n), corners / corners[-1])))[::-1]
            if size(line) > 0.98 * before:
                break
        return line


def of(demo, geo):
    if getattr(demo, "routes", None) is None or demo.routes.geo is not geo:
        demo.routes = Routes(demo, geo)
    return demo.routes


def along(line, s):
    """Pontos da linha nas frações `s` do comprimento."""
    length = np.append(0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1)))
    return np.stack([np.interp(np.asarray(s) * length[-1], length, c) for c in line.T], -1)


def size(line):
    return float(np.linalg.norm(np.diff(line, axis=0), axis=1).sum())
