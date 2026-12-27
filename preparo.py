"""Deixa o HLAE e o FFmpeg dele prontos: usa os instalados ou baixa os oficiais para a pasta do programa."""
import hashlib
import re
import shutil
import subprocess
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from game import GameError, ffmpeg_of
from paths import ROOT

# o filtro de killfeed das versões anteriores não funciona no CS2 atual
HLAE_MIN = (2, 194)
HLAE = ("HLAE 2.194", "https://github.com/advancedfx/advancedfx/releases/download/v2.194.0/hlae_2_194_0.zip",
        "82c3d4649ffcf9de93e1bc266061299280489ff465f9f2e6a38ac1877386eda1")
FFMPEG = ("FFmpeg 9.1", "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip",
          "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd")
OWN = ROOT / "ferramentas" / "hlae"
PLACES = (r"C:\Program Files (x86)\HLAE", r"C:\Program Files\HLAE", r"C:\HLAE")
NEEDED = ("HLAE.exe", "x64/AfxHookSource2.dll")


def _version(folder):
    try:
        text = (folder / "changelog.xml").read_text(encoding="utf8", errors="replace")
        return tuple(int(x) for x in re.search(r"<version>([\d.]+)</version>", text)[1].split("."))
    except (OSError, TypeError, ValueError):
        return (0,)


def _complete(folder):
    return all((folder / f).exists() for f in NEEDED)


def installed():
    return [p for p in map(Path, PLACES) if (p / "HLAE.exe").exists()]


def prepare(report):
    """Devolve (HLAE.exe, aviso ou None). `report(fração, texto, feito)` conta cada passo; feito é o que já terminou."""
    report(0.03, "Procurando o HLAE neste computador...")
    found = installed()
    best = max((p for p in found if _complete(p)), key=_version, default=None)
    recent = best and _version(best) >= HLAE_MIN
    if recent and ffmpeg_of(best):
        report(1, "Tudo pronto.", "HLAE e FFmpeg já instalados")
        return best / "HLAE.exe", None

    try:
        if _complete(OWN) and _version(OWN) >= HLAE_MIN:
            report(0.2, "Conferindo o FFmpeg...", "HLAE pronto na pasta do programa")
        else:
            report(0.05, "Preparando o download do HLAE...", "HLAE instalado, mas sem FFmpeg" if recent else
                   "O HLAE instalado é antigo ou está incompleto" if found else "HLAE não encontrado")
            _install_hlae(report)
    except GameError:
        if recent:  # dá para assistir com o que está instalado
            return best / "HLAE.exe", "Sem o FFmpeg dá para assistir, mas não para gravar. O programa tenta de novo na próxima vez."
        raise

    if ffmpeg_of(OWN):
        report(1, "Tudo pronto.", "FFmpeg pronto")
        return OWN / "HLAE.exe", None
    ini = OWN / "ffmpeg" / "ffmpeg.ini"
    exe = next((e for e in map(ffmpeg_of, found) if e), None)
    try:
        if exe:  # a cópia usa o FFmpeg que já está instalado
            report(0.9, "Configurando o FFmpeg no HLAE...")
            ini.parent.mkdir(parents=True, exist_ok=True)
            ini.write_text(f"[Ffmpeg]\nPath={exe}\n")
            report(1, "Tudo pronto.", "FFmpeg já instalado, ligado ao HLAE")
        else:
            report(0.25, "Preparando o download do FFmpeg...", "FFmpeg não encontrado")
            _install_ffmpeg(report, ini)
    except (GameError, OSError) as e:
        return OWN / "HLAE.exe", f"{e} Sem ele dá para assistir, mas não para gravar. O programa tenta de novo na próxima vez."
    return OWN / "HLAE.exe", None


def _install_hlae(report):
    with _Work() as temp:
        file = _download(HLAE, temp, report, 0.05, 0.18)
        report(0.19, "Instalando o HLAE...")
        new = temp / "hlae"
        with zipfile.ZipFile(file) as z:
            z.extractall(new)
        if OWN.exists():  # cópia antiga ou incompleta: troca os arquivos, mantendo o ajuste do FFmpeg
            shutil.copytree(new, OWN, dirs_exist_ok=True)
        else:
            new.rename(OWN)
    time.sleep(0.5)  # o antivírus age logo depois de os arquivos aparecerem
    if not _complete(OWN):
        raise GameError("Arquivos do HLAE sumiram depois de instalar. O antivírus pode ter bloqueado: libere a pasta "
                        f"{OWN} e tente de novo.")
    report(0.22, "Conferindo o FFmpeg...", "HLAE 2.194 instalado")


def _install_ffmpeg(report, ini):
    with _Work() as temp:
        file = _download(FFMPEG, temp, report, 0.25, 0.9)
        report(0.92, "Instalando o FFmpeg...")
        folder = ini.parent / "bin"
        folder.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(file) as z:
            for name in z.namelist():
                if name.endswith(("/bin/ffmpeg.exe", "/LICENSE")):
                    part = temp / "parte"
                    with z.open(name) as a, part.open("wb") as b:
                        shutil.copyfileobj(a, b, 1 << 20)
                    part.replace((folder if name.endswith(".exe") else ini.parent) / Path(name).name)
        ini.unlink(missing_ok=True)  # apontava para um FFmpeg que não existe mais; sem ele o HLAE usa ffmpeg\bin
    report(0.97, "Testando o FFmpeg...")
    exe = ffmpeg_of(OWN)
    if not exe or subprocess.run([str(exe), "-version"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW).returncode:
        raise GameError("O FFmpeg foi baixado, mas não abriu. O antivírus pode ter bloqueado.")
    report(1, "Tudo pronto.", "FFmpeg 9.1 instalado e ligado ao HLAE")


class _Work:
    """Pasta temporária ao lado do destino, apagada no fim. Falha de disco vira uma mensagem clara."""

    def __enter__(self):
        try:
            OWN.parent.mkdir(parents=True, exist_ok=True)
            for old in OWN.parent.glob("baixando_*"):  # sobra de um download interrompido
                if time.time() - old.stat().st_mtime > 3600:
                    shutil.rmtree(old, ignore_errors=True)
            self.path = Path(tempfile.mkdtemp(prefix="baixando_", dir=OWN.parent))
        except OSError as e:
            raise GameError(f"Não consegui escrever em {OWN.parent}. Mova o programa para outra pasta, como a Área de "
                            f"Trabalho. ({e.strerror})") from e
        return self.path

    def __exit__(self, kind, error, _):
        shutil.rmtree(self.path, ignore_errors=True)
        if isinstance(error, (OSError, zipfile.BadZipFile)):
            raise GameError(f"Não consegui instalar em {OWN.parent}: {error}") from error


def _download(what, folder, report, start, end):
    """Baixa mostrando os MB e confere se é o arquivo original."""
    name, url, sha = what
    file = folder / "arquivo.zip"
    for attempt in range(3):
        try:
            digest, got, last = hashlib.sha256(), 0, 0.0
            with urllib.request.urlopen(url, timeout=30) as r, file.open("wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                while data := r.read(1 << 18):
                    f.write(data)
                    digest.update(data)
                    got += len(data)
                    if time.time() - last > 0.1:
                        last = time.time()
                        size = f" de {total / 1e6:.0f}" if total else ""
                        report(start + (end - start) * (got / total if total else 0.5),
                               f"Baixando o {name}: {got / 1e6:.0f}{size} MB")
            if total and got < total:
                raise ConnectionError("a conexão caiu no meio")
            break
        except OSError as e:
            if attempt == 2:
                raise GameError(f"Não consegui baixar o {name}. Verifique a internet. ({getattr(e, 'reason', e)})") from e
            report(start, f"A conexão falhou. Tentando de novo o {name}...")
            time.sleep(2)
    report(end, f"Conferindo o {name}...")
    if digest.hexdigest() != sha:
        raise GameError(f"O {name} baixado não confere com o original e foi descartado.")
    report(end, f"Instalando o {name}...", f"{name} baixado e conferido")
    return file
