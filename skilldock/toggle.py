"""Ligar/desligar uma skill de forma reversível.

Não apaga nada: move a pasta da skill para `~/.skilldock/disabled/` e escreve no
`journal.json` de onde veio. Ligar outra vez é mover de volta para o caminho original.

Só aceita caminhos que estejam DENTRO de diretórios de skills conhecidos — nunca
move pastas arbitrárias do disco.
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone

from . import paths


class ToggleError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _ts():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def quarantine_dir():
    alvo = os.environ.get("SKILLDOCK_DISABLED_DIR") or os.path.join(paths.state_dir(), "disabled")
    os.makedirs(alvo, exist_ok=True)
    return alvo


def journal_path():
    return os.path.join(paths.state_dir(), "journal.json")


def read_journal():
    try:
        with open(journal_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def write_journal(entries):
    with open(journal_path(), "w", encoding="utf-8") as fh:
        json.dump(entries, fh, indent=2, ensure_ascii=False)


def allowed_roots():
    """Raízes dentro das quais é legítimo mover pastas de skills."""
    raizes = set()
    for fonte in paths.skill_sources():
        if fonte["agent"] in ("claude-code", "claude-desktop", "codex", "opencode",
                              "project", "skilldock"):
            raizes.add(os.path.normcase(os.path.abspath(fonte["path"])))
    return raizes


def _inside(path, roots):
    alvo = os.path.normcase(os.path.abspath(path))
    for raiz in roots:
        if alvo == raiz:
            continue
        if alvo.startswith(raiz.rstrip("\\/") + os.sep):
            return True
    return False


def disabled_entries():
    """O que está em quarentena: [{name, original, quarantine, disabled_at}]."""
    return [entrada for entrada in read_journal() if entrada.get("state") == "disabled"]


def is_disabled(name):
    return any(entrada["name"] == name for entrada in disabled_entries())


def plan_disable(skill_name, source_path):
    """O que aconteceria, sem tocar em nada."""
    raizes = allowed_roots()
    if not os.path.isdir(source_path):
        raise ToggleError("NOT_FOUND", "pasta não existe: %s" % source_path)
    if not _inside(source_path, raizes):
        raise ToggleError("PATH_NOT_ALLOWED",
                          "recusado: %s não está dentro de um diretório de skills conhecido"
                          % source_path)
    destino = os.path.join(quarantine_dir(), "%s@%s" % (skill_name, _ts().replace(":", "")))
    return {"action": "disable", "name": skill_name,
            "from": os.path.abspath(source_path), "to": destino}


def plan_enable(skill_name):
    for entrada in disabled_entries():
        if entrada["name"] == skill_name:
            return {"action": "enable", "name": skill_name,
                    "from": entrada["quarantine"], "to": entrada["original"]}
    raise ToggleError("NOT_DISABLED", "'%s' não está em quarentena" % skill_name)


def disable(skill_name, source_path, dry_run=False, copiar=False):
    """Move a skill para quarentena. dry_run=True devolve só o plano."""
    plano = plan_disable(skill_name, source_path)
    if dry_run:
        return dict(plano, dry_run=True, done=False)
    if os.path.exists(plano["to"]):
        raise ToggleError("CONFLICT", "já existe em quarentena: %s" % plano["to"])
    if copiar:
        shutil.copytree(plano["from"], plano["to"])
        shutil.rmtree(plano["from"])
    else:
        shutil.move(plano["from"], plano["to"])
    entradas = read_journal()
    entradas.append({"name": skill_name, "state": "disabled", "original": plano["from"],
                     "quarantine": plano["to"], "disabled_at": _ts()})
    write_journal(entradas)
    return dict(plano, dry_run=False, done=True)


def enable(skill_name, dry_run=False):
    """Devolve a skill da quarentena para o caminho original."""
    plano = plan_enable(skill_name)
    if dry_run:
        return dict(plano, dry_run=True, done=False)
    if not os.path.isdir(plano["from"]):
        raise ToggleError("NOT_FOUND", "quarentena desapareceu: %s" % plano["from"])
    destino = plano["to"]
    raiz = os.path.dirname(destino)
    if not os.path.isdir(raiz):
        os.makedirs(raiz, exist_ok=True)
    if os.path.exists(destino):
        raise ToggleError("CONFLICT", "o caminho original já existe: %s" % destino)
    shutil.move(plano["from"], destino)
    entradas = [entrada for entrada in read_journal()
                if not (entrada["name"] == skill_name and entrada.get("state") == "disabled")]
    write_journal(entradas)
    return dict(plano, dry_run=False, done=True)


def toggle(skill_name, source_path=None, dry_run=False):
    """Alterna: se está em quarentena, liga; se não, desliga a partir de source_path."""
    if is_disabled(skill_name):
        return enable(skill_name, dry_run=dry_run)
    if not source_path:
        raise ToggleError("SOURCE_REQUIRED", "preciso do caminho da skill para a desligar")
    return disable(skill_name, source_path, dry_run=dry_run)


def history(skill_name=None):
    entradas = read_journal()
    if skill_name:
        entradas = [e for e in entradas if e["name"] == skill_name]
    return entradas
