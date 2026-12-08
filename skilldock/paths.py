"""Localizações: plataforma, diretórios de estado e fontes de skills/MCP."""
from __future__ import annotations

import os
import sys

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".idea"}
MCP_KEYS = ("mcpServers", "mcp", "servers")


def home(*parts):
    return os.path.join(os.path.expanduser("~"), *parts)


def plat():
    if sys.platform.startswith("win"):
        return "win"
    if sys.platform == "darwin":
        return "mac"
    return "linux"


def config_base():
    p = plat()
    if p == "win":
        return os.environ.get("APPDATA") or home("AppData", "Roaming")
    if p == "mac":
        return home("Library", "Application Support")
    return os.environ.get("XDG_CONFIG_HOME") or home(".config")


def state_dir():
    d = os.environ.get("SKILLDOCK_HOME") or home(".skilldock")
    os.makedirs(d, exist_ok=True)
    return d


def _abs(path):
    """Caminho absoluto e normalizado — o registry nunca guarda caminhos relativos."""
    return os.path.abspath(os.path.normpath(str(path)))


def skill_sources(extra=()):
    """Fontes de diretórios de skills, por agente. Ordem estável."""
    cfg = config_base()
    rows = [
        ("claude-code", home(".claude", "skills")),
        ("claude-desktop", os.path.join(cfg, "Claude", "skills")),
        ("codex", home(".codex", "skills")),
        ("opencode", os.path.join(cfg, "opencode", "skills")),
        ("skilldock", home(".skilldock", "skills")),
        ("project", os.path.join(os.getcwd(), ".claude", "skills")),
        ("project", os.path.join(os.getcwd(), ".skilldock", "skills")),
    ]
    rows += [("custom", p) for p in extra]
    return [{"agent": a, "kind": "skills", "path": _abs(p)} for a, p in rows]


def mcp_sources(extra=()):
    """Ficheiros de configuração que podem conter servidores MCP."""
    cfg = config_base()
    rows = [
        ("claude-desktop", os.path.join(cfg, "Claude", "claude_desktop_config.json")),
        ("claude-code", home(".claude.json")),
        ("codex", home(".codex", "config.toml")),
        ("cursor", home(".cursor", "mcp.json")),
        ("vscode", os.path.join(cfg, "Code", "User", "mcp.json")),
        ("vscode", os.path.join(os.getcwd(), ".vscode", "mcp.json")),
        ("windsurf", home(".codeium", "windsurf", "mcp_config.json")),
        ("opencode", os.path.join(cfg, "opencode", "opencode.json")),
        ("project", os.path.join(os.getcwd(), ".mcp.json")),
    ]
    rows += [("custom", p) for p in extra]
    return [{"agent": a, "kind": "mcp", "path": _abs(p)} for a, p in rows]
