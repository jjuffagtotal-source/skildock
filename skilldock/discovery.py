"""Descoberta: varre fontes de skills e configs MCP. Só leitura."""
from __future__ import annotations

import json
import os
import re

from . import manifest as manifest_mod
from . import paths


def _issue(code, field, message, severity="warning"):
    return {"code": code, "field": field, "message": message, "severity": severity}


def parse_mcp_file(path):
    """Extrai servidores MCP de um JSON/TOML de config. Nunca lança."""
    out = []
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            text = fh.read()
    except OSError:
        return out
    if path.lower().endswith(".toml"):
        pattern = r"^\s*\[(?:mcp_servers|mcp)\.([A-Za-z0-9._-]+)\]"
        for match in re.finditer(pattern, text, re.M):
            out.append({"name": match.group(1), "command": "(toml)"})
        return out
    if not text.strip():
        return out
    try:
        data = json.loads(text)
    except ValueError:
        return out
    if not isinstance(data, dict):
        return out
    for key in paths.MCP_KEYS:
        block = data.get(key)
        if not isinstance(block, dict):
            continue
        for name, spec in block.items():
            command = ""
            if isinstance(spec, dict):
                command = str(spec.get("command") or spec.get("url") or spec.get("type") or "")
                args = spec.get("args")
                if isinstance(args, list):
                    command = (command + " " + " ".join(str(a) for a in args)).strip()
            elif isinstance(spec, str):
                command = spec
            out.append({"name": str(name), "command": command[:160]})
    return out


def plugin_sources():
    """Diretórios de skills que vêm de plugins do Claude (só onde existem)."""
    try:
        from . import claude_state
        return [{"agent": "plugin", "kind": "skills", "path": item["path"],
                 "plugin": item["plugin"], "marketplace": item["marketplace"]}
                for item in claude_state.plugin_skill_dirs()]
    except Exception:
        return []


def scan(extra_skill_paths=(), extra_mcp_paths=()):
    """Devolve (sources, skills, installs, mcps, issues).

    Skills que vivem dentro de plugins do Claude NÃO entram aqui: são centenas e
    inundariam o registry e o CLI. A barra lê-as direto de `claude_state`.
    """
    sources = []
    issues = []
    skills = {}
    installs = []

    for src in paths.skill_sources(extra_skill_paths):
        present = os.path.isdir(src["path"])
        sources.append(dict(src, present=present))
        if not present:
            continue
        try:
            entries = sorted(os.listdir(src["path"]))
        except OSError as exc:
            issues.append(_issue("SOURCE_MISSING", src["path"], "não foi possível listar: %s" % exc))
            continue
        for entry in entries:
            folder = os.path.join(src["path"], entry)
            if not os.path.isdir(folder) or entry in paths.SKIP_DIRS:
                continue
            try:
                man, man_issues = manifest_mod.load(folder)
            except OSError as exc:
                issues.append(_issue("MANIFEST_INVALID", folder, "erro de leitura: %s" % exc))
                continue
            if man is None:
                continue
            for issue in man_issues:
                issues.append(dict(issue, field="%s:%s" % (man["name"], issue.get("field", ""))))
            previous = skills.get(man["name"])
            if previous is None:
                skills[man["name"]] = man
            elif previous["hash"] != man["hash"]:
                detail = "mesmo nome, conteúdo diferente em %s" % folder
                skills[man["name"]]["issues"].append(
                    _issue("VERSION_CONFLICT", "hash", detail))
                issues.append(_issue("VERSION_CONFLICT", man["name"], detail))
            installs.append({"name": man["name"], "agent": src["agent"], "mode": "discovered",
                             "path": folder, "hash": man["hash"]})

    mcps = []
    for src in paths.mcp_sources(extra_mcp_paths):
        present = os.path.isfile(src["path"])
        sources.append(dict(src, present=present))
        if not present:
            continue
        try:
            for item in parse_mcp_file(src["path"]):
                mcps.append({"name": item["name"], "agent": src["agent"],
                             "command": item["command"], "path": src["path"]})
        except Exception as exc:  # defensivo: um config estranho não pode parar o scan
            issues.append(_issue("MANIFEST_INVALID", src["path"], "config ignorado: %s" % exc))

    return sources, list(skills.values()), installs, mcps, issues


def scan_to_db(con, extra_skill_paths=(), extra_mcp_paths=()):
    from . import registry

    sources, skills, installs, mcps, issues = scan(extra_skill_paths, extra_mcp_paths)
    registry.save_scan(con, sources, skills, installs, mcps)
    return {"sources": sources, "skills": skills, "installs": installs,
            "mcps": mcps, "issues": issues}
