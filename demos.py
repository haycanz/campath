"""Lista as demos do PC sem abrir cada uma: mapa, data e placar. As fotos dos mapas saem dos arquivos do CS2."""
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import mapgeo

PHOTOS = mapgeo.CACHE / "miniaturas"
INSIDE = "panorama/images/map_icons/screenshots/360p"  # onde o CS2 guarda as fotos, no pak01
NAMES = {"de_dust2": "Dust II", "de_cbble": "Cobblestone", "cs_italy": "Italy", "cs_office": "Office"}


@dataclass(frozen=True)
class DemoFile:
    path: Path
    map: str            # "" se não deu para ler
    downloaded: float   # quando o arquivo chegou ao PC
    score: tuple | None
    size: int

    @property
    def title(self):
        name = self.map.split("/")[-1]  # os mapas da oficina vêm com a pasta
        return NAMES.get(name) or re.sub(r"^[a-z]{2}_", "", name).replace("_", " ").title() or "Mapa desconhecido"


def _fields(data):
    """Campos (número, valor) de uma mensagem protobuf."""
    i = 0

    def number():
        nonlocal i
        n = shift = 0
        while True:
            byte = data[i]
            i += 1
            n |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return n
    while i < len(data):
        tag = number()
        kind = tag & 7
        if kind == 0:
            yield tag >> 3, number()
            continue
        size = number() if kind == 2 else {1: 8, 5: 4}[kind]
        yield tag >> 3, data[i:i + size]
        i += size


def _map_of(path):
    """O nome do mapa, do cabeçalho da demo."""
    with path.open("rb") as f:
        head = f.read(8192)
    if head[:7] != b"PBDEMS2":
        return ""
    i = 16
    for _ in range(3):  # comando, tick e tamanho, antes da mensagem
        while head[i] > 127:
            i += 1
        i += 1
    try:
        for field, value in _fields(head[i:]):
            if field == 5:
                return value.decode("utf8", "replace")
    except (IndexError, KeyError):
        pass
    return ""


def _score_of(path):
    """O placar, do .info que o CS2 baixa com a demo; None se não der para ler."""
    try:
        fields = list(_fields(path.with_name(path.name + ".info").read_bytes()))
        rounds = [v for f, v in fields if f == 5]
        score = tuple(v for f, v in _fields(rounds[-1]) if f == 12)
        return score if len(score) == 2 else None
    except (OSError, IndexError, KeyError, TypeError, ValueError):
        return None


def _downloaded(stat):
    """Quando o arquivo chegou ao PC. Vale a data mais nova: a de modificação marca o fim do download, mas uma demo
    copiada ou tirada de um .zip traz nela a data antiga, e aí é a de criação que diz quando ela chegou."""
    return max(stat.st_birthtime, stat.st_mtime)


_seen = {}  # (arquivo, data, tamanho) -> DemoFile, para não ler de novo a cada visita


def find(folder, others=()):
    """As demos da pasta do CS2 e as de `others` (abertas de outros lugares), sem repetir."""
    paths = list(folder.glob("*.dem")) if folder and folder.exists() else []
    out = {}
    for path in [*paths, *map(Path, others)]:
        try:
            stat = path.stat()
            when = _downloaded(stat)
            key = path, when, stat.st_size
            if key not in _seen:
                _seen[key] = DemoFile(path, _map_of(path), when, _score_of(path), stat.st_size)
            out[str(path.resolve()).lower()] = _seen[key]
        except (OSError, IndexError):
            continue  # apagada, sem permissão ou ainda baixando
    return list(out.values())


def erase(path):
    """Apaga a demo do disco, sem passar pela Lixeira, e o .info que o CS2 baixou com ela."""
    path.unlink(missing_ok=True)
    try:
        path.with_name(path.name + ".info").unlink(missing_ok=True)
    except OSError:
        pass  # tem poucos KB e não atrapalha: o espaço era o da demo


def day(when, now=None):
    """"Hoje, 02:24", "Ontem, 23:54" ou "16/12, 11:29"."""
    then, today = time.localtime(when), time.localtime(now)
    midnight = time.mktime((*today[:3], 0, 0, 0, 0, 0, -1))
    if when >= midnight:
        text = "Hoje"
    elif when >= midnight - 86400:
        text = "Ontem"
    else:
        text = time.strftime("%d/%m" if then.tm_year == today.tm_year else "%d/%m/%Y", then)
    return f"{text}, {time.strftime('%H:%M', then)}"


def weapon(name, csgo):
    """SVG do ícone de uma arma, o mesmo do killfeed; None se não der para tirar do CS2. Demora só na primeira vez."""
    out = PHOTOS / f"{name}.svg"
    if out.exists():
        return out
    if not mapgeo.CLI.exists() or not csgo:
        return None
    folder = Path(tempfile.mkdtemp(prefix="campath_icone_"))
    try:
        subprocess.run([str(mapgeo.CLI), "-i", str(csgo / "pak01_dir.vpk"), "-f", f"panorama/images/icons/equipment/{name}.vsvg_c",
                        "-d", "-o", str(folder)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=60)
        found = next(folder.rglob("*.svg"), None)
        if not found:
            return None
        PHOTOS.mkdir(parents=True, exist_ok=True)
        shutil.move(found, out)
        return out
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def photo(name, csgo, ffmpeg, width):
    """PNG com a foto do mapa nessa largura (16:9); None se o CS2 não tiver. Demora só na primeira vez."""
    name = name.split("/")[-1]
    out, full = PHOTOS / f"{name}_{width}.png", PHOTOS / f"{name}.png"  # a pronta e a original, de 640x360
    if out.exists():
        return out
    if not re.fullmatch(r"\w+", name) or not ffmpeg:
        return None
    folder = Path(tempfile.mkdtemp(prefix="campath_foto_"))
    quiet = dict(capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=60)
    try:
        PHOTOS.mkdir(parents=True, exist_ok=True)
        if not full.exists():
            if not mapgeo.CLI.exists() or not csgo:
                return None
            subprocess.run([str(mapgeo.CLI), "-i", str(csgo / "pak01_dir.vpk"), "-f", f"{INSIDE}/{name}_png.vtex_c", "-d",
                            "-o", str(folder)], **quiet)
            found = next(folder.rglob("*.png"), None)
            if not found:
                return None
            shutil.move(found, full)
        small, height = folder / "pequena.png", width * 9 // 16
        subprocess.run([str(ffmpeg), "-v", "error", "-y", "-i", str(full), "-vf",
                        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height}",
                        "-frames:v", "1", str(small)], **quiet)
        if not small.exists():
            full.unlink(missing_ok=True)  # original estragada: tira de novo na próxima vez
            return None
        shutil.move(small, out)
        return out
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(folder, ignore_errors=True)
