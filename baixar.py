"""Baixa as demos das últimas partidas que ainda não vieram para o PC, direto dos servidores da Valve.

A lista das partidas mais recentes (umas 9) vem da Steam, pelo boiler-writter. Com a chave da pessoa, o histórico oficial
da Valve (GetNextMatchSharingCode) dá as mais antigas, sem depender de sites que demoram para atualizar."""
import base64
import bz2
import ctypes
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

import demos
import preparo
from game import GameError, is_running
from paths import ROOT

BOILER = ("leitor de partidas", "https://github.com/akiver/boiler-writter/releases/download/v1.7.0/boiler-writter-win-1.7.0.zip",
          "eda6ce361215c4c0427332e55811ffd621755b264ae7df0f5385ef5916331141")
TOOL = ROOT / "ferramentas" / "boiler"
FILES = ("boiler-writter.exe", "steam_api64.dll", "steam_appid.txt")
SAVED = ROOT / "partidas.json"
HISTORY = "https://api.steampowered.com/ICSGOPlayers_730/GetNextMatchSharingCode/v1?"
KEY_PAGE = "https://steamcommunity.com/dev/apikey"
CODE_PAGE = "https://help.steampowered.com/pt-br/wizard/HelpWithGameIssue/?appid=730&issueid=128"
PART = ".baixando"  # final do nome enquanto a demo não está completa: o programa e o CS2 não a veem
KEEP = 30 * 86400   # por quanto tempo, mais ou menos, a Valve guarda as demos
MANY = 5 * 2 ** 30  # acima disto em disco, pergunta antes
GROWS = 1.7         # quanto a demo cresce ao ser descompactada (o normal é 1,5)
LETTERS = "ABCDEFGHJKLMNOPQRSTUVWXYZabcdefhijkmnopqrstuvwxyz23456789"
URL = re.compile(r"https?://replay\d+\.valve\.net/730/(\d+)_(\d+)\.dem\.bz2")


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Match:
    id: int
    when: int       # segundos, como time.time()
    outcome: int    # número do resultado: é este, e não `id`, que está no nome e no endereço da demo
    token: int
    url: str        # "" se a Valve não disse onde está a demo
    name: str       # o mesmo que o CS2 dá
    raw: bytes      # o conteúdo do .info

    @property
    def code(self):
        """Código de compartilhamento: CSGO-xxxxx-xxxxx-xxxxx-xxxxx-xxxxx."""
        data = self.id.to_bytes(8, "little") + self.outcome.to_bytes(8, "little") + (self.token & 0xFFFF).to_bytes(2, "little")
        n, text = int.from_bytes(data, "big"), ""
        for _ in range(25):
            n, rest = divmod(n, len(LETTERS))
            text += LETTERS[rest]
        return "-".join(["CSGO", *(text[i:i + 5] for i in range(0, 25, 5))])


def decode(code):
    """(partida, resultado, token) de um código de compartilhamento."""
    if not re.fullmatch(rf"CSGO(-[{LETTERS}]{{5}}){{5}}", code):
        raise ValueError("código de partida inválido")
    n = 0
    for letter in reversed(code[4:].replace("-", "")):
        n = n * len(LETTERS) + LETTERS.index(letter)
    data = n.to_bytes(19, "big")[-18:]
    return tuple(int.from_bytes(data[a:b], "little") for a, b in ((0, 8), (8, 16), (16, 18)))


def read_match(raw):
    """A partida de um .info (CDataGCCStrike15_v2_MatchInfo); None se não der para ler."""
    try:
        fields = list(demos._fields(raw))
        one = dict(fields)
        server = dict(demos._fields(one.get(3, b"")))
        last = dict(demos._fields([v for f, v in fields if f in (4, 5)][-1]))
        url = last.get(3, b"")
        url = url.decode("ascii", "replace") if isinstance(url, bytes) else ""
        match, token, spot = one[1], server.get(2, 0), server.get(1, 0)
        if not URL.fullmatch(url):
            url = f"http://replay{spot}.valve.net/730/{last[1]:021d}_{token:010d}.dem.bz2" if spot and token else ""
        found = re.match(r"https?://replay(\d+)\.valve\.net/730/(\d+_\d+)", url)
        return Match(match, one.get(2, 0), last[1], token, url, f"match730_{found[2]}_{found[1]}.dem" if found else "", raw)
    except (IndexError, KeyError, TypeError, ValueError, AttributeError):
        return None


def id_of(path):
    """O número do resultado (Match.outcome) no nome que o CS2 dá à demo; None se for outra demo."""
    found = re.match(r"match730_(\d+)_\d+_\d+", Path(path).name)
    return int(found[1]) if found else None


# ---- o que fica guardado -----------------------------------------------------
class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _protect(data, back=False):
    """Cifra com a conta do Windows: copiada para outro PC, a chave não serve para nada."""
    crypt, kernel = ctypes.WinDLL("crypt32"), ctypes.WinDLL("kernel32")
    kernel.LocalFree.argtypes = ctypes.c_void_p,
    source, out = _Blob(len(data), ctypes.create_string_buffer(data, len(data))), _Blob()
    work = crypt.CryptUnprotectData if back else crypt.CryptProtectData
    if not work(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(out)):  # 1: sem janelas
        raise OSError("o Windows não abriu a chave guardada")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel.LocalFree(out.data)


class Saved:
    """partidas.json: as partidas que já vieram (pelo número do resultado), os códigos já conhecidos de cada conta e a chave do histórico."""

    def __init__(self, file=SAVED):
        self.file, self.lock = file, threading.RLock()
        self.done, self.codes, self.secret = set(), {}, ""
        try:
            saved = json.loads(file.read_text(encoding="utf8"))
            self.done = {int(x) for x in saved.get("baixadas", [])}
            self.codes = {str(k): [c for c in v if isinstance(c, str)] for k, v in saved.get("codigos", {}).items()}
            self.secret = str(saved.get("chave", ""))
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def write(self):
        with self.lock:
            data = {"baixadas": [str(x) for x in sorted(self.done)], "codigos": self.codes, "chave": self.secret}
            new = self.file.with_suffix(".tmp")
            new.write_text(json.dumps(data, indent=1), encoding="utf8")
            new.replace(self.file)

    def add(self, ids):
        """Marca partidas como já baixadas, para não voltarem depois de a demo ser apagada."""
        with self.lock:
            ids = {i for i in ids if i} - self.done
            if ids:
                self.done |= ids
                self.write()

    def keys(self):
        """(chave da Web API, código de autenticação); ("", "") se não houver."""
        try:
            key, code = json.loads(_protect(base64.b64decode(self.secret), back=True)) if self.secret else ("", "")
            return key, code
        except (OSError, ValueError):
            return "", ""

    def set_keys(self, key, code):
        with self.lock:
            self.secret = base64.b64encode(_protect(json.dumps([key, code]).encode())).decode() if key else ""
            self.write()


# ---- a lista de partidas -----------------------------------------------------
TROUBLE = {
    3: "A Steam não respondeu. Tente de novo em um minuto.",
    4: "O servidor do CS2 não respondeu. Se o CS2 estiver aberto, feche; senão, tente de novo em um minuto.",
    5: "A Steam pediu para ser reiniciada. Feche e abra a Steam e tente de novo.",
    6: "Abra a Steam, entre na sua conta e tente de novo.",
    7: "A Steam está offline. Conecte e tente de novo.",
}


def _install(say):
    if all((TOOL / f).exists() for f in FILES):
        return
    with preparo._Work() as temp:
        file = preparo._download(BOILER, temp, lambda _, text, done=None: say(text), 0, 1)
        TOOL.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(file) as z:
            for name in FILES:
                (TOOL / name).write_bytes(z.read(f"bin/{name}"))


def ask_steam(*match):
    """([partidas], steamid) da conta que está na Steam: as recentes ou, com (partida, resultado, token), só aquela.
    Levanta GameError; `error.code` é o código de saída do boiler-writter."""
    folder = Path(tempfile.mkdtemp(prefix="campath_partidas_"))
    try:
        out = folder / "partidas.bin"
        try:
            done = subprocess.run([str(TOOL / FILES[0]), str(out), *map(str, match)], cwd=TOOL, capture_output=True, text=True,
                                  errors="replace", timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
            code = done.returncode
        except subprocess.TimeoutExpired:
            code = 3
        except OSError as e:
            raise GameError(f"Não consegui abrir o leitor de partidas. O antivírus pode ter bloqueado a pasta {TOOL}. ({e.strerror})") from e
        if code not in (0, 8):  # 8: nenhuma partida
            error = GameError(TROUBLE.get(code, f"O leitor de partidas falhou (código {code})."))
            error.code = code
            raise error
        steamid = re.search(r"STEAMID:(\d+)", done.stdout)
        raw = out.read_bytes() if code == 0 else b""
        found = [read_match(v) for f, v in demos._fields(raw) if f == 4]
        return [m for m in found if m], steamid[1] if steamid else ""
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _next_code(key, auth, steamid, code):
    """O código da partida seguinte; None se esta é a última."""
    query = urllib.parse.urlencode(dict(key=key, steamid=steamid, steamidkey=auth, knowncode=code))
    with urllib.request.urlopen(HISTORY + query, timeout=20) as r:
        found = json.loads(r.read() or b"{}").get("result", {}).get("nextcode", "")
    return found if found.startswith("CSGO-") else None


def _history(saved, steamid, starts, say, cancel):
    """Anda pelo histórico da Valve e guarda os códigos novos. Devolve um aviso, ou None se deu tudo certo."""
    key, auth = saved.keys()
    known = saved.codes.setdefault(steamid, [])
    starts = [*known[-1:], *starts]
    try:
        for start in starts:
            code = start
            try:
                for _ in range(500):
                    if cancel.is_set():
                        raise Cancelled
                    code = _next_code(key, auth, steamid, code)
                    if not code or code in known:
                        return None
                    known.append(code)
                    say(f"Lendo o histórico da Valve: {len(known)} partidas...")
                    time.sleep(0.2)
                return None
            except urllib.error.HTTPError as e:
                if e.code == 412 and code == start:
                    continue  # essa partida não é desta conta: começa por outra
                if e.code == 403:
                    return "A Valve recusou a chave ou o código de autenticação do histórico. Confira na engrenagem."
                return f"O histórico da Valve não respondeu ({e.code}); as partidas mais antigas ficam para a próxima vez."
        return "Não achei uma partida sua para começar o histórico. Baixe uma demo pelo CS2 e tente de novo."
    except (OSError, ValueError):
        return "O histórico da Valve não respondeu; as partidas mais antigas ficam para a próxima vez."
    finally:
        del known[:-500]
        saved.write()


def _older(saved, steamid, have, say, cancel):
    """As partidas do histórico que faltam. O código não diz em que servidor está a demo: a Steam diz, uma por vez."""
    codes = [c for c in saved.codes.get(steamid, []) if decode(c)[1] not in have | saved.done]
    found, silent = [], 0
    for i, code in enumerate(codes, 1):
        if cancel.is_set():
            raise Cancelled
        say(f"Procurando as demos mais antigas: {i} de {len(codes)}...")
        match = decode(code)
        try:
            got = [m for m in ask_steam(*match)[0] if m.id == match[0]]
            silent = 0
            if got:
                found += got
            else:
                saved.add([match[1]])  # a Valve não a tem mais
        except GameError as e:
            if getattr(e, "code", 0) not in (3, 4):
                raise
            silent += 1
            if silent == 3:
                return found, "A Steam parou de responder; as outras partidas ficam para a próxima vez."
    return found, None


# ---- o download --------------------------------------------------------------
def _size(match):
    """Bytes a baixar; None se a demo não está no servidor."""
    try:
        with urllib.request.urlopen(urllib.request.Request(match.url, method="HEAD"), timeout=20) as r:
            return int(r.headers.get("Content-Length") or 0)
    except urllib.error.HTTPError as e:
        if e.code in (403, 404, 410):
            return None
        raise


def _fetch(match, folder, say, cancel):
    """Baixa e descompacta ao mesmo tempo. A demo só ganha o nome certo depois de completa."""
    part = folder / (match.name + PART)
    try:
        with urllib.request.urlopen(match.url, timeout=30) as r, part.open("wb") as f:
            total, got, last = int(r.headers.get("Content-Length") or 0), 0, 0.0
            unzip = bz2.BZ2Decompressor()
            while data := r.read(1 << 18):
                if cancel.is_set():
                    raise Cancelled
                got += len(data)
                while data:
                    if unzip.eof:  # o arquivo pode ter vários blocos em seguida
                        unzip = bz2.BZ2Decompressor()
                    f.write(unzip.decompress(data))
                    data = unzip.unused_data
                if time.time() - last > 0.2:
                    last = time.time()
                    say(f"{got / 1e6:.0f}" + (f" de {total / 1e6:.0f}" if total else "") + " MB")
        if not unzip.eof or total and got < total:
            raise ConnectionError("a conexão caiu no meio")
        with part.open("rb") as f:
            if f.read(7) != b"PBDEMS2":
                raise ValueError("o arquivo não é uma demo do CS2")
        (folder / (match.name + ".info")).write_bytes(match.raw)
        part.replace(folder / match.name)
    finally:
        part.unlink(missing_ok=True)


def run(folder, saved, say, confirm, ready, cancel):
    """Baixa tudo o que falta para `folder`. `say(texto)` conta o andamento, `confirm(quantas, bytes)` responde se pode
    baixar muita coisa e `ready()` avisa que chegou mais uma. Devolve (quantas vieram, [avisos])."""
    if is_running("cs2.exe"):
        raise GameError("Feche o CS2 para procurar as partidas: a Steam só responde a um programa de cada vez.")
    notes = []
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("match730_*.dem" + PART):  # sobra de um download interrompido
        old.unlink(missing_ok=True)
    saved.add(id_of(p) for p in folder.glob("*.dem"))
    _install(say)
    say("Perguntando à Steam as últimas partidas...")
    matches, steamid = ask_steam()
    if saved.keys()[0] and steamid:
        local = [read_match(p.read_bytes()) for p in folder.glob("*.dem.info")]
        recent = [m for m in (*local, *matches) if m and m.when > time.time() - KEEP]
        starts = list(dict.fromkeys(m.code for m in sorted(recent, key=lambda m: m.id)))
        notes.append(_history(saved, steamid, starts[:20], say, cancel))
        older, note = _older(saved, steamid, {m.outcome for m in matches}, say, cancel)
        matches += older
        notes.append(note)

    wanted, late, size = [], 0, 0
    say("Conferindo quais faltam...")
    for m in sorted({m.id: m for m in matches}.values(), key=lambda m: m.id):  # a mais nova por último: os cards seguem a data do download
        if cancel.is_set():
            raise Cancelled
        if m.outcome in saved.done:
            continue
        try:
            bytes_ = _size(m) if m.url else None
        except OSError:
            bytes_ = 0  # o servidor falhou agora; o download tenta de novo
        if bytes_ is None:
            if m.when > time.time() - 86400:
                late += 1  # acabou há pouco: a Valve ainda vai publicar
            else:
                saved.add([m.outcome])
            continue
        wanted.append(m)
        size += bytes_
    if late:
        notes.append(f"{late} partida{'s' * (late > 1)} recente{'s' * (late > 1)} ainda sem demo na Valve: tente mais tarde.")
    need = size * GROWS
    if wanted and need + 2 ** 30 > shutil.disk_usage(folder).free:
        raise GameError(f"Faltam {len(wanted)} demos, cerca de {need / 2 ** 30:.0f} GB, e não há espaço no disco do CS2. "
                        "Apague algumas e tente de novo.")
    if wanted and need > MANY and not confirm(len(wanted), need):
        raise Cancelled

    came, failed = 0, 0
    for i, m in enumerate(wanted, 1):
        for attempt in range(3):
            if cancel.is_set():
                raise Cancelled
            try:
                _fetch(m, folder, lambda text: say(f"Baixando a demo {i} de {len(wanted)}: {text}"), cancel)
                saved.add([m.outcome])
                came += 1
                ready()
                break
            except (OSError, ValueError, EOFError) as e:
                if getattr(e, "errno", None) == 28:
                    raise GameError(f"O disco do CS2 encheu. {came} de {len(wanted)} demos foram baixadas.") from e
                if attempt == 2:
                    failed += 1
                elif cancel.wait(2):
                    raise Cancelled from e
    if failed:
        notes.append(f"{failed} não baixa{'ram' if failed > 1 else 'ou'}: clique de novo para tentar.")
    return came, [n for n in notes if n]
