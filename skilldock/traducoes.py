"""Traduções pt-BR das descrições de skills (para o tooltip da barra).

Fonte: `traducoes_ptbr.json`, ao lado do código. Nada é escrito nos arquivos do
usuário: a tradução é uma camada de leitura. Cada entrada guarda o hash da versão
traduzida — se a skill mudar, o tooltip avisa que a tradução ficou para trás.
"""
from __future__ import annotations

import json
import os

_CACHE = {"caminho": None, "dados": None, "mtime": None}


def caminho_padrao():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "traducoes_ptbr.json")


def carregar(caminho=None):
    caminho = caminho or caminho_padrao()
    try:
        mtime = os.path.getmtime(caminho)
    except OSError:
        return {}
    if _CACHE["caminho"] == caminho and _CACHE["mtime"] == mtime:
        return _CACHE["dados"] or {}
    try:
        with open(caminho, "r", encoding="utf-8-sig") as fh:
            dados = json.load(fh)
    except (OSError, ValueError):
        return {}
    skills = dados.get("skills") if isinstance(dados, dict) else None
    skills = skills if isinstance(skills, dict) else {}
    _CACHE.update({"caminho": caminho, "dados": skills, "mtime": mtime})
    return skills


def resumo(nome, hash_skill=None, caminho=None):
    """Devolve (texto_ptbr, atual?). texto vazio se não houver tradução."""
    entrada = carregar(caminho).get(nome)
    if not isinstance(entrada, dict):
        return "", True
    texto = str(entrada.get("resumo") or "").strip()
    if not texto:
        return "", True
    esperado = str(entrada.get("hash") or "").strip()
    if esperado and hash_skill and not str(hash_skill).startswith(esperado):
        return texto, False
    return texto, True


def nomes(caminho=None):
    return sorted(carregar(caminho))
