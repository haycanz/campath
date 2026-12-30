"""Lista os vídeos de fake POV que estão na pasta dos vídeos."""
import hashlib
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import camera
import demos
from demo import TICKRATE, Demo
from visual import DIED

PHOTOS = demos.PHOTOS / "povs"
NAME = re.compile(r"R(\d+)_(.+)_\d+_matou_\2_FakePOV", re.I)  # como app.py nomeia os vídeos
ENEMY = re.compile(r"R(\d+)_(.+)_\d+_morreu_(.+)_FakePOV", re.I)  # a tela de um inimigo morto na jogada

MOMENTS = re.compile(r"(?:R(\d+)|Demo)_(.+)_kills_e_mortes_FakePOV(?: \(\d+\))?", re.I)  # todas as kills e mortes; ver App.record_all


@dataclass(frozen=True)
class PovFile:
    path: Path
    made: float  # quando foi gravado
    size: int

    @property
    def title(self):
        every = MOMENTS.fullmatch(self.path.stem)
        if every:
            return f"{every[2]} (kills e mortes)"
        found = NAME.match(self.path.stem)
        enemy = ENEMY.match(self.path.stem)
        return found[2] if found else f"{enemy[3]} (inimigo)" if enemy else self.path.stem

    @property
    def round(self):
        every = MOMENTS.fullmatch(self.path.stem)
        if every:
            return f"Round {int(every[1])}" if every[1] else "Demo inteira"
        found = NAME.match(self.path.stem) or ENEMY.match(self.path.stem)
        return f"Round {int(found[1])}" if found else ""


def find(folder):
    """Os vídeos de fake POV da pasta e das de dentro dela, do mais novo ao mais antigo."""
    out = []
    for path in Path(folder).rglob("*.mp4"):
        # as pastas _gravando_ são de uma gravação em andamento
        if "fakepov" not in path.stem.lower() or any(p.startswith("_gravando_") for p in path.parts):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size:
            out.append(PovFile(path, stat.st_mtime, stat.st_size))
    return sorted(out, key=lambda v: v.made, reverse=True)


def demo_of(video, campaths):
    """Nome da pasta de campaths da demo de um vídeo gravado antes de o programa guardar essa ligação; None na dúvida.

    Os campaths da mesma jogada são criados pouco antes da gravação, na pasta da demo.
    """
    found = NAME.match(video.path.stem) or ENEMY.match(video.path.stem)
    if not found or not campaths.is_dir():
        return None
    start, near = f"r{found[1]}_{found[2]}_".lower(), set()
    for file in campaths.glob("*/*.xml"):
        try:
            if file.name.lower().startswith(start) and 0 <= video.made - file.stat().st_mtime < 6 * 3600:
                near.add(file.parent.name)
        except OSError:
            continue
    return near.pop() if len(near) == 1 else None


def kills_of(clip):
    """[[segundo do vídeo, quem morreu]] de um clipe em primeira pessoa; os trechos cortados não contam.

    Na morte do próprio jogador, o nome é o de quem o matou, depois de DIED.
    """
    mine = lambda k: clip.role == camera.KILLER and k.victim_id == clip.steamid
    out, before = [], 0.0
    for part in clip.parts or [clip]:
        out += [[round(before + (k.tick - part.start_tick) / TICKRATE, 2), DIED + k.attacker if mine(k) else k.victim] for k in part.kills]
        before += part.seconds
    return out


def kills_from(demo, video, length, plain):
    """As kills de um vídeo gravado antes de elas serem guardadas, refazendo os trechos dele; None se a duração não bater.

    `demo` é a demo já aberta ou o caminho dela; `plain` é como os nomes dos jogadores entram no nome do arquivo.
    """
    found = NAME.match(video.path.stem)
    if not found:
        return None
    if not isinstance(demo, Demo):
        demo = Demo(str(demo))
        demo.load_tracks()
    for h in demo.highlights(1):
        if h.round != int(found[1]) or plain(h.player).lower() != found[2].lower():
            continue
        # os dois últimos são de quando os POVs iam até o fim do round
        for spans in (camera._play_spans(demo, h), camera._kill_spans(demo, h, h.kills), camera._round_spans(demo, h),
                      camera._kill_spans(demo, h, h.kills, camera.POST)):
            for clip in camera._pov_clip(demo, h, h.kills, spans):
                if abs(clip.seconds - length) < 0.3:
                    return kills_of(clip)
    return None


def photo(video, ffmpeg, width):
    """PNG com um quadro do vídeo nessa largura (16:9); None se não deu para ler."""
    if not ffmpeg:
        return None
    code = hashlib.sha1(f"{video.path}|{video.made}|{video.size}".encode()).hexdigest()[:16]
    out = PHOTOS / f"{code}_{width}.png"
    if out.exists():
        return out
    folder, height = Path(tempfile.mkdtemp(prefix="campath_foto_")), width * 9 // 16
    try:
        PHOTOS.mkdir(parents=True, exist_ok=True)
        small = folder / "pequena.png"
        for second in ("4", "0"):  # o vídeo pode ser mais curto que isso
            subprocess.run([str(ffmpeg), "-v", "error", "-y", "-ss", second, "-i", str(video.path), "-vf",
                            f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height}",
                            "-frames:v", "1", str(small)], capture_output=True, timeout=60,
                           creationflags=subprocess.CREATE_NO_WINDOW)
            if small.exists():
                break
        else:
            return None
        for old in PHOTOS.glob(f"{code}_*.png"):  # de quando a janela tinha outro tamanho
            old.unlink(missing_ok=True)
        shutil.move(small, out)
        return out
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(folder, ignore_errors=True)
