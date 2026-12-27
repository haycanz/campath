"""Filtros que a pessoa cria e põe nas demos e nos vídeos: cada arquivo pode ter vários."""
import os

LONGEST = 24  # letras no nome de um filtro


def key(path):
    return os.path.normcase(os.path.abspath(path))


class Tags:
    def __init__(self, saved):
        """`saved`: {caminho: [nomes]}, como sai no config.json."""
        self.saved = {path: list(dict.fromkeys(n for n in names if isinstance(n, str) and n))
                      for path, names in saved.items() if isinstance(names, list)}

    def of(self, path):
        return self.saved.get(key(path), [])

    def names(self, paths):
        """{filtro: quantos desses arquivos o têm}, em ordem alfabética."""
        count = {}
        for path in paths:
            for name in self.of(path):
                count[name] = count.get(name, 0) + 1
        return dict(sorted(count.items(), key=lambda x: x[0].casefold()))

    def add(self, path, name):
        """Põe o filtro no arquivo. "ace" e "Ace" são o mesmo: vale o que já existe."""
        name = " ".join(name.split())[:LONGEST].strip()
        if not name:
            return
        name = next((n for names in self.saved.values() for n in names if n.casefold() == name.casefold()), name)
        names = self.saved.setdefault(key(path), [])
        if name not in names:
            names.append(name)

    def remove(self, path, name):
        names = [n for n in self.of(path) if n != name]
        if names:
            self.saved[key(path)] = names
        else:
            self.saved.pop(key(path), None)
