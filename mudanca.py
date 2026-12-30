"""Organiza os vídeos gravados pelo programa: a pasta de cada um (jogador, mapa e jogada) e a mudança para outra pasta."""
import errno
import os
import re
import shutil
import time
from pathlib import Path

import demos
import povs

# as versões antigas separavam os vídeos por sessão
SESSION = re.compile(r"Sessão \d{4}-\d\d-\d\d \d\dh\d\d", re.I)
# como app.py nomeia os clipes e as transições; free_path pode acrescentar (2)
OWN = re.compile(r"R\d+_.+_\d+_(matou|morreu|granada|pegouC4|plantou|defusou|spray|scope)_.+"
                 r"|.+_R\d+_.+__.+_R\d+_.+_[A-Za-z0-9-]+( \(\d+\))?", re.I)
PLAYER = re.compile(r"R\d+_(.+)_\d+_(?:matou|morreu|granada|pegouC4|plantou|defusou|spray|scope)_.+"
                    r"|.+?_R\d+_(.+?)__.+_R\d+_.+", re.I)
RESERVED = re.compile(r"con|prn|aux|nul|com\d|lpt\d", re.I)  # o Windows não aceita pastas com esses nomes
TRANSITION = re.compile(r"(.+?)_R(\d+)_.+__.+_R\d+_.+", re.I)
# pelo fim do nome: os POVs ficam soltos na pasta da jogada; o que não for nenhum destes é campath
KINDS = ((re.compile(r".+_morreu_.+_FakePOV( \(\d+\))?", re.I), "Fake POVs inimigos"),
         (re.compile(r".+_(Fake)?POV( \(\d+\))?", re.I), ""))
PART = ".parte"  # cópia ainda não terminada


def player_folder(name):
    """Pasta do vídeo com esse nome (sem .mp4): a do jogador da jogada; numa transição, o da jogada de saída."""
    found = PLAYER.fullmatch(name)
    every = povs.MOMENTS.fullmatch(name)
    player = every[2] if every else found and (found[1] or found[2]) or "jogador"
    return player + "_" if RESERVED.fullmatch(player) else player


def place(name, demo):
    """A pasta do vídeo com esse nome (sem .mp4), dentro da pasta dos vídeos: jogador, mapa, jogada e, se precisar, tipo.

    `demo` é o demos.DemoFile de onde ele saiu; numa transição, o da jogada de saída. A data dela separa o mesmo round
    de duas partidas no mesmo mapa.
    """
    title = re.sub(r'[<>:"/\\|?*]', "", demo.title).strip(" .") or "Mapa desconhecido"
    day = time.strftime("%d-%m-%Y", time.localtime(demo.downloaded))
    if povs.MOMENTS.fullmatch(name):  # os da demo toda ficam juntos, e não um em cada pasta de round
        return Path(player_folder(name), title, f"Kills e mortes ({day})")
    trans = None if re.match(r"R\d+_", name) else TRANSITION.fullmatch(name)
    kind = "Transições" if trans else next((folder for look, folder in KINDS if look.fullmatch(name)), "Campaths")
    number = int(trans[2] if trans else re.match(r"R(\d+)_", name)[1])
    play = f"Round {number:02d} ({day})"
    return Path(player_folder(name), title, play, kind)


def videos(folder):
    """Os vídeos do programa na pasta: os das pastas de jogador e de sessão, os soltos com o nome que ele dá e os da aba POVs."""
    own = lambda p: OWN.fullmatch(p.stem) or povs.MOMENTS.fullmatch(p.stem)
    found = {p for p in folder.glob("*.mp4") if own(p)}
    for sub in folder.iterdir():
        if sub.is_dir() and SESSION.fullmatch(sub.name):
            found |= {p for p in sub.rglob("*.mp4") if not any(x.startswith("_gravando_") for x in p.parts)}
        elif sub.is_dir():
            found |= {p for p in sub.rglob("*.mp4") if own(p) and player_folder(p.stem).lower() == sub.name.lower()
                      and not any(x.startswith("_gravando_") for x in p.parts)}
    found |= {v.path for v in povs.find(folder)}
    return sorted(p for p in found if p.is_file())


def move(source, target):
    """Move um arquivo sem nunca o deixar pela metade: o original só é apagado com a cópia pronta. `target` não pode existir."""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(source, target)
        return
    except OSError as e:
        if e.errno != errno.EXDEV and getattr(e, "winerror", None) != 17:  # 17: a outra pasta fica em outro disco
            raise
    part = target.with_name(target.name + PART)
    try:
        shutil.copy2(source, part)
        if part.stat().st_size != source.stat().st_size:
            raise OSError("a cópia ficou incompleta")
        os.rename(part, target)
    except OSError:
        part.unlink(missing_ok=True)
        raise
    try:
        source.unlink()
    except OSError:  # em uso: fica só o original
        target.unlink(missing_ok=True)
        raise


def tidy(folder, sources):
    """Apaga as pastas do programa que ficaram vazias."""
    for parent in sorted({p.parent for p in sources}, key=lambda p: -len(p.parts)):
        while parent != folder and folder in parent.parents:
            try:
                parent.rmdir()  # só funciona se estiver vazia
            except OSError:
                break
            parent = parent.parent
