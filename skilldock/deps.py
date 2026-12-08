"""Dependências: versões, requisitos e verificações de sistema.

Sem dependências externas: comparador semver-lite e parser de requisitos.
Nunca lança — devolve sempre listas de issues com códigos estáveis.
"""
from __future__ import annotations

import os
import re
import shutil
import sys

OPS = (">=", "<=", "==", "!=", "~=", ">", "<")
_VER_RE = re.compile(r"(\d+)")


def _issue(code, field, message, severity="error"):
    return {"code": code, "field": field, "message": message, "severity": severity}


def parse_version(text):
    """'1.2.3' -> ((1,2,3), False) ; '0.0.0+abc' -> ((0,0,0), True)."""
    raw = str(text or "0").strip()
    build = "+" in raw
    core = raw.split("+")[0].split("-")[0]
    nums = [int(m.group(1)) for m in _VER_RE.finditer(core)][:4]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums), build


def compare(a, b):
    """-1 / 0 / 1. Build metadata conta como *anterior* ao release."""
    av, abuild = parse_version(a)
    bv, bbuild = parse_version(b)
    if av != bv:
        return -1 if av < bv else 1
    if abuild == bbuild:
        return 0
    return -1 if abuild else 1


def parse_requirement(text):
    """'nome>=1.0,<2' -> ('nome', [('>=','1.0'), ('<','2')]) ; None se inválido."""
    raw = str(text or "").strip()
    if not raw:
        return None
    match = re.match(r"^([A-Za-z0-9._-]+)\s*(.*)$", raw)
    if not match:
        return None
    name, rest = match.group(1), match.group(2).strip()
    constraints = []
    if rest:
        for chunk in rest.split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            op = next((o for o in OPS if chunk.startswith(o)), None)
            if op is None:
                return None
            value = chunk[len(op):].strip()
            if not value:
                return None
            constraints.append((op, value))
    return name, constraints


def satisfies(version, constraints):
    for op, ref in constraints:
        cmp = compare(version, ref)
        if op == ">=" and cmp < 0:
            return False
        if op == "<=" and cmp > 0:
            return False
        if op == ">" and cmp <= 0:
            return False
        if op == "<" and cmp >= 0:
            return False
        if op == "==" and cmp != 0:
            return False
        if op == "!=" and cmp == 0:
            return False
        if op == "~=":
            ref_v, _ = parse_version(ref)
            upper = (ref_v[0], ref_v[1] + 1, 0)
            ver_v, _ = parse_version(version)
            if ver_v < ref_v or ver_v >= upper:
                return False
    return True


def check_python(spec):
    """spec tipo '>=3.10'. Devolve lista de issues."""
    if not spec:
        return []
    constraints = parse_requirement("python" + str(spec).strip())
    if not constraints:
        return [_issue("DEPENDENCY_MISSING", "dependencies.python", "requisito inválido: %s" % spec)]
    current = "%d.%d.%d" % sys.version_info[:3]
    if satisfies(current, constraints[1]):
        return []
    return [_issue("DEPENDENCY_MISSING", "dependencies.python",
                   "precisa de python%s, este tem %s" % (spec, current))]


def check_system(entries):
    """['powershell>=5.1', 'git'] — só verifica existência do binário."""
    issues = []
    for entry in entries or []:
        parsed = parse_requirement(entry)
        name = parsed[0] if parsed else str(entry)
        candidates = [name]
        if os.name == "nt" and not name.lower().endswith(".exe"):
            candidates.append(name + ".exe")
        if not any(shutil.which(c) for c in candidates):
            issues.append(_issue("DEPENDENCY_MISSING", "dependencies.system",
                                 "'%s' não encontrado no PATH" % name, "warning"))
    return issues


def check_skills(requirements, available):
    """available = {nome: versão}. Resolve requisitos entre skills."""
    issues = []
    for entry in requirements or []:
        parsed = parse_requirement(entry)
        if not parsed:
            issues.append(_issue("DEPENDENCY_MISSING", "dependencies.skills",
                                 "requisito inválido: %s" % entry))
            continue
        name, constraints = parsed
        version = available.get(name)
        if version is None:
            issues.append(_issue("DEPENDENCY_MISSING", "dependencies.skills",
                                 "falta a skill '%s'" % name))
            continue
        if not satisfies(version, constraints):
            issues.append(_issue("VERSION_CONFLICT", "dependencies.skills",
                                 "'%s' tem %s, requisito %s" % (name, version, entry)))
    return issues
