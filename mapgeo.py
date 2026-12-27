"""Geometria de colisão real do mapa, lida dos arquivos do CS2, e testes de colisão por raios."""
import hashlib
import re
import subprocess
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from embreex.mesh_construction import TriangleMesh
from embreex.rtcore_scene import EmbreeScene

from paths import ROOT

TOOLS, CACHE = ROOT / "ferramentas", ROOT / "mapas"
CLI = TOOLS / "Source2Viewer-CLI.exe"
# ValveResourceFormat (código aberto, licença MIT): lê os arquivos do Source 2
CLI_URL = "https://github.com/ValveResourceFormat/ValveResourceFormat/releases/download/21.2/cli-windows-x64.zip"
CLI_SHA256 = "baf2c34a5d6a7b8424a9f67444823871bdf585f3a3be8d1bd1c2e92974da41ba"
VERSION = 3  # mude para refazer os mapas em cache

# barreiras invisíveis do jogo: não são parede, a câmera pode passar
INVISIBLE = {"playerclip", "npcclip", "csgo_grenadeclip", "sky", "ladder", "droneclip"}
# sólidos por onde se enxerga: a câmera não atravessa, mas não tapam a visão
SEE_THROUGH = {"window", "passbullets"}
ENTITIES = {"func_brush", "func_breakable", "prop_dynamic", "prop_dynamic_override", "prop_door_rotating",
            "prop_physics", "prop_physics_multiplayer"}
TOKEN = re.compile(r"m_nCollisionAttributeIndex = (\d+)|m_(Hull|Mesh) =|"
                   r"m_(VertexPositions|Vertices|Edges|Faces|Triangles) =\s*#\[([^\]]*)\]")


class MapError(Exception):
    pass


def install_cli(log=print):
    if CLI.exists():
        return
    log("Baixando o leitor de mapas (só na primeira vez, 65 MB)...")
    TOOLS.mkdir(exist_ok=True)
    archive = TOOLS / "cli.zip"
    try:
        with urllib.request.urlopen(CLI_URL, timeout=60) as r:
            data = r.read()
    except OSError as e:
        raise MapError(f"Não consegui baixar o leitor de mapas: {e}") from e
    if hashlib.sha256(data).hexdigest() != CLI_SHA256:
        raise MapError("O leitor de mapas baixado não confere com o original.")
    archive.write_bytes(data)
    with zipfile.ZipFile(archive) as z:
        z.extractall(TOOLS)
    archive.unlink()


def _dump(vpk, paths, block):
    out = subprocess.run([str(CLI), "-i", str(vpk), "-f", ",".join(paths), "-b", block], capture_output=True,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    return out.stdout.decode("utf8", "replace")


def _parse_phys(text):
    """Triângulos (n,3,3) de um bloco PHYS e se cada um tapa a visão."""
    attrs = []
    tail = text[text.rfind("m_collisionAttributes"):]
    for part in tail.split("m_CollisionGroupString = ")[1:]:
        names = re.search(r"m_InteractAsStrings =\s*\[([^\]]*)\]", part)
        attrs.append({n.lower() for n in re.findall(r'"([^"]*)"', names[1])} if names else set())
    tris, opaque = [], []
    index, kind, blob = 0, None, {}

    def flush():
        names = attrs[index] if index < len(attrs) else set()
        if names & INVISIBLE:
            return
        if kind == "Mesh" and {"Vertices", "Triangles"} <= blob.keys():
            v = np.frombuffer(blob["Vertices"], "<f4").reshape(-1, 3)
            t = v[np.frombuffer(blob["Triangles"], "<i4").reshape(-1, 3)]
        elif kind == "Hull" and {"VertexPositions", "Edges", "Faces"} <= blob.keys():
            v = np.frombuffer(blob["VertexPositions"], "<f4").reshape(-1, 3)
            e = np.frombuffer(blob["Edges"], "u1").reshape(-1, 4)  # próxima, gêmea, origem, face
            t = []
            for first in blob["Faces"]:
                loop, at = [], first
                while True:
                    loop.append(e[at][2])
                    at = e[at][0]
                    if at == first or len(loop) > 255:
                        break
                t += [(v[loop[0]], v[loop[i]], v[loop[i + 1]]) for i in range(1, len(loop) - 1)]
            t = np.array(t, "<f4").reshape(-1, 3, 3)
        else:
            return
        tris.append(t)
        opaque.append(np.full(len(t), not names & SEE_THROUGH))

    for m in TOKEN.finditer(text):
        if m[1] is not None:
            flush()
            index, kind, blob = int(m[1]), None, {}
        elif m[2]:
            kind = m[2]
        elif kind:
            blob[m[3]] = bytes.fromhex(m[4])
    flush()
    if not tris:
        return np.zeros((0, 3, 3), "<f4"), np.zeros(0, bool)
    return np.concatenate(tris), np.concatenate(opaque)


def _rotation(angles):
    p, y, r = np.radians(angles)
    cp, sp, cy, sy, cr, sr = np.cos(p), np.sin(p), np.cos(y), np.sin(y), np.cos(r), np.sin(r)
    return np.array([[cp * cy, sr * sp * cy - cr * sy, cr * sp * cy + sr * sy],
                     [cp * sy, sr * sp * sy + cr * cy, cr * sp * sy - sr * cy],
                     [-sp, sr * cp, cr * cp]])


def _entities(name, vpk):
    """Portas, vidros, caixas e outros objetos que não fazem parte da malha principal."""
    text = _dump(vpk, [f"maps/{name}/entities/default_ents.vents_c"], "DATA")
    found = []
    for block in text.split("keyValues3Data")[1:]:
        kind = re.search(r'\bclassname = "(\w+)"', block)
        model = re.search(r'\bmodel = (?:resource_name:|resource:)?"([^"]+\.vmdl)"', block)
        if not kind or kind[1] not in ENTITIES or not model:
            continue
        if re.search(r'\b(StartDisabled = true|solid = 0\b|solid = "0")', block):
            continue
        vec = lambda key, default: np.array(
            [float(x) for x in re.search(rf"\b{key} = \[([^\]]*)\]", block)[1].split(",")]
            if re.search(rf"\b{key} = \[([^\]]*)\]", block) else default, float)
        found.append((model[1].lower() + "_c", vec("origin", (0, 0, 0)), vec("angles", (0, 0, 0)),
                      vec("scales", (1, 1, 1))))
    models = {}
    wanted = sorted({f[0] for f in found})
    for source in (vpk, vpk.parents[1] / "pak01_dir.vpk"):
        missing = [w for w in wanted if w not in models]
        if not missing or not source.exists():
            continue
        dump = _dump(source, missing, "PHYS")
        parts = re.split(r"^\[\d+/\d+\] (\S.*)$", dump, flags=re.M)
        for path, body in zip(parts[1::2], parts[2::2]):
            models[path.strip().lower()] = _parse_phys(body)
    out = []
    for path, origin, angles, scale in found:
        tris, opaque = models.get(path, (np.zeros((0, 3, 3)), np.zeros(0, bool)))
        if len(tris):
            out.append(((tris * scale) @ _rotation(angles).T + origin, opaque))
    return out


def load(name, game_csgo, log=print):
    """Geometria do mapa; None se o mapa não está instalado."""
    if not re.fullmatch(r"\w+", name):
        return None
    vpk = Path(game_csgo) / "maps" / f"{name}.vpk"
    if not vpk.exists():
        return None
    stat = vpk.stat()
    key = f"{VERSION}-{stat.st_size}-{int(stat.st_mtime)}"
    cache = CACHE / f"{name}.npz"
    if cache.exists():
        with np.load(cache) as z:
            if str(z["key"]) == key:
                return MapGeometry(z["tris"], z["opaque"], z["entity"])
    install_cli(log)
    log(f"Lendo as paredes de {name} (só na primeira vez)...")
    tris, opaque = _parse_phys(_dump(vpk, [f"maps/{name}/world_physics.vmdl_c"], "PHYS"))
    if len(tris) < 1000:
        raise MapError(f"Não consegui ler a geometria de {name}.")
    entity = np.zeros(len(tris), "<i4")  # 0 = mapa, 1.. = objetos
    objects = _entities(name, vpk)
    tris = np.concatenate([tris] + [o[0] for o in objects]).astype("<f4")
    opaque = np.concatenate([opaque] + [o[1] for o in objects])
    entity = np.concatenate([entity] + [np.full(len(o[0]), i, "<i4") for i, o in enumerate(objects, 1)])
    CACHE.mkdir(exist_ok=True)
    np.savez(cache, tris=tris, opaque=opaque, entity=entity, key=key)
    return MapGeometry(tris, opaque, entity)


def _sphere(n):
    i = np.arange(n) + 0.5
    z, a = 1 - 2 * i / n, np.pi * (1 + 5 ** 0.5) * i
    r = np.sqrt(1 - z * z)
    return np.stack([r * np.cos(a), r * np.sin(a), z], 1)


class MapGeometry:
    DIRS = _sphere(42)

    def __init__(self, tris, opaque, entity):
        self.tris, self.opaque, self.entity = tris, opaque, entity
        self._build()

    def _build(self):
        self.solid = EmbreeScene()
        TriangleMesh(self.solid, self.tris)
        self.view = EmbreeScene()
        TriangleMesh(self.view, self.tris[self.opaque])

    def remove_crossed(self, a, b):
        """Remove objetos que jogadores atravessaram na demo (portas abertas, vidros quebrados)."""
        d = b - a
        dist = np.linalg.norm(d, axis=1)
        a, d, dist = a[dist > 1], d[dist > 1], dist[dist > 1]
        hit = self.solid.run(a.astype("f4"), (d / dist[:, None]).astype("f4"), dists=dist.astype("f4"))
        gone = np.unique(self.entity[hit[hit >= 0]])
        gone = gone[gone > 0]
        if len(gone):
            keep = ~np.isin(self.entity, gone)
            self.tris, self.opaque, self.entity = self.tris[keep], self.opaque[keep], self.entity[keep]
            self._build()
        return len(gone)

    def _hits(self, scene, a, b):
        shape = np.broadcast_shapes(a.shape, b.shape)
        a, b = np.broadcast_to(a, shape).reshape(-1, 3), np.broadcast_to(b, shape).reshape(-1, 3)
        d = b - a
        dist = np.linalg.norm(d, axis=1)
        safe = np.maximum(dist, 1e-4)
        hit = scene.run(np.ascontiguousarray(a, "f4"), np.ascontiguousarray(d / safe[:, None], "f4"),
                        dists=np.ascontiguousarray(safe, "f4"))
        return (np.asarray(hit) >= 0).reshape(shape[:-1])

    def crosses(self, a, b):
        """O segmento a-b atravessa algo sólido?"""
        return self._hits(self.solid, a, b)

    def hides(self, a, b):
        """Algo opaco tapa a visão entre a e b?"""
        return self._hits(self.view, a, b)

    def touch(self, p, way, reach):
        """Onde os raios batem e a normal da superfície, virada para `p`; NaN em quem não bate em nada até `reach`."""
        p, way = np.asarray(p, float), np.asarray(way, float)
        hit = np.asarray(self.view.run(np.ascontiguousarray(p, "f4"), np.ascontiguousarray(way, "f4"),
                                       dists=np.full(len(p), reach, "f4")))
        a, b, c = self.tris[self.opaque][np.maximum(hit, 0)].astype(float).transpose(1, 0, 2)
        n = np.cross(b - a, c - a)
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]
        facing = (n * way).sum(1)
        n = np.where(facing[:, None] > 0, -n, n)
        where = p + ((a - p) * n).sum(1)[:, None] / np.minimum((n * way).sum(1), -1e-6)[:, None] * way
        where[hit < 0] = np.nan
        return where, n

    def tight(self, p, radius):
        """Há alguma superfície a menos de `radius` do ponto?"""
        p = np.asarray(p, float)
        return self._hits(self.solid, p[..., None, :], p[..., None, :] + self.DIRS * radius).any(-1)
