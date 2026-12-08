"""Manifesto de skill: leitura de `skill.json` e de `SKILL.md`, hash e validação."""
from __future__ import annotations

import hashlib
import json
import os
import re

from . import permissions
from .paths import SKIP_DIRS

VALID_KINDS = {"code", "document", "hybrid", "mcp"}
VALID_PLATFORMS = {"win", "linux", "mac"}
_VER_RE = re.compile(r"^\d+(\.\d+)*([-+][A-Za-z0-9.\-]+)?$")


def slug(text):
    out = re.sub(r"[^a-z0-9._-]+", "-", str(text).strip().lower()).strip("-")
    return out or "skill"


def tree_hash(root):
    """sha256 estável: caminhos relativos ordenados + conteúdo (ignora mtime)."""
    digest = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fname in sorted(filenames):
            full = os.path.join(dirpath, fname)
            rel = os.path.relpath(full, root).replace("\\", "/")
            digest.update(rel.encode("utf-8", "replace"))
            digest.update(b"\0")
            try:
                with open(full, "rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        digest.update(chunk)
            except OSError:
                digest.update(b"<unreadable>")
            digest.update(b"\0")
    return digest.hexdigest()


def read_frontmatter(text):
    """Devolve (meta, corpo). Frontmatter YAML simples, sem dependências."""
    stripped = str(text or "").lstrip("\ufeff").lstrip()
    if not stripped.startswith("---"):
        return {}, str(text or "")
    parts = stripped.split("---", 2)
    if len(parts) < 3:
        return {}, str(text or "")
    meta = {}
    for line in parts[1].splitlines():
        line = line.rstrip()
        if not line or line.lstrip().startswith("#") or ":" not in line:
            continue
        if line.startswith((" ", "\t")):
            continue  # listas YAML aninhadas: ignoradas de propósito
        key, value = line.split(":", 1)
        meta[key.strip()] = value.strip().strip('"').strip("'")
    return meta, parts[2]


def resolve_version(raw, hsh):
    """Versão explícita se existir; senão identidade derivada do conteúdo."""
    text = str(raw or "").strip()
    if text:
        return text
    return "0.0.0+" + (hsh or "0" * 8)[:8]


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value]
    return [str(value)]


def _issue(code, field, message, severity="error"):
    return {"code": code, "field": field, "message": message, "severity": severity}


def load(folder):
    """Lê uma pasta de skill. Devolve (manifesto|None, issues).

    None significa: a pasta não é uma skill (sem skill.json nem SKILL.md).
    """
    sj = os.path.join(folder, "skill.json")
    md = os.path.join(folder, "SKILL.md")
    has_sj = os.path.isfile(sj)
    has_md = os.path.isfile(md)
    if not has_sj and not has_md:
        return None, []
    issues = []
    data = {}
    if has_sj:
        try:
            with open(sj, "r", encoding="utf-8-sig") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            return None, [_issue("MANIFEST_INVALID", "skill.json", "não foi possível ler: %s" % exc)]
        if not isinstance(data, dict):
            return None, [_issue("MANIFEST_INVALID", "skill.json", "deve ser um objeto JSON")]
    meta = {}
    if has_md:
        try:
            with open(md, "r", encoding="utf-8-sig") as fh:
                meta, _body = read_frontmatter(fh.read())
        except OSError as exc:
            issues.append(_issue("MANIFEST_INVALID", "SKILL.md", "não foi possível ler: %s" % exc,
                                 "warning"))

    hsh = tree_hash(folder)
    merged = dict(data)
    for key, value in meta.items():
        merged.setdefault(key, value)
    if not merged.get("name"):
        merged["name"] = os.path.basename(folder.rstrip("\\/"))

    entrypoint = merged.get("entrypoint") if isinstance(merged.get("entrypoint"), dict) else None
    kind = str(merged.get("kind") or "").strip().lower()
    if kind not in VALID_KINDS:
        if entrypoint and has_md:
            kind = "hybrid"
        elif entrypoint:
            kind = "code"
        elif str(merged.get("mcp") or "").strip() or isinstance(merged.get("mcp"), dict):
            kind = "mcp"
        else:
            kind = "document"

    perms, perm_issues = permissions.normalize(merged.get("permissions"))
    issues.extend(perm_issues)

    tools = merged.get("tools")
    if not isinstance(tools, list):
        tools = []

    manifest = {
        "name": slug(merged.get("name")),
        "raw_name": str(merged.get("name")),
        "version": resolve_version(merged.get("version"), hsh),
        "version_explicit": bool(str(merged.get("version") or "").strip()),
        "kind": kind,
        "description": str(merged.get("description") or "").strip(),
        "author": merged.get("author") if isinstance(merged.get("author"), dict) else {},
        "license": str(merged.get("license") or ""),
        "entrypoint": entrypoint,
        "tools": [t for t in tools if isinstance(t, (dict, str))],
        "permissions": perms,
        "dependencies": merged.get("dependencies") if isinstance(merged.get("dependencies"), dict) else {},
        "platforms": [p for p in _as_list(merged.get("platforms")) if p],
        "hash": hsh,
        "folder": folder,
        "origin": "skill.json" if has_sj else "SKILL.md",
        "has_doc": has_md,
    }
    manifest["tools_count"] = len(manifest["tools"])
    manifest["risk"] = permissions.risk_of(perms)
    issues.extend(validate(manifest))
    manifest["issues"] = issues
    return manifest, issues


def validate(man):
    """Valida um manifesto já normalizado. Devolve issues (nunca lança)."""
    issues = []
    name = man.get("raw_name") or man.get("name") or ""
    if not str(name).strip():
        issues.append(_issue("MANIFEST_INVALID", "name", "obrigatório"))
    if man.get("version_explicit") and not _VER_RE.match(str(man.get("version"))):
        issues.append(_issue("MANIFEST_INVALID", "version",
                             "formato inesperado: %s (use 1.2.3)" % man.get("version"),
                             "warning"))
    if man.get("kind") not in VALID_KINDS:
        issues.append(_issue("MANIFEST_INVALID", "kind", "tipo inválido: %s" % man.get("kind")))
    if man.get("kind") in ("code", "hybrid"):
        entry = man.get("entrypoint") or {}
        if not entry.get("command"):
            issues.append(_issue("MANIFEST_INVALID", "entrypoint",
                                 "tipo '%s' exige entrypoint.command" % man.get("kind")))
    if man.get("kind") == "document" and man.get("entrypoint"):
        issues.append(_issue("MANIFEST_INVALID", "entrypoint",
                             "tipo document não deve declarar entrypoint", "warning"))
    platforms = man.get("platforms") or []
    for platform in platforms:
        if platform not in VALID_PLATFORMS:
            issues.append(_issue("PLATFORM_UNSUPPORTED", "platforms",
                                 "plataforma desconhecida: %s" % platform, "warning"))
    if not man.get("description"):
        issues.append(_issue("MANIFEST_INVALID", "description", "recomendado preencher",
                             "warning"))
    return issues


def errors_only(issues):
    return [i for i in issues if i.get("severity", "error") == "error"]


def compatible_with_platform(man, platform):
    platforms = man.get("platforms") or []
    return not platforms or platform in platforms
