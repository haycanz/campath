"""Qualidade gráfica e perfil separado do CS2.

O CS2 do programa abre com uma cópia do perfil do usuário (mira, teclas, áudio e vídeo), refeita a cada abertura.
Tudo que o programa ou o jogo mudar fica nessa cópia; o perfil verdadeiro só é lido.
"""
import re
import shutil

from paths import ROOT

PROFILE = ROOT / "perfil_cs2"
MINE, CUSTOM = "Igual ao meu CS2", "Personalizado"
SIZES = ["1280x720", "1280x960", "1440x1080", "1920x1080", "2560x1440"]


def _levels(setting, **names):
    return {name.replace("_", " "): {setting: str(value)} for name, value in names.items()}


def _aa(msaa, cmaa=0):
    return {"msaa_samples": str(msaa), "r_csgo_cmaa_enable": str(cmaa)}


# as mesmas opções e os mesmos valores do menu Vídeo avançado do CS2 (settings_video.xml, dentro do pak01)
OPTIONS = {
    "Antisserrilhamento": {"Nenhum": _aa(0), "CMAA2": _aa(0, 1), "MSAA 2x": _aa(2), "MSAA 4x": _aa(4), "MSAA 8x": _aa(8)},
    "Sombras globais": _levels("videocfg_shadow_quality", Baixa=0, Média=1, Alta=2, Muito_alta=3),
    "Sombras dinâmicas": _levels("videocfg_dynamic_shadows", Só_do_sol=0, Todas=1),
    "Modelos e texturas": _levels("videocfg_texture_detail", Baixa=0, Média=1, Alta=2),
    "Filtro de texturas": _levels("r_texturefilteringquality", Bilinear=0, Trilinear=1, Anisotrópico_2x=2,
                                  Anisotrópico_4x=3, Anisotrópico_8x=4, Anisotrópico_16x=5),
    "Sombreadores": _levels("shaderquality", Baixa=0, Alta=1),
    "Partículas": _levels("videocfg_particle_detail", Baixa=0, Média=1, Alta=2, Muito_alta=3),
    "Oclusão de ambiente": _levels("videocfg_ao_detail", Desligada=0, Média=2, Alta=3),
    "Relevo (parallax)": _levels("videocfg_parallax_detail", Desligado=0, Ligado=1),
    "HDR": _levels("videocfg_hdr_detail", Desempenho=3, Qualidade=-1),
    "FSR (reduz a nitidez)": _levels("videocfg_fsr_detail", Desligado=0, Ultraqualidade=1, Qualidade=2, Equilibrado=3,
                                     Desempenho=4),
}
# iguais aos do CS2 (cfg/video_defaults_0 a 3)
PRESETS = {name: dict(zip(OPTIONS, values)) for name, values in {
    "Baixa": ("Nenhum", "Baixa", "Só do sol", "Baixa", "Bilinear", "Baixa", "Baixa", "Desligada", "Desligado",
              "Desempenho", "Equilibrado"),
    "Média": ("MSAA 2x", "Média", "Todas", "Média", "Trilinear", "Baixa", "Média", "Desligada", "Desligado",
              "Desempenho", "Qualidade"),
    "Alta": ("MSAA 4x", "Alta", "Todas", "Alta", "Anisotrópico 4x", "Alta", "Alta", "Média", "Ligado",
             "Qualidade", "Desligado"),
    "Muito alta": ("MSAA 8x", "Muito alta", "Todas", "Alta", "Anisotrópico 16x", "Alta", "Muito alta", "Alta", "Ligado",
                   "Qualidade", "Desligado"),
}.items()}
CONTRAST = {"Desligado": 0, "Ligado": 1}  # contraste dos jogadores


def _read(path):
    try:
        return path.read_text(encoding="utf8", errors="replace")
    except OSError:
        return ""


def _value(text, name):
    m = re.search(rf'"{re.escape(name)}"\s+"([^"]*)"', text)
    return m[1] if m else None


def mine(cfg_dir):
    """Os gráficos que o usuário tem no CS2 dele: (opções, brilho em %, contraste)."""
    video, machine = (_read(cfg_dir / f) if cfg_dir else "" for f in ("cs2_video.txt", "cs2_machine_convars.vcfg"))
    found = {}
    for option, levels in OPTIONS.items():
        found[option] = next((name for name, sets in levels.items()
                              if all(_value(video, f"setting.{k}") == v for k, v in sets.items())),
                             PRESETS["Alta"][option])
    try:
        light = gamma_percent(float(_value(machine, "r_fullscreen_gamma")))
    except (TypeError, ValueError):
        light = 90
    return found, light, "Desligado" if _value(machine, "r_player_visibility_mode") == "0" else "Ligado"


# o menu do jogo mostra o gama de 4 a 1 como 0% a 150%
def gamma_percent(gamma):
    return min(150, max(0, round((4 - gamma) * 50)))


def percent_gamma(percent):
    return 4 - percent / 50


def preset_of(choice):
    return next((name for name, values in PRESETS.items() if values == choice), CUSTOM)


def refresh_rate(text, hertz):
    """(numerador, denominador) dessa taxa. O monitor pode anunciar 239,999 Hz: se o CS2 do usuário já a usa, vale a dele."""
    try:
        own = int(_value(text, "setting.refreshrate_numerator")), int(_value(text, "setting.refreshrate_denominator"))
        if round(own[0] / own[1]) == hertz:
            return own
    except (TypeError, ValueError, ZeroDivisionError):
        pass
    return hertz * 1000, 1000


def prepare(cfg_dir, chosen, width, height, hertz=0):
    """Refaz a cópia do perfil. `chosen` são as opções da aba Gráficos, ou None para usar as do usuário.
    Com `hertz`, o jogo abre em tela cheia nessa taxa; sem, em janela."""
    target = PROFILE / "cfg"
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True, exist_ok=True)
    if cfg_dir:
        for file in cfg_dir.iterdir():
            if file.is_file() and file.name.startswith("cs2_"):
                shutil.copy2(file, target / file.name)
    sets = {"defaultres": width, "defaultresheight": height, "fullscreen": 0, "coop_fullscreen": 0, "nowindowborder": 1,
            "mat_vsync": 0}
    for option, name in (chosen or {}).items():
        sets.update(OPTIONS[option][name])
    video = target / "cs2_video.txt"
    text = _read(video)
    if hertz:
        top, bottom = refresh_rate(text, hertz)
        sets.update({"fullscreen": 1, "nowindowborder": 0, "refreshrate_numerator": top, "refreshrate_denominator": bottom})
    if "{" not in text:  # o usuário nunca abriu o CS2 nesta conta: o jogo cria o resto
        text = '"video.cfg"\n{\n}\n'
    for key, value in sets.items():
        line = f'"setting.{key}"\t\t"{value}"'
        text, n = re.subn(rf'"setting\.{key}"\s+"[^"]*"', lambda _: line, text)
        if not n:
            text = text[:text.rindex("}")] + f"\t{line}\n}}\n"
    video.write_text(text, encoding="utf8")
    return PROFILE
