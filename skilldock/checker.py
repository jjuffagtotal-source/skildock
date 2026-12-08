"""Validação de uma skill, em função pura — usada pelo CLI e pelo servidor RPC.

Não imprime nada, não escreve nada: devolve sempre um dicionário.
"""
from __future__ import annotations

import os

from . import deps as deps_mod
from . import manifest as manifest_mod
from .paths import plat

EXIT_OK, EXIT_NOT_FOUND, EXIT_INVALID, EXIT_DEP = 0, 1, 2, 4


def _issue(code, field, message, severity="error"):
    return {"code": code, "field": field, "message": message, "severity": severity}


def check_path(target, available=None, platform=None):
    """Valida uma pasta de skill contra as dependências conhecidas."""
    target = os.path.abspath(str(target))
    platform = platform or plat()
    available = available or {}

    if not os.path.isdir(target):
        return {"target": target, "valid": False, "errors": 1,
                "issues": [_issue("SOURCE_MISSING", target, "pasta inexistente")]}

    man, issues = manifest_mod.load(target)
    if man is None:
        return {"target": target, "valid": False, "errors": 1,
                "issues": [_issue("MANIFEST_INVALID", target, "sem skill.json nem SKILL.md")]}

    dependencies = man.get("dependencies") or {}
    issues = list(issues)
    issues += deps_mod.check_python(dependencies.get("python"))
    issues += deps_mod.check_system(dependencies.get("system") or [])
    issues += deps_mod.check_skills(dependencies.get("skills") or [], available)
    if not manifest_mod.compatible_with_platform(man, platform):
        issues.append(_issue("PLATFORM_UNSUPPORTED", "platforms",
                             "não declara suporte para %s" % platform, "warning"))

    errors = manifest_mod.errors_only(issues)
    return {
        "target": target,
        "valid": not errors,
        "errors": len(errors),
        "name": man["name"],
        "version": man["version"],
        "kind": man["kind"],
        "hash": man["hash"],
        "risk": man["risk"],
        "permissions": man["permissions"],
        "dependencies": dependencies,
        "issues": issues,
    }


def exit_code(result):
    """Traduz o resultado num código de saída estável."""
    codes = {issue.get("code") for issue in result.get("issues", [])}
    if "SOURCE_MISSING" in codes:
        return EXIT_NOT_FOUND
    if result.get("errors"):
        return EXIT_INVALID
    if "DEPENDENCY_MISSING" in codes:
        return EXIT_DEP
    return EXIT_OK
