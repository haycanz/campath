"""Abre o CS2 pelo HLAE e manda comandos para o console do jogo (netcon)."""
import ctypes
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import winreg
from ctypes import wintypes
from pathlib import Path

import numpy as np
import psutil

import graphics
from camera import FAKE_POV
from demo import TICKRATE
from sound import Mute

PORT = 29731
FAKE_SCREEN = 1280, 960, 240  # largura, altura e Hz do CS2 em tudo que é fake POV, sempre em tela cheia
BLUR_FPS = 960    # quadros por segundo gravados nas transições; com menos, o borrão mostra cópias da imagem
SOFT_FPS = 240     # o mesmo nos clipes que entram no POV
SOFT = 0.05        # segundos da fusão entre o corpo do jogador e a visão dele
BLUR_TIME = 0.5   # segundos que o borrão das transições leva para crescer antes da fusão e para sumir depois
BLUR = 0.9        # borrão na troca de mapa, em quadros do vídeo; as pontas pesam menos, então parece metade disso
RUSH_TIME = 0.08  # segundos de borrão em cada salto da câmera, no estilo GTA
SWAP_BLUR = 0.032 # segundos de borrão, nas transições, quando o corpo do jogador vira a visão dele
SWAP_TIME = 0.08  # segundos que o borrão leva para crescer e sumir em volta dessa troca
CROSSHAIR = dict(style="cl_crosshairstyle", length="cl_crosshair_length", thickness="cl_crosshair_thickness",
                 gap="cl_crosshair_gap", outline="cl_crosshair_drawoutline", dot="cl_crosshairdot", t="cl_crosshair_t",
                 recoil="cl_crosshair_recoil", r="cl_crosshaircolor_r", g="cl_crosshaircolor_g",
                 b="cl_crosshaircolor_b", a="cl_crosshaircolor_a")
# o que só as miras importadas por código mudam; opções que este CS2 não tiver ficam de fora
CROSSHAIR_MORE = dict(outline_r="cl_crosshairoutline_r", outline_g="cl_crosshairoutline_g", outline_b="cl_crosshairoutline_b",
                      outline_a="cl_crosshairoutline_a", spread="cl_crosshair_dynamic_spread_limit",
                      split="cl_crosshair_dynamic_splitdist", inner="cl_crosshair_dynamic_splitalpha_innermod",
                      outer="cl_crosshair_dynamic_splitalpha_outermod", ratio="cl_crosshair_dynamic_maxdist_splitratio",
                      screen="cl_crosshair_screen_height")
AIM_LINES = [*CROSSHAIR.values(), *CROSSHAIR_MORE.values()]
# opções que o programa muda durante a sessão; os valores do usuário são lidos ao abrir a primeira demo
SAVED = ["spec_show_xray", "cl_show_observer_crosshair", *AIM_LINES]
DEMO_AIM, MY_AIM, NO_AIM = "Ver mira dos jogadores na demo", "Minha mira do CS2", "Sem mira"


def _aim(style=4, length=0, thickness=1, gap=0, outline=0, dot=0, t=0, color=(255, 255, 255)):
    return dict(style=style, length=length, thickness=thickness, gap=gap, outline=outline, dot=dot, t=t,
                recoil=0, r=color[0], g=color[1], b=color[2], a=255)


GREEN, CYAN = (0, 255, 0), (0, 255, 255)
AIMS = {  # miras comuns em fragmovies
    "Ponto branco": _aim(6, thickness=2, dot=1),
    "Ponto verde com contorno": _aim(6, thickness=2, dot=1, outline=1, color=GREEN),
    "Cruz pequena branca": _aim(length=3, gap=1),
    "Cruz pequena verde": _aim(length=3, gap=1, color=GREEN),
    "Cruz pequena ciano": _aim(length=3, gap=1, color=CYAN),
    "Cruz fechada branca": _aim(length=4),
    "Cruz clássica verde": _aim(length=5, gap=3, color=GREEN),
    "Cruz verde com contorno": _aim(length=5, thickness=2, gap=3, outline=1, color=GREEN),
    "Cruz ciano com ponto": _aim(length=5, gap=4, dot=1, color=CYAN),
    "Mira em T branca": _aim(length=5, gap=2, t=1),
    "Círculo ciano com ponto": _aim(3, length=8, gap=2, dot=1, color=CYAN),
}
# o x-ray fica desligado por três caminhos: a opção do jogo, o brilho em si e os nomes através da parede
XRAY_OFF = ("spec_show_xray 0", "r_csgo_enable_glows 0", "cl_drawhud_force_teamid_overhead -1")
FIT = 24            # ticks perto dos olhos em que o campath segue a visão medida no CS2
SEEN = re.compile(r"setpos\S* (-?[\d.]+) (-?[\d.]+) (-?[\d.]+)\s*;\s*setang\S* (-?[\d.]+) (-?[\d.]+)")
# A demo não guarda a queda do corpo e a física do jogo muda um pouco a cada vez, então só dá para mirar nele ao vivo. O
# campath segue mandando no lugar da câmera e no zoom; aqui a direção vai, com suavidade, para o tronco do corpo.
BODY_SCRIPT = '''{
const ID = "%s", FROM = %d, TO = %d, FREE = %d, SMOOTH = 0.16;
let player = -1, spot = null, last = null, turn = [0, 0], speed = [0, 0];
const wrap = a => ((a + 180) %% 360 + 360) %% 360 - 180;
const find = () => {
  for (let i = 0; i <= mirv.getHighestEntityIndex(); i++) {
    const e = mirv.getEntityFromIndex(i);
    if (e && e.isPlayerController() && String(e.getSteamId()) === ID) return i;
  }
  return -1;
};
const torso = () => {
  const c = player < 0 ? null : mirv.getEntityFromIndex(player);
  if (!c || !c.isPlayerController()) { player = find(); return null; }
  const e = mirv.getEntityFromIndex(mirv.getHandleEntryIndex(c.getPlayerPawnHandle()));
  if (!e || !e.isPlayerPawn()) return null;
  const p = ["c4", "eholster", "knife"].map(n => e.getAttachment(n)).filter(a => a).map(a => a.position);
  if (!p.length) return null;
  return ["x", "y", "z"].map(k => p.reduce((s, v) => s + v[k], 0) / p.length);
};
mirv.onCViewRenderSetupView = e => {
  const tick = mirv.getDemoTick(), v = e.currentView;
  if (tick < FROM || tick > TO) { last = null; spot = null; turn = [0, 0]; speed = [0, 0]; return; }
  spot = torso() || spot;  // se o jogo recolhe o corpo, segue mirando onde ele ficou
  const dt = last === null ? 0 : Math.min(0.1, Math.max(0, e.curTime - last));
  last = e.curTime;
  if (!spot) return;
  const x = spot[0] - v.x, y = spot[1] - v.y, z = spot[2] - v.z;
  const goal = [-Math.atan2(z, Math.hypot(x, y)) * 180 / Math.PI - v.rX, wrap(Math.atan2(y, x) * 180 / Math.PI - v.rY)];
  const w = 2 / SMOOTH, k = Math.exp(-w * dt);
  for (let i = 0; i < 2; i++) {  // mola sem balanço: chega ao corpo sem tranco e sem passar do ponto
    const off = turn[i] - goal[i], move = (speed[i] + w * off) * dt;
    speed[i] = (speed[i] - w * move) * k;
    turn[i] = goal[i] + (off + move) * k;
  }
  const part = Math.min(1, (TO - tick) / FREE);  // nas transições, solta o corpo aos poucos
  return { rX: v.rX + part * turn[0], rY: v.rY + part * turn[1] };
};
mirv.message("corpo pronto\\n");
}'''
# Corta os freeze times na demo inteira. Não dá para agendar os saltos com mirv_cmd: ao avançar pela barra, o HLAE executa
# os comandos de todos os ticks atravessados, e a demo voltaria a um freeze time antigo. Aqui só conta onde ela está agora.
# Saltar do meio da apresentação dos times (começo e troca de lado) prende a tela nela. Por isso o salto sai um pouco antes
# de o freeze time começar; quem cai no meio dela pela barra vai para o fim dela, espera acabar e só então salta.
FREEZE_SCRIPT = '''{
const FREEZES = %s;
let asked = 0, goal = 0;
mirv.onCViewRenderSetupView = () => {
  const tick = mirv.getDemoTick(), now = Date.now();
  const f = FREEZES.find(([start, end]) => tick >= start - 32 && tick < end - 16);
  if (!f) { goal = 0; return; }
  const [start, end, intro] = f, inside = tick >= start && tick < intro + 16;
  if (inside && tick >= intro - 24) return;  // a apresentação está acabando
  const to = inside ? intro - 16 : end - 8;
  if (to === goal && now - asked < 3000) return;  // o salto já foi pedido
  asked = now;
  goal = to;
  mirv.exec("demo_gototick " + to);
};
mirv.message("freeze pronto\\n");
}'''
# O aviso "A bomba foi armada" some pela hora da demo: se ela volta no tempo com ele na tela, ele fica preso. Por isso é
# escondido a cada salto e só reaparece quando a bomba é armada dentro do clipe, que é quando o jogo o refaz.
HIDE_ALERT = "mirv_panorama panelStyle panelClassName=CSGOHudHintText panelCssClass=high-priority visibility=collapse"
SHOW_ALERT = "mirv_panorama panelStyle panelClassName=CSGOHudHintText panelCssClass=high-priority reset=visibility"
NO_SCRIPT = "mirv.onCViewRenderSetupView = undefined;"
PRINT_LINE = re.compile(r"^[Yn] [Yn] (\d+) : (-?\d+)", re.M)


class GameError(Exception):
    pass


def steam_dir():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return Path(winreg.QueryValueEx(k, "SteamPath")[0])
    except OSError:
        return Path(r"C:\Program Files (x86)\Steam")


def user_cfg():
    """Pasta com as configurações do CS2 da conta que está na Steam (ou da última usada)."""
    users, account = steam_dir() / "userdata", 0
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess") as k:
            account = winreg.QueryValueEx(k, "ActiveUser")[0]
    except OSError:
        pass
    if account:
        folder = users / str(account) / "730" / "local" / "cfg"
        return folder if folder.is_dir() else None
    found = [f.parent for f in users.glob("*/730/local/cfg/cs2_video.txt")]
    return max(found, key=lambda f: (f / "cs2_video.txt").stat().st_mtime, default=None)


def find_cs2():
    steam = steam_dir()
    libs = [steam]
    vdf = steam / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        text = vdf.read_text(encoding="utf8", errors="replace")
        libs += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', text)]
    for lib in libs:
        exe = lib / "steamapps/common/Counter-Strike Global Offensive/game/bin/win64/cs2.exe"
        if exe.exists():
            return exe
    return None


def ffmpeg_of(folder):
    ini = folder / "ffmpeg" / "ffmpeg.ini"
    found = re.search(r"^Path=(.+)$", ini.read_text(errors="replace"), re.M) if ini.exists() else None
    exe = Path(found[1].strip()) if found else folder / "ffmpeg" / "bin" / "ffmpeg.exe"
    return exe if exe.exists() else None


def is_running(name):
    if name.lower() == "cs2.exe":  # os servidores dedicados usam o mesmo .exe e não atrapalham
        return any(_is_game(p) for p in psutil.process_iter(["name"]))
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/NH"], capture_output=True, text=True,
                         errors="replace", creationflags=subprocess.CREATE_NO_WINDOW).stdout
    return name.lower() in out.lower()


def _is_game(process):
    """É o CS2 de jogar, e não um servidor? Na dúvida, sim."""
    if (process.info["name"] or "").lower() != "cs2.exe":
        return False
    try:
        return "-dedicated" not in process.cmdline()
    except psutil.NoSuchProcess:  # fechou agora
        return False
    except psutil.Error:
        return True


def own_games():
    """Os processos do CS2 abertos por este programa, reconhecidos pela porta na linha de comando."""
    found = []
    for process in psutil.process_iter(["name"]):
        try:
            if (process.info["name"] or "").lower() == "cs2.exe" and str(PORT) in process.cmdline():
                found.append(process)
        except psutil.Error:  # fechou agora, ou é de outro usuário
            pass
    return found


def window_of(name):
    """A janela visível desse programa; None se não houver."""
    user, kernel, found = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32"), []
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, wintypes.LPDWORD
    kernel.CloseHandle.argtypes = wintypes.HANDLE,

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window, _):
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(pid))
        process = user.IsWindowVisible(wintypes.HWND(window)) and kernel.OpenProcess(0x1000, False, pid)  # só consulta
        if process:
            text, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            if kernel.QueryFullProcessImageNameW(process, 0, text, ctypes.byref(size)) and Path(text.value).name.lower() == name:
                found.append(window)
            kernel.CloseHandle(process)
        return not found
    user.EnumWindows(look, 0)
    return found[0] if found else None


FLAGS = dict(capture_output=True, text=True, errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)


def _probe(ffmpeg, video):
    """(quantidade de quadros, tem som?, (largura, altura))"""
    out = subprocess.run([str(ffmpeg), "-hide_banner", "-i", str(video), "-map", "0:v", "-c", "copy", "-f", "null", "-"],
                         **FLAGS).stderr
    frames = re.findall(r"frame=\s*(\d+)", out)
    if not frames:
        raise GameError("Não consegui ler a gravação:\n" + out[-400:])
    size = re.search(r"Video:.*?\b(\d{2,5})x(\d{2,5})\b", out)
    return int(frames[-1]), "Audio:" in out, (int(size[1]), int(size[2]))


def _blurred(i, name, total, fps, samples, windows):
    """Filtro do FFmpeg: a entrada `i`, gravada a `fps * samples`, vira `total` quadros a `fps`, com saída `name`.

    `windows` são trechos (início, fim, quadros somados), em segundos: neles cada quadro é a média dos vizinhos.
    """
    pieces, now = [], 0
    for start, end, mix in sorted(windows):
        a, b = max(now, round(start * fps)), min(total, round(end * fps))
        if b > a and mix > 1:
            pieces += [(now, a, 1)] * (a > now) + [(a, b, mix)]
            now = b
    pieces += [(now, total, 1)] * (total > now)
    graph = [f"[{i}:v]split={len(pieces)}" + "".join(f"[{name}i{k}]" for k in range(len(pieces)))]
    for k, (a, b, mix) in enumerate(pieces):
        if mix == 1:
            cut = f"trim=start_frame={a * samples}:end_frame={b * samples},setpts=PTS-STARTPTS"
        else:  # a média fica centrada no quadro, para a imagem não atrasar em relação ao trecho nítido
            first = max(0, a * samples - mix // 2)
            cut = (f"trim=start_frame={first}:end_frame={b * samples + mix},setpts=PTS-STARTPTS,"
                   f"tmix=frames={mix},tpad=stop={mix}:stop_mode=clone,trim=start_frame={a * samples + mix // 2 - first},"
                   f"setpts=PTS-STARTPTS")
        graph.append(f"[{name}i{k}]{cut},framestep={samples},trim=end_frame={b - a},fps={fps},settb=1/{fps},setpts=N[{name}o{k}]")
    graph.append("".join(f"[{name}o{k}]" for k in range(len(pieces)))
                 + f"concat=n={len(pieces)}:v=1,fps={fps},format=yuv420p,settb=1/{fps},setpts=N[{name}]")
    return ";".join(graph)


def _find_swap(ffmpeg, video, guess, rate):
    """Instante em que o jogo troca o corpo do jogador pela visão dele, achado na gravação perto de `guess`.

    É o maior salto de um quadro para o outro em relação aos vizinhos. Sem um salto claro, vale o calculado.
    """
    first, w, h = max(0, round((guess - 0.25) * rate)), 96, 54
    out = subprocess.run([str(ffmpeg), "-v", "error", "-i", str(video), "-vf",
                          f"trim=start_frame={first}:end_frame={first + round(0.5 * rate)},scale={w}:{h},format=gray",
                          "-fps_mode", "passthrough", "-f", "rawvideo", "-"], capture_output=True,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    frames = np.frombuffer(out[:len(out) // (w * h) * w * h], "u1").reshape(-1, h, w).astype(float)
    if len(frames) < 12:
        return guess
    jump = np.abs(np.diff(frames, axis=0)).mean((1, 2))
    around = np.array([np.median(jump[max(0, i - 6):i + 7]) for i in range(len(jump))])
    ratio = jump / (around + 0.3)
    best = int(ratio.argmax())
    # com a câmera girando o salto é menor, mas continua sendo o único
    others = np.delete(ratio, range(max(0, best - 2), min(len(ratio), best + 3)))
    alone = ratio[best] > 1.5 and ratio[best] > 1.25 * others.max()
    return (first + best + 1) / rate if ratio[best] > 2.5 or alone else guess


def _soft_window(seconds, rate):
    return seconds - SOFT, seconds + SOFT, max(2, round(SOFT * rate))


def _ramp(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def _exposure(total, fps, samples, blend, swap):
    """Para cada quadro do vídeo, [(quadro da gravação, peso)]. Um item só = quadro nítido.

    `blend(t)` diz quanto do borrão da troca de mapa vale em cada instante, de 0 a 1; `swap` é o instante em que o corpo do
    jogador vira a visão dele. O borrão cresce e some aos poucos, e o meio da exposição pesa mais que as pontas.
    """
    out = []
    for k in range(total):
        width = BLUR * samples * float(blend(k / fps))
        if swap is not None:
            width = max(width, SWAP_BLUR * fps * samples * float(_ramp(1 - abs(k / fps - swap) / SWAP_TIME)))
        reach = int(width / 2)
        i = np.arange(-reach, reach + 1)
        w = 1 + np.cos(2 * np.pi * i / max(width, 1))
        i, w = (i + k * samples, w) if reach and samples > 1 else (np.array([k * samples]), np.ones(1))
        ok = (i >= 0) & (i < total * samples)
        out.append(list(zip(i[ok].tolist(), (w[ok] / w[ok].sum()).tolist())))
    return out


LIGHT = (np.arange(256) / 255).astype("f4") ** 2.2                                 # brilho gravado -> luz
SHADE = np.round(255 * (np.arange(65536) / 65535) ** (1 / 2.2)).astype("u1")       # luz -> brilho


def _exposed(ffmpeg, video, size, samples, plan):
    """Gera os quadros de `plan` (ver _exposure) em yuv420p. A média é feita em luz, como numa câmera: os brilhos não apagam."""
    w, h = size
    luma, length = w * h, w * h * 3 // 2
    uses = {}
    for k, mix in enumerate(plan):
        for i, weight in mix:
            uses.setdefault(i, []).append((k, weight))
    # só passam pelo programa os quadros usados: 1 a cada `samples` e todos os dos trechos com borrão
    spans, wide = [], [(mix[0][0], mix[-1][0]) for mix in plan if len(mix) > 1]
    for a, b in wide:
        if spans and a <= spans[-1][1] + samples:
            spans[-1][1] = max(b, spans[-1][1])
        else:
            spans.append([a, b])
    keep = "+".join([f"not(mod(n,{samples}))", *(f"between(n,{a},{b})" for a, b in spans)])
    read = subprocess.Popen([str(ffmpeg), "-v", "error", "-i", str(video), "-map", "0:v", "-vf", f"select='{keep}'",
                             "-fps_mode", "passthrough", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        sums, k = {}, 0
        for i in range(plan[-1][-1][0] + 1):
            if i % samples and not any(a <= i <= b for a, b in spans):
                continue
            data = read.stdout.read(length)
            if len(data) < length:
                raise GameError("Não consegui ler a gravação da transição até o fim.")
            for at, weight in uses.get(i, ()):
                if len(plan[at]) == 1:
                    sums[at] = data
                    continue
                frame = np.frombuffer(data, "u1")
                if at not in sums:
                    sums[at] = np.zeros(length, "f4")
                sums[at][:luma] += np.float32(weight) * LIGHT[frame[:luma]]
                sums[at][luma:] += np.float32(weight) * frame[luma:]
            while k < len(plan) and plan[k][-1][0] <= i:
                made = sums.pop(k)
                if not isinstance(made, bytes):
                    made = np.concatenate([SHADE[np.minimum(made[:luma] * 65535 + 0.5, 65535).astype("u2")],
                                           np.clip(made[luma:] + 0.5, 0, 255).astype("u1")]).tobytes()
                yield made
                k += 1
    finally:
        read.kill()
        read.stdout.close()
        read.wait()


def join(ffmpeg, first, second, video, fps, samples, fade, swaps=(None, None), rushes=((), ()), intro=None):
    """Emenda dois vídeos gravados a `fps * samples`: fusão de `fade` segundos, com borrão de movimento em volta dela.

    `swaps` é o instante de cada vídeo em que o corpo do jogador vira a visão dele; `rushes`, os dos saltos da câmera.
    `intro` é um vídeo já em `fps`, que entra antes de tudo com um corte seco.
    """
    parts, over = (first, second), max(1, round(fade * fps))
    probes = [_probe(ffmpeg, part) for part in parts]
    totals, sizes = [n // samples for n, *_ in probes], [size for *_, size in probes]
    if min(totals) <= over:
        raise GameError("A gravação de um dos lados da transição saiu curta demais.")
    if sizes[0] != sizes[1]:
        raise GameError("Os dois lados da transição foram gravados em tamanhos diferentes.")
    opening, before = (), None
    if intro:
        count, sound, size = _probe(ffmpeg, intro)
        if size != sizes[0]:
            raise GameError("Os trechos da transição foram gravados em tamanhos diferentes.")
        opening, before = _exposed(ffmpeg, intro, size, 1, [[(k, 1.0)] for k in range(count)]), (count / fps, sound)
    fade, seconds = over / fps, [n / fps for n in totals]
    swaps = [None if swap is None else _find_swap(ffmpeg, part, swap, fps * samples) for swap, part in zip(swaps, parts)]
    rushing = lambda t, i: max([0.0, *(float(_ramp(1.5 - abs(t - at) / RUSH_TIME)) for at in rushes[i])])
    plans = [_exposure(totals[0], fps, samples, lambda t: max(rushing(t, 0), _ramp((t - seconds[0] + fade + BLUR_TIME) / BLUR_TIME)),
                       swaps[0]),
             _exposure(totals[1], fps, samples, lambda t: max(rushing(t, 1), _ramp((fade + BLUR_TIME - t) / BLUR_TIME)), swaps[1])]
    a, b = (_exposed(ffmpeg, part, sizes[0], samples, plan) for part, plan in zip(parts, plans))
    args = [str(ffmpeg), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", "{}x{}".format(*sizes[0]),
            "-r", str(fps), "-i", "-"]
    if all(sound for _, sound, _ in probes) and (not before or before[1]):
        sounds = f"[1:a]atrim=0:{seconds[0]:.4f}[c];[2:a]atrim=0:{seconds[1]:.4f}[d];[c][d]acrossfade=d={fade:.4f}"
        if before:
            sounds += f"[e];[3:a]atrim=0:{before[0]:.4f}[i];[i][e]concat=n=2:v=0:a=1"
        args += ["-i", str(first), "-i", str(second), *(["-i", str(intro)] if before else []), "-filter_complex", sounds + "[s]",
                 "-map", "0:v", "-map", "[s]", "-c:a", "aac", "-b:a", "192k"]
    with tempfile.TemporaryFile() as errors:
        write = subprocess.Popen([*args, "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
                                  "-movflags", "+faststart", str(video)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                 stderr=errors, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            for frame in opening:
                write.stdin.write(frame)
            for k in range(totals[0] + totals[1] - over):
                step = k - (totals[0] - over)
                if step < 0:
                    frame = next(a)
                elif step < over:  # um mapa vira o outro devagar no começo e no fim
                    x, one, two = float(_ramp((step + 1) / (over + 1))), *(np.frombuffer(next(p), "u1") for p in (a, b))
                    frame = np.round(one * np.float32(1 - x) + two * np.float32(x)).astype("u1").tobytes()
                else:
                    frame = next(b)
                write.stdin.write(frame)
            write.stdin.close()
        except OSError:  # o FFmpeg parou; o motivo está em `errors`
            pass
        except BaseException:
            write.kill()
            raise
        finally:
            if intro:
                opening.close()
            a.close()
            b.close()
            failed = write.wait()
        errors.seek(0)
        if failed:
            raise GameError("O FFmpeg não conseguiu emendar a transição:\n" + errors.read().decode(errors="replace")[-400:])


# partes do killfeed que podem mudar de cor: chave -> (nome na janela, cor parecida com a do jogo)
FEED = {"border": ("Contorno", "#e10000"), "killer": ("Nome de quem matou", "#6f9ce6"), "victim": ("Nome de quem morreu", "#eabe54"),
        "icons": ("Arma e ícones", "#ffffff"), "back": ("Fundo", "#000000")}


def feed_lines(feed):
    """Comandos que pintam o killfeed. `feed` tem as cores escolhidas (#rrggbb) e `opacity`, a do fundo em %; o resto volta ao normal."""
    def rgba(key, alpha=255):
        return " ".join(map(str, (*bytes.fromhex(feed[key][1:]), alpha))) if key in feed else "default"

    def paint(panel, style, key):
        return f"mirv_panorama panelStyle {panel} " + (f"{style}={feed[key]}" if key in feed else f"reset={style}")
    inside = "parentCssClass=DeathNoticeContent panelId="
    # o contorno e o fundo são os da kill em destaque, a do jogador do clipe
    return [f"mirv_deathmsg colors border {rgba('border')}",
            f"mirv_deathmsg colors backgroundLocal {rgba('back', round(2.55 * feed.get('opacity', 85)))}",
            paint(inside + "Attacker", "color", "killer"), paint(inside + "Victim", "color", "victim"),
            paint("panelCssClass=DeathNoticeIcon", "wash-color", "icons")]


def feed_schedule(feed, clip):
    """Pinta de novo durante o clipe, em pares (tick, comando): ao saltar na demo o jogo refaz os avisos, um pouco depois do salto."""
    first = [p.start_tick for p in clip.parts] or [clip.start_tick]
    ticks = {t + d for t in first for d in (-24, 2)} | {k.tick - d for k in clip.kills or [] for d in (16, 2)}
    return [(max(1, t), line) for t in sorted(ticks) for line in feed_lines(feed)[2:]]


def alert_schedule(plants, clip):
    """Pares (tick, comando) que mostram o aviso da bomba nos trechos em que ela é armada; ver HIDE_ALERT."""
    parts = clip.parts or [clip]
    shown = [(t, SHOW_ALERT) for t in plants if any(p.start_tick - TICKRATE < t <= p.end_tick for p in parts)]
    return [(p.start_tick - 8, HIDE_ALERT) for p in parts[1:]] + shown


def round_schedule(feed, rounds):
    """Para a demo inteira, em que se salta à vontade pela barra: a cada round, tira o aviso da bomba que ficou preso e repinta o killfeed."""
    return [(max(1, t), line) for t in sorted(rounds) for line in (HIDE_ALERT, *feed_lines(feed)[2:])]


class Game:
    def __init__(self, hlae, cs2):
        self.hlae, self.cs2 = Path(hlae), Path(cs2)
        self.following = True  # pode haver um script de mira no corpo ligado; ver _follow_body
        self.skipping = False  # o script que corta os freeze times está ligado? ver skip_freezes
        self.sock = None
        self.lock = threading.RLock()
        self.bar_hidden = False  # a demo foi aberta sem a barra de controle?
        self.originals = None
        self.feed = {}           # cores do killfeed; ver feed_lines
        self.demo_path = None    # demo carregada no jogo
        self.fake_pov = ""       # steamid do jogador do mirv_pov com que a demo foi carregada; "" = demo normal
        self.match_end = 1 << 30  # fim da partida nessa demo (Demo.match_end); quem abre a demo informa
        self.plants = []         # ticks em que a bomba foi armada nessa demo; quem abre a demo informa
        self.spoiled = False     # a demo já passou do fim da partida?
        self.opened = None       # (largura, altura, gráficos, Hz) com que o CS2 foi aberto por esta sessão
        self.mute = Mute(lambda: is_running("cs2.exe"))

    # ---- inicialização -------------------------------------------------
    @property
    def full(self):
        """O CS2 está aberto em tela cheia, do jeito do fake POV?"""
        return bool(self.opened and self.opened[3])

    def show(self):
        """Traz o CS2 para a frente. Em tela cheia ele se minimiza ao perder o foco, e minimizado não grava."""
        window = window_of("cs2.exe")
        if window:
            user = ctypes.WinDLL("user32")
            if user.IsIconic(wintypes.HWND(window)):
                user.ShowWindow(wintypes.HWND(window), 9)  # SW_RESTORE
            user.SetForegroundWindow(wintypes.HWND(window))

    def launch(self, width=1920, height=1080, hertz=0, look=None, log=print):
        """`look` são os gráficos escolhidos: (opções, brilho em %, contraste); None usa os do CS2 do usuário.
        Com `hertz`, abre em tela cheia nessa taxa; sem, em janela sem borda."""
        wanted = (width, height, look, hertz)
        if self.connect():
            if self.opened == wanted:
                self.mute.start()
                log("CS2 já estava aberto pelo programa; reutilizando.")
                return
            log(f"Reabrindo o CS2 em tela cheia ({width}x{height}, {hertz} Hz) para o fake POV..." if hertz and not self.full
                else "Reabrindo o CS2 com os gráficos escolhidos...")
            self.quit()
        if is_running("cs2.exe"):
            raise GameError("O CS2 já está aberto sem o HLAE. Feche o jogo e tente de novo.")
        dll = self.hlae.parent / "x64" / "AfxHookSource2.dll"
        if not dll.exists():
            raise GameError(f"Não encontrei {dll}. Atualize o HLAE.")
        if not is_running("steam.exe"):
            log("Abrindo a Steam...")
            subprocess.Popen([str(steam_dir() / "steam.exe"), "-silent"])
            self._wait_steam()
        # perfil separado e sem nuvem da Steam: nada do que mudar aqui chega às configurações do usuário
        options, light, contrast = look or (None, None, None)
        profile = graphics.prepare(user_cfg(), options, width, height, hertz)
        window = f"-fullscreen -refresh {hertz}" if hertz else "-sw -noborder"
        cmdline = (f"-steam -insecure -afxDisableSteamStorage +sv_lan 1 -console -novid {window} -w {width} -h {height} "
                   f"-netconport {PORT} -afxFixNetCon")
        if look:
            cmdline += (f" +r_fullscreen_gamma {graphics.percent_gamma(light):g}"
                        f" +r_player_visibility_mode {graphics.CONTRAST[contrast]}")
        args = [str(self.hlae), "-noConfig", "-customLoader", "-noGui", "-autoStart",
                "-hookDllPath", str(dll), "-programPath", str(self.cs2), "-cmdLine", cmdline]
        for env in (f"SteamPath={steam_dir()}", "SteamClientLaunch=1", "SteamGameId=730",
                    "SteamAppId=730", "SteamOverlayGameId=730", f"USRLOCALCSGO={profile}"):
            args += ["-addEnv", env]
        log("Abrindo o CS2 pelo HLAE...")
        self.mute.start()
        if subprocess.run(args, cwd=self.hlae.parent).returncode:
            raise GameError("O HLAE não conseguiu abrir o CS2.")
        deadline = time.time() + 180
        while not self.connect():
            if time.time() > deadline:
                raise GameError("O CS2 não respondeu em 3 minutos.")
            time.sleep(1)
        self.opened = wanted
        log("CS2 conectado.")

    def quit(self):
        """Fecha o CS2 aberto pelo programa, para abrir de novo com outras opções."""
        if self.connect():
            try:
                self.command("quit", wait=1)
            except GameError:
                pass  # a conexão cai quando ele fecha
        with self.lock:
            if self.sock:
                self.sock.close()
            self.sock = self.demo_path = self.originals = self.opened = None
        deadline = time.time() + 40
        while is_running("cs2.exe"):
            if time.time() > deadline:
                raise GameError("O CS2 não fechou. Feche o jogo e tente de novo.")
            time.sleep(0.5)
        self.mute.stop()

    def _wait_steam(self):
        deadline = time.time() + 120
        while time.time() < deadline:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess") as k:
                    if winreg.QueryValueEx(k, "ActiveUser")[0]:
                        time.sleep(3)
                        return
            except OSError:
                pass
            time.sleep(1)
        raise GameError("A Steam não está logada. Entre na sua conta e tente de novo.")

    # ---- console -------------------------------------------------------
    def connect(self):
        with self.lock:
            if self.sock:
                return True
            try:
                self.sock = socket.create_connection(("127.0.0.1", PORT), timeout=1)
                return True
            except OSError:
                return False

    def command(self, *lines, wait=0.0, until=None):
        """Executa comandos. Com `until` (regex), lê a saída até achá-la ou até `wait` segundos."""
        with self.lock:
            if not self.connect():
                raise GameError("Sem conexão com o CS2. O jogo foi fechado?")
            try:
                self._read(0)
                self.sock.sendall("".join(l + "\n" for l in lines).encode("utf8"))
                return self._read(wait, until)
            except OSError as e:
                self.sock.close()
                self.sock = self.demo_path = None
                raise GameError("A conexão com o CS2 caiu.") from e

    def _read(self, seconds, until=None):
        data, deadline = b"", time.time() + seconds
        while True:
            left = deadline - time.time()
            self.sock.settimeout(max(left, 0.01))
            try:
                chunk = self.sock.recv(65536)
                if not chunk:
                    raise ConnectionError("fechada")
                data += chunk
            except (socket.timeout, BlockingIOError):
                pass
            text = data.decode("utf8", "replace").replace("\r", "")
            if time.time() >= deadline or (until and re.search(until, text, re.M)):
                return text

    # ---- demo e campath ------------------------------------------------
    @staticmethod
    def fake_pov_of(clip):
        return clip.steamid if clip.style == FAKE_POV else ""

    def play_demo(self, path, hide_hud=True, fake_pov=""):
        """Carrega a demo. Com `fake_pov` (steamid), ela abre como se esse jogador a tivesse gravado."""
        path, self.demo_path = Path(path).resolve(), None
        self.mute.loud = False
        self._wait_console()
        if self.skipping:  # um salto durante a carga trava o CS2
            self._load_script(NO_SCRIPT)
            self.skipping = False
        if self.originals is None:
            self._read_originals()
        # a barra da demo só muda quando a demo é carregada
        self.command("mirv_cmd clear", f"demo_ui_mode {0 if hide_hud else 2}")
        # o mirv_pov também só vale para a próxima carga; sem argumento, ele diz o que ficou valendo
        if not fake_pov:
            self.command("mirv_pov -1")
        elif f"Current target: x{fake_pov}" not in self.command(
                f"mirv_pov x{fake_pov}", "mirv_pov", wait=5, until=rf"Current target: x{fake_pov}\b|missing hooks|Unknown command"):
            raise GameError("O HLAE não aceitou o mirv_pov. Atualize o HLAE (2.194.0 ou mais novo) ou use o POV do jogador.")
        self.command("disconnect", wait=2)
        # Ao terminar de carregar, o jogo salta sozinho para o tick 0. Nada pode ser
        # enviado antes disso: um demo_gototick durante a carga trava o CS2.
        out = self.command(f'playdemo "{path.as_posix()}"', wait=180, until=r"Demo Skipping finished at tick \d+")
        if "Demo Skipping finished" not in out:
            raise GameError("O CS2 não abriu a demo. Ela pode ser de uma versão antiga do jogo.")
        self.command("demo_pause", wait=1)
        self.bar_hidden, self.demo_path, self.spoiled, self.fake_pov = hide_hud, path, False, fake_pov

    def _wait_console(self, timeout=120):
        """Logo depois de abrir, o CS2 aceita a conexão mas pode demorar para responder aos comandos."""
        deadline, n = time.time() + timeout, 0
        while time.time() < deadline:
            n += 1
            if f"campath_pronto_{n}" in self.command(f"echo campath_pronto_{n}", wait=5, until=rf"campath_pronto_{n}\b"):
                return
        raise GameError("O CS2 abriu, mas não respondeu aos comandos. Feche o jogo e abra a demo de novo.")

    def _current(self, name):
        m = re.search(rf"^{name} = (\S+)", self.command(name, wait=5, until=rf"^{name} = \S+.*\n"), re.M)
        return m[1] if m else None

    def _read_originals(self):
        found = {name: self._current(name) or self._current(name) for name in SAVED}
        missing = [name for name, value in found.items() if value is None and name not in CROSSHAIR_MORE.values()]
        if missing:
            raise GameError(f"Não consegui ler estas opções do CS2: {', '.join(missing)}")
        self.originals = {name: value for name, value in found.items() if value is not None}

    def _original_lines(self, names):
        return [f"{n} {self.originals[n]}" for n in names if n in self.originals] if self.originals else []

    def _aim_lines(self, aim):
        """Comandos da mira escolhida, vista só em primeira pessoa."""
        mine = self._original_lines(AIM_LINES)
        if aim in AIMS:
            cvars = CROSSHAIR | {k: name for k, name in CROSSHAIR_MORE.items() if name in (self.originals or {})}
            chosen = {cvars[k]: v for k, v in AIMS[aim].items() if k in cvars}
            return (["cl_show_observer_crosshair 0"] + [x for x in mine if x.split()[0] not in chosen]
                    + [f"{name} {v}" for name, v in chosen.items()])
        return mine + [f"cl_show_observer_crosshair {0 if aim == MY_AIM else 2}"]

    def goto(self, tick, timeout=60):
        # se a demo já está nesse tick o jogo não responde: sai dele antes
        tick, away = int(tick), int(tick) + 32
        self.command("demo_pause", f"demo_gototick {away}", wait=2, until=r"Demo Skipping finished")
        out = self.command(f"demo_gototick {tick}", wait=timeout, until=rf"Demo Skipping finished at tick {tick}\b")
        return "Demo Skipping finished" in out

    def _follow_body(self, campath):
        """Liga a mira ao vivo no corpo que cai; nos outros clipes, desliga."""
        if campath.body is None and not self.following:
            return
        self.following = campath.body is not None
        code = NO_SCRIPT
        if campath.body:
            steamid, death = campath.body
            stop, free = campath.body_free or (campath.end_tick + TICKRATE, 1)
            since = campath.exit_tick + 6 if campath.pov_tick and campath.exit_tick else death - TICKRATE // 4
            code = BODY_SCRIPT % (steamid, max(campath.start_tick, since), stop, free)
        self._load_script(code, "corpo pronto" if campath.body else None)

    def _load_script(self, code, ready=None):
        """Troca o script do HLAE. `ready` é o que ele escreve no console ao começar; devolve se escreveu."""
        file = Path(tempfile.gettempdir()).resolve() / "campath_corpo.js"
        file.write_text(code, encoding="utf8")
        out = self.command(f'mirv_script_load "{file.as_posix()}"', wait=2 if ready else 0.1, until=ready)
        return bool(ready) and ready in out

    def skip_freezes(self, freezes):
        """Daqui até a próxima carga de demo, salta todo freeze time em que ela entrar, tocando ou pela barra."""
        self.skipping = True
        if freezes and not self._load_script(FREEZE_SCRIPT % [list(f) for f in freezes], "freeze pronto"):
            raise GameError("A demo está tocando, mas o HLAE não ligou o corte dos freeze times.")

    def play_campath(self, campath, file, time_offset, hide_hud=True, draw=False, at_ticks=(),
                      aim=DEMO_AIM, sound=False):
        """Mesma sequência do tutorial: carregar, ir ao tick inicial, habilitar e dar play.

        `at_ticks` são pares (tick, comando) extras, usados pela gravação. `sound` deixa ouvir o jogo; ver Mute.
        """
        # depois da tela de fim de partida, voltar a demo não a tira da imagem: só carregando de novo
        # o fake POV também é escolhido na carga
        if self.spoiled or self.fake_pov != self.fake_pov_of(campath):
            # a demo inteira deixa a barra à mostra: o clipe que vem depois dela volta a escondê-la
            self.play_demo(self.demo_path, self.bar_hidden or hide_hud, self.fake_pov_of(campath))
        self.mute.loud = sound
        self.spoiled = campath.end_tick + TICKRATE // 2 >= self.match_end
        self._follow_body(campath)
        if campath.pov_only:
            return self._play_pov(campath, time_offset, hide_hud, at_ticks, aim)
        # no POV com o HUD escondido sobra só a mira
        leaves = bool(campath.exit_tick and not campath.pov_tick)  # começa na visão do jogador?
        only_aim, feed = hide_hud and self.shows_aim(campath, aim), campath.killfeed
        hud = only_aim or not hide_hud
        if feed:  # o killfeed e a mira só existem enquanto a imagem é a visão do jogador
            hud = leaves
        self._fit_eyes(campath)
        # o HLAE recusa caminhos com mais de 260 caracteres: carrega de uma cópia com nome curto
        short = Path(tempfile.gettempdir()).resolve() / "campath_atual.xml"
        load = f'mirv_campath load "{short.as_posix()}"'
        self.command("mirv_streams record end", "mirv_cmd clear", "mirv_campath enabled 0", "mirv_input end",
                     "mirv_fov default", f"mirv_campath draw enabled {int(draw)}", *XRAY_OFF,
                     # sem o clarão das flashbangs nos campaths; precisa vir antes do salto na demo, que é quando o HLAE o aplica
                     f"mirv_noflash {int(not leaves or campath.no_flash)}",
                     *self._aim_lines(aim), "mirv_deathmsg filter clear", "cl_trueview_show_status 0",
                     *(self._kills_of(campath.steamid) if feed else
                       ["mirv_deathmsg filter add block=1"] if only_aim or feed is False else []),
                     f"cl_draw_only_deathnotices {int(hide_hud if feed else only_aim)}", f"cl_drawhud {int(hud)}",
                     # sem a mira enquanto a câmera está fora dos olhos
                     f"hidehud {256 if campath.pov_tick or campath.exit_tick and aim == NO_AIM else 0}")
        if not self.goto(max(0, campath.start_tick - TICKRATE)):
            raise GameError("O CS2 não conseguiu ir até o round.")
        self.command("spec_mode 2", f"spec_player {campath.slot}", "mirv_deathmsg clear", *feed_lines(self.feed), *XRAY_OFF,
                     HIDE_ALERT, wait=0.3)
        if not campath.pov_tick and not campath.exit_tick:
            self.command("spec_mode 4", wait=0.3)
        # no POV a demo fica o tempo todo na visão do jogador (o campath só leva a câmera para fora):
        # o corpo aparece de longe e as mãos surgem sozinhas quando a câmera chega aos olhos, sem corte

        for attempt in range(2):
            for target in (Path(file), short):
                target.write_text(campath.to_xml(time_offset), encoding="utf8")
            out = self.command(load, "mirv_campath print", wait=5,
                               until=rf"^[Yn] [Yn] {len(campath.ticks) - 1} : .*\n")
            points = PRINT_LINE.findall(out)
            if len(points) != len(campath.ticks):
                raise GameError("O HLAE não carregou o campath:\n" + out[-500:])
            # o HLAE diz em que tick cada ponto caiu; se não for o esperado, corrige o tempo
            error = int(points[0][1]) - round(campath.ticks[0])
            if abs(error) <= 1:
                break
            time_offset -= error / TICKRATE
        else:
            raise GameError(f"Não consegui sincronizar o campath com a demo (diferença de {error} ticks).")

        schedule = [*feed_schedule(self.feed, campath), *alert_schedule(self.plants, campath), *at_ticks]
        if campath.pov_tick:  # a câmera chegou aos olhos: daqui em diante é a visão do jogador
            schedule += [(campath.pov_tick, "mirv_campath enabled 0"), (campath.pov_tick, "mirv_fov default"), (campath.pov_tick, f"hidehud {256 if aim == NO_AIM else 0}")]
        if campath.exit_tick:  # até aqui é a visão do jogador; agora a câmera sai dos olhos
            schedule += [(campath.exit_tick, "mirv_campath enabled 1"), (campath.exit_tick, "hidehud 256")]
        if feed:
            schedule += [(t, f"cl_drawhud {on}") for t, on in ((campath.pov_tick, 1), (campath.exit_tick, 0)) if t]
        # pausa no fim do clipe, para a demo não seguir rodando
        schedule.append((campath.end_tick + (1 if campath.stops else TICKRATE // 2), "demo_pause"))
        self.command(*[f"mirv_cmd addAtTick {t} {c}" for t, c in schedule],
                     f"mirv_campath enabled {int(not leaves)}", "demo_resume")
        return time_offset

    def _fit_eyes(self, campath):
        """Ajusta a ponta do campath aos olhos do jogador como o CS2 os mostra.

        A demo não basta: o jogo atrasa a posição em cerca de 1,5 tick e abaixa a visão em rampas e escadas. Toca o
        trecho uma vez, pergunta onde está a visão e soma a diferença; sem isso a arma pula de lugar na troca.
        """
        if campath.eyes is None:
            return
        edge = campath.pov_tick or campath.exit_tick
        low = edge - FIT if campath.pov_tick else edge
        ticks = np.arange(low, low + FIT + 1, 4)
        self.command("mirv_cmd clear", "mirv_campath enabled 0", "mirv_fov default")
        if not self.goto(max(0, low - TICKRATE // 2)):
            return
        self.command("spec_mode 2", f"spec_player {campath.slot}", wait=0.3)
        out = self.command(*[f"mirv_cmd addAtTick {t} getpos" for t in ticks], "demo_resume", wait=5,
                           until=rf"(?:setang[^\n]*\n[\s\S]*?){{{len(ticks)}}}")
        self.command("demo_pause", "mirv_cmd clear", wait=0.1)
        found = SEEN.findall(out)
        if len(found) != len(ticks):
            return
        seen, (eye, yaw, pitch) = np.array(found, float), campath.eyes(ticks.astype(float))
        gap = np.column_stack([seen[:, :3] - eye, seen[:, 3] - pitch, (seen[:, 4] - yaw + 180) % 360 - 180])
        if np.abs(gap[:, :3]).max() > 30 or np.abs(gap[:, 3:]).max() > 45:  # não é a visão desse jogador
            return
        far = (campath.ticks - low) if campath.pov_tick else (edge + FIT - campath.ticks)  # some longe dos olhos
        part = np.clip(far / (0.6 * FIT), 0, 1)
        if campath.pov_tick and campath.exit_tick:  # depois de sair dos olhos a câmera filma outra coisa
            part = part * (campath.ticks <= campath.exit_tick)
        add = np.stack([np.interp(campath.ticks, ticks, c) for c in gap.T], 1) * (part * part * (3 - 2 * part))[:, None]
        campath.pos, campath.angles = campath.pos + add[:, :3], campath.angles + add[:, 3:]
        campath.eyes = None  # já ajustado

    @staticmethod
    def _kills_of(steamid):
        """Deixa no killfeed só as kills desse jogador, sem assistências."""
        who = f"x{steamid}"
        return [f"mirv_deathmsg filter add attackerMatch=!{who} block=1 lastRule=1",
                f"mirv_deathmsg filter add victimMatch={who} block=1 lastRule=1",
                f"mirv_deathmsg filter add attackerMatch={who} attackerIsLocal=1 assisterId=-1 assistedflash=0"]

    @staticmethod
    def shows_aim(campath, aim):
        return bool(campath.pov_only or campath.pov_tick or campath.exit_tick) and aim != NO_AIM

    def _play_pov(self, clip, time_offset, hide_hud, at_ticks, aim):
        """Visão de quem fez as kills. No POV normal o killfeed só tem as kills dele, sem assistências; no fake POV a
        tela é a de quem está jogando: HUD inteira e as kills de todos (também sem assistências), mesmo com "Esconder HUD" ligado."""
        fake = bool(self.fake_pov)
        # no fake POV nada é bloqueado: as regras tiram quem deu assistência em todas as kills e destacam as dele
        kills = ["mirv_deathmsg filter add assisterId=-1 assistedflash=0",
                 f"mirv_deathmsg filter add attackerMatch=x{clip.steamid} attackerIsLocal=1"] if fake else self._kills_of(clip.steamid)
        # quem joga vê o nome dos aliados sobre a cabeça: 0 é o normal do jogo; o resto do x-ray segue desligado
        xray = [*XRAY_OFF[:2], "cl_drawhud_force_teamid_overhead 0"] if fake else XRAY_OFF
        self.command("mirv_streams record end", "mirv_cmd clear", "mirv_campath enabled 0", "mirv_input end",
                     "mirv_fov default", *xray, "mirv_noflash 0", *self._aim_lines(aim),
                     f"hidehud {256 if aim == NO_AIM else 0}", "cl_drawhud 1",
                     f"cl_draw_only_deathnotices {int(hide_hud and not fake)}",  # só a mira e o killfeed
                     "cl_trueview_show_status 0", "mirv_deathmsg filter clear",
                     *kills)
        if not self.goto(max(0, clip.start_tick - TICKRATE)):
            raise GameError("O CS2 não conseguiu ir até o round.")
        # no fake POV o jogo já está no corpo do jogador: não há a quem assistir
        watch = ["voice_modenable 1"] if fake else ["spec_mode 2", f"spec_player {clip.slot}"]
        self.command(*watch, "mirv_deathmsg clear", *feed_lines(self.feed), *xray, HIDE_ALERT, wait=0.5)
        schedule = [*feed_schedule(self.feed, clip), *alert_schedule(self.plants, clip), *at_ticks,
                    (clip.end_tick + TICKRATE // 2, "demo_pause")]
        for now, then in zip(clip.parts, clip.parts[1:]):  # ao assistir, pula de um trecho para o outro
            schedule += [(now.end_tick, f"demo_gototick {then.start_tick - 8}"),
                         (then.start_tick, "mirv_deathmsg clear")]
        self.command(*[f"mirv_cmd addAtTick {t} {c}" for t, c in schedule], "demo_resume")
        return time_offset

    # ---- gravação ------------------------------------------------------
    def ffmpeg(self):
        exe = ffmpeg_of(self.hlae.parent)
        if not exe:
            raise GameError("O FFmpeg do HLAE não está instalado. Com a internet ligada, feche e abra o programa: ele baixa sozinho.")
        return exe

    def record_campath(self, campath, file, time_offset, video, fps, hide_hud, cancel, aim=DEMO_AIM, raw=False, step=None):
        """Grava o clipe em `video` (MP4 com som). Devolve (time_offset, gravou). `raw` não suaviza a entrada no POV.
        `step(trecho, total)` avisa do andamento nos clipes feitos de vários trechos."""
        ffmpeg, video = self.ffmpeg(), Path(video)
        if campath.parts:
            return self._record_parts(campath, file, time_offset, video, fps, hide_hud, cancel, aim, step)
        # sem interface: captura antes de ela ser desenhada; com HUD, mira ou killfeed: captura a tela pronta
        clean = hide_hud and not campath.pov_only and not campath.killfeed and not self.shows_aim(campath, aim)
        if not clean and not self.bar_hidden:  # a barra da demo sairia no vídeo
            self.play_demo(self.demo_path, True, self.fake_pov_of(campath))
        # na entrada no POV cada quadro é a média de vários, então grava com mais quadros do que o vídeo terá
        final, samples, soft = fps, 1, None
        if campath.swap is not None and not raw:
            samples = max(1, SOFT_FPS // fps)
            fps, soft = fps * samples, (campath.swap - campath.start_tick) / TICKRATE
        temp = Path(tempfile.mkdtemp(prefix="_gravando_", dir=video.parent))
        try:
            self.command(
                "mirv_streams remove campathAuto", "mirv_streams add normal campathAuto",
                "mirv_streams edit campathAuto capture beforeUi", "mirv_streams edit campathAuto settings afxFfmpegYuv420p",
                f"mirv_streams edit campathAuto record {int(clean)}",
                f"mirv_streams record screen enabled {int(not clean)}",
                "mirv_streams record screen settings afxFfmpegYuv420p",
                "mirv_streams record startMovieWav 1", f"mirv_streams record fps {fps}",
                f'mirv_streams record name "{temp.as_posix()}"', wait=0.3)
            time_offset = self.play_campath(
                campath, file, time_offset, hide_hud, False,
                [(campath.start_tick, "mirv_streams record start"), (campath.end_tick, "mirv_streams record end")], aim)
            # em 600 FPS o jogo desenha muito mais devagar que o tempo real: o limite cresce com o número de quadros
            frames = (campath.end_tick - campath.start_tick) / TICKRATE * fps
            limit = max(1800, frames / 5)
            out, start = "", time.time()
            while not re.search(r"Finishing recording[\s\S]*?done", out):
                if cancel.is_set():
                    return time_offset, False
                if "Recording to" not in out and time.time() > start + 60:
                    raise GameError("O HLAE não começou a gravar.")
                if time.time() > start + limit:
                    raise GameError(f"A gravação passou de {limit / 60:.0f} minutos e foi interrompida.")
                out += self.poll(0.5)
            self._mux(ffmpeg, temp, video, final, samples, soft)
            return time_offset, True
        finally:
            try:
                self.command("mirv_cmd clear", "mirv_streams record end", "mirv_streams remove campathAuto",
                             "mirv_streams record screen enabled 0", "demo_pause",
                             *self._original_lines([*AIM_LINES, "cl_show_observer_crosshair"]), wait=1)
            except GameError:
                pass
            for _ in range(20):  # só os arquivos temporários desta gravação; podem estar em uso por instantes
                shutil.rmtree(temp, ignore_errors=True)
                if not temp.exists():
                    break
                time.sleep(0.5)

    def _record_parts(self, campath, file, time_offset, video, fps, hide_hud, cancel, aim, step=None):
        """Grava cada trecho e junta todos num vídeo só."""
        temp = Path(tempfile.mkdtemp(prefix="_gravando_", dir=video.parent))
        try:
            names = []
            for i, part in enumerate(campath.parts):
                if step:
                    step(i + 1, len(campath.parts))
                names.append(f"parte{i}.mov")
                time_offset, ok = self.record_campath(part, file, time_offset, temp / names[-1], fps, hide_hud, cancel, aim)
                if not ok or cancel.is_set():
                    return time_offset, False
            (temp / "lista.txt").write_text("".join(f"file '{n}'\n" for n in names), encoding="utf8")
            done = subprocess.run([str(self.ffmpeg()), "-y", "-loglevel", "error", "-f", "concat", "-i", "lista.txt",
                                   "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                                   str(video.resolve())], cwd=temp, capture_output=True, text=True, errors="replace",
                                  creationflags=subprocess.CREATE_NO_WINDOW)
            if done.returncode:
                raise GameError("O FFmpeg não conseguiu juntar os trechos:\n" + done.stderr[-400:])
            return time_offset, True
        finally:
            shutil.rmtree(temp, ignore_errors=True)

    def record_transition(self, sides, over, video, fps, hide_hud, cancel, aim, ready, intro=None):
        """Grava os dois lados de uma transição e os emenda em `video`. Devolve se terminou.

        `sides` são (campath, arquivo, demo); `ready(demo)` deixa essa demo carregada no CS2.
        `intro` é o clipe da visão do jogador que vem antes, da mesma demo do primeiro lado.
        """
        # grava com mais quadros do que o vídeo terá: a média deles é o borrão de movimento da troca
        samples, video = max(1, BLUR_FPS // fps), Path(video)
        temp = Path(tempfile.mkdtemp(prefix="_gravando_", dir=video.parent))
        try:
            parts, opening = [], None
            if intro:  # sem câmera nem borrão: já sai no FPS do vídeo
                file, demo = sides[0][1:]
                ready(demo)
                opening = temp / "antes.mov"
                demo.time_offset, ok = self.record_campath(intro, file, demo.time_offset, opening, fps, hide_hud, cancel, aim)
                if not ok or cancel.is_set():
                    return False
            for i, (campath, file, demo) in enumerate(sides):
                ready(demo)
                parts.append(temp / f"lado{i}.mov")
                demo.time_offset, ok = self.record_campath(campath, file, demo.time_offset, parts[-1], fps * samples,
                                                           hide_hud, cancel, aim, raw=True)
                if not ok or cancel.is_set():
                    return False
            swaps = [None if c.swap is None else (c.swap - c.start_tick) / TICKRATE for c, *_ in sides]
            rushes = [[(t - c.start_tick) / TICKRATE for t in c.rush] for c, *_ in sides]
            join(self.ffmpeg(), *parts, video, fps, samples, 2 * over / TICKRATE, swaps, rushes, opening)
            return True
        finally:
            shutil.rmtree(temp, ignore_errors=True)

    @staticmethod
    def _mux(ffmpeg, temp, video, fps=0, samples=1, soft=None):
        # o HLAE avisa que terminou antes de o FFmpeg dele fechar o arquivo: espera ficar legível
        flags = dict(capture_output=True, text=True, errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
        size, changed = -1, time.time()
        while True:
            source = next(temp.rglob("*.mp4"), None)
            if source:
                if subprocess.run([str(ffmpeg), "-v", "error", "-i", str(source), "-t", "0.01", "-f", "null", "-"],
                                  **flags).returncode == 0:
                    break
                if source.stat().st_size != size:
                    size, changed = source.stat().st_size, time.time()
            if time.time() - changed > 60:
                raise GameError("O HLAE não gerou o vídeo. Veja o console do CS2.")
            time.sleep(0.5)
        sound = next(temp.rglob("*.wav"), None)
        args = [str(ffmpeg), "-y", "-loglevel", "error", "-i", str(source)]
        if sound:
            args += ["-i", str(sound), "-map", "0:v", "-map", "1:a"]
            # trecho a ser juntado: som sem compressão e do tamanho exato do vídeo, para não perder o sincronismo
            args += (["-c:a", "pcm_s16le", "-af", "apad", "-shortest"] if video.suffix == ".mov"
                     else ["-c:a", "aac", "-b:a", "192k"])
        picture = ["-c:v", "copy"]
        if soft is not None:
            soft = _find_swap(ffmpeg, source, soft, fps * samples)
            graph = _blurred(0, "v", _probe(ffmpeg, source)[0] // samples, fps, samples, [_soft_window(soft, fps * samples)])
            args = [x for i, x in enumerate(args) if not (x == "-map" and args[i + 1] == "0:v" or x == "0:v")]
            args += ["-filter_complex", graph, "-map", "[v]", "-shortest"]
            picture = ["-c:v", "libx264", "-preset", "medium", "-crf", "16"]
        done = subprocess.run(args + [*picture, "-movflags", "+faststart", str(video)], **flags)
        if done.returncode:
            raise GameError("O FFmpeg não conseguiu finalizar o vídeo:\n" + done.stderr[-400:])

    def poll(self, seconds):
        """Lê a saída do console sem mandar nada."""
        with self.lock:
            if not self.sock:
                raise GameError("Sem conexão com o CS2. O jogo foi fechado?")
            try:
                return self._read(seconds)
            except OSError as e:
                self.sock.close()
                self.sock = self.demo_path = None
                raise GameError("A conexão com o CS2 caiu.") from e

    def close(self):
        """Fecha o CS2 junto com o programa, mesmo no meio de uma carga ou gravação. O CS2 aberto por fora não é tocado."""
        if self.lock.acquire(timeout=1):  # ocupado por outro comando: vai direto para o fim do processo
            try:
                if self.connect():
                    self.command("quit", wait=0.5)
            except GameError:
                pass  # a conexão cai quando ele fecha
            finally:
                self.lock.release()
            psutil.wait_procs(own_games(), timeout=8)
        left = own_games()
        for process in left:
            try:
                process.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(left, timeout=5)
        self.mute.stop()
