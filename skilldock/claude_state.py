"""Estado real do Claude: plugins habilitados/desabilitados e as skills que eles trazem.

Só leitura. Fonte: `~/.claude/settings.json` (chave `enabledPlugins`) e a árvore
`~/.claude/plugins/`. Não inventa: se não encontrar, devolve vazio.
"""
from __future__ import annotations

import json
import os

from .paths import home


def settings_path():
    return home(".claude", "settings.json")


def read_settings():
    try:
        with open(settings_path(), "r", encoding="utf-8-sig") as fh:
            dados = json.load(fh)
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def enabled_plugins():
    """{'plugin@marketplace': True/False} tal como o Claude guarda."""
    dados = read_settings().get("enabledPlugins")
    if not isinstance(dados, dict):
        return {}
    return {str(chave): bool(valor) for chave, valor in dados.items()}


def plugin_skill_dirs():
    """Diretórios de skills que vivem dentro de plugins instalados."""
    raiz = home(".claude", "plugins")
    saida = []
    if not os.path.isdir(raiz):
        return saida
    for sub in ("cache", "marketplaces"):
        base = os.path.join(raiz, sub)
        if not os.path.isdir(base):
            continue
        try:
            mercados = sorted(os.listdir(base))
        except OSError:
            continue
        for mercado in mercados:
            pasta_mercado = os.path.join(base, mercado)
            if not os.path.isdir(pasta_mercado):
                continue
            for plugin in sorted(os.listdir(pasta_mercado)):
                pasta_plugin = os.path.join(pasta_mercado, plugin)
                if not os.path.isdir(pasta_plugin):
                    continue
                candidatos = [os.path.join(pasta_plugin, "skills")]
                try:
                    versoes = sorted(os.listdir(pasta_plugin))
                except OSError:
                    versoes = []
                for versao in versoes:
                    candidatos.append(os.path.join(pasta_plugin, versao, "skills"))
                for pasta_skills in candidatos:
                    if os.path.isdir(pasta_skills):
                        for entrada in sorted(os.listdir(pasta_skills)):
                            alvo = os.path.join(pasta_skills, entrada)
                            if os.path.isdir(alvo):
                                saida.append({"path": alvo, "name": entrada,
                                              "plugin": plugin, "marketplace": mercado})
    # remover duplicados pelo caminho
    vistos = set()
    unicos = []
    for item in saida:
        chave = os.path.normcase(item["path"])
        if chave in vistos:
            continue
        vistos.add(chave)
        unicos.append(item)
    return unicos


def plugin_is_enabled(nome_plugin, mercado, habilitados=None):
    """True/False se estiver declarado; None se o Claude não diz nada sobre ele."""
    habilitados = enabled_plugins() if habilitados is None else habilitados
    chave = "%s@%s" % (nome_plugin, mercado)
    return habilitados.get(chave)


def disabled_mcp_servers(project_path=None):
    """Servidores MCP desativados — vivem em `~/.claude.json` (por projeto)."""
    try:
        with open(home(".claude.json"), "r", encoding="utf-8-sig") as fh:
            dados = json.load(fh)
    except (OSError, ValueError):
        return []
    if not isinstance(dados, dict):
        return []
    saida = []
    projetos = dados.get("projects")
    if isinstance(projetos, dict):
        for caminho, cfg in projetos.items():
            if project_path and os.path.normcase(caminho) != os.path.normcase(project_path):
                continue
            if not isinstance(cfg, dict):
                continue
            for chave in ("disabledMcpjsonServers", "disabledMcpServers"):
                valor = cfg.get(chave)
                if isinstance(valor, list):
                    saida.extend(str(v) for v in valor)
    return sorted(set(saida))
