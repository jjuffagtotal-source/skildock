"""Buscar skills no GitHub e instalar de forma reversível.

Fluxo de instalação:
  procurar → baixar zip do repositório → encontrar pastas com SKILL.md/skill.json →
  validar com o manifesto → copiar para ~/.claude/skills (com backup do que existir).

Segurança: nada é executado. A instalação só copia ficheiros, e o zip é extraído num
diretório temporário antes de qualquer validação.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from . import manifest as manifest_mod
from .paths import home, state_dir

API = "https://api.github.com/search/repositories"
AGENTE = "SkillDock/0.3 (+https://github.com/)"


class GitHubError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _pedido(url, timeout=20):
    req = urllib.request.Request(url, headers={
        "User-Agent": AGENTE,
        "Accept": "application/vnd.github+json",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resposta:
            return resposta.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            raise GitHubError("LIMITE_DA_API",
                              "o GitHub limitou os pedidos (60/hora sem token). "
                              "Tente de novo mais tarde ou defina GITHUB_TOKEN.")
        raise GitHubError("HTTP_%d" % exc.code, "GitHub respondeu %d" % exc.code)
    except urllib.error.URLError as exc:
        raise GitHubError("SEM_REDE", "não consegui ligar ao GitHub: %s" % exc.reason)


def procurar(termo, limite=10, timeout=20):
    """Procura repositórios que pareçam conter skills de agente."""
    termo = (termo or "").strip()
    if not termo:
        raise GitHubError("TERMO_VAZIO", "diga o que procurar")
    consulta = "%s skill claude" % termo
    url = "%s?q=%s&sort=stars&order=desc&per_page=%d" % (
        API, urllib.parse.quote(consulta), max(1, min(limite, 30)))
    dados = json.loads(_pedido(url, timeout).decode("utf-8", "replace"))
    saida = []
    for item in dados.get("items", []):
        saida.append({
            "full_name": item.get("full_name", ""),
            "descricao": (item.get("description") or "")[:200],
            "estrelas": item.get("stargazers_count", 0),
            "url": item.get("html_url", ""),
            "ramo": item.get("default_branch") or "main",
            "atualizado": (item.get("updated_at") or "")[:10],
        })
    return saida


def baixar_repo(full_name, ramo="main", timeout=120):
    """Baixa o zip do repositório e extrai num diretório temporário. Devolve o caminho."""
    if "/" not in full_name:
        raise GitHubError("REPO_INVALIDO", "use o formato dono/repositorio")
    url = "https://codeload.github.com/%s/zip/refs/heads/%s" % (full_name, ramo)
    dados = _pedido(url, timeout)          # pode ser grande; timeout generoso
    pasta = tempfile.mkdtemp(prefix="skilldock-gh-")
    zip_path = os.path.join(pasta, "repo.zip")
    with open(zip_path, "wb") as fh:
        fh.write(dados)
    try:
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(pasta)
    except zipfile.BadZipFile:
        raise GitHubError("ZIP_INVALIDO", "o ficheiro baixado não é um zip válido")
    finally:
        try:
            os.remove(zip_path)
        except OSError:
            pass
    for nome in os.listdir(pasta):
        caminho = os.path.join(pasta, nome)
        if os.path.isdir(caminho):
            return caminho
    return pasta


def encontrar_skills(raiz, profundidade=4):
    """Pastas dentro do repositório que contêm SKILL.md ou skill.json (sem repetir nomes)."""
    achados = []
    vistos = set()
    base = os.path.abspath(raiz)
    for dirpath, dirnames, filenames in os.walk(base):
        nivel = dirpath.count(os.sep) - base.count(os.sep)
        if nivel > profundidade:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames
                       if d not in (".git", "node_modules", "__pycache__", "dist", "build")]
        if "SKILL.md" in filenames or "skill.json" in filenames:
            man, issues = manifest_mod.load(dirpath)
            if man is None or man["name"] in vistos:
                continue
            vistos.add(man["name"])
            achados.append({"pasta": dirpath, "name": man["name"], "kind": man["kind"],
                            "version": man["version"], "description": man["description"],
                            "erros": manifest_mod.errors_only(issues)})
    return achados


def resumo_conteudo(pasta):
    """Conta o que vai ser copiado: documentos, scripts e outros ficheiros."""
    codigo = {".py", ".js", ".ts", ".mjs", ".cjs", ".ps1", ".sh", ".bat", ".cmd",
              ".exe", ".dll", ".jar", ".rb", ".pl", ".php"}
    documentos = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv"}
    contagem = {"total": 0, "documentos": 0, "codigo": 0, "outros": 0, "tamanho": 0}
    for dirpath, dirnames, filenames in os.walk(pasta):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", "node_modules")]
        for nome in filenames:
            contagem["total"] += 1
            try:
                contagem["tamanho"] += os.path.getsize(os.path.join(dirpath, nome))
            except OSError:
                pass
            extensao = os.path.splitext(nome)[1].lower()
            if extensao in codigo:
                contagem["codigo"] += 1
            elif extensao in documentos:
                contagem["documentos"] += 1
            else:
                contagem["outros"] += 1
    return contagem


def destino_padrao():
    return home(".claude", "skills")


def plano_instalacao(origem, destino_base=None, nome=None):
    """Decide o caminho final e se há substituição — sem tocar em nada."""
    destino_base = destino_base or destino_padrao()
    alvo = nome or os.path.basename(os.path.abspath(origem))
    final = os.path.join(destino_base, manifest_mod.slug(alvo))
    existe = os.path.isdir(final)
    backup = ""
    if existe:
        backup = os.path.join(state_dir(), "backups",
                              "%s-%s" % (manifest_mod.slug(alvo),
                                         time.strftime("%Y%m%d-%H%M%S")))
    return {"origem": os.path.abspath(origem), "destino": final,
            "existe": existe, "backup": backup}


def instalar(origem, destino_base=None, nome=None, dry_run=False):
    """Copia a pasta da skill para ~/.claude/skills. Nada é apagado (backup se existir)."""
    plano = plano_instalacao(origem, destino_base, nome)
    man, issues = manifest_mod.load(plano["origem"])
    if man is None:
        raise GitHubError("SKILL_INVALIDA", "sem SKILL.md nem skill.json em %s" % plano["origem"])
    erros = manifest_mod.errors_only(issues)
    if erros:
        raise GitHubError("SKILL_INVALIDA", "; ".join(e["message"] for e in erros))
    plano.update({"name": man["name"], "version": man["version"], "kind": man["kind"],
                  "hash": man["hash"], "dry_run": dry_run})
    if dry_run:
        plano["done"] = False
        return plano
    os.makedirs(os.path.dirname(plano["destino"]), exist_ok=True)
    if plano["existe"]:
        os.makedirs(os.path.dirname(plano["backup"]), exist_ok=True)
        shutil.move(plano["destino"], plano["backup"])
    shutil.copytree(plano["origem"], plano["destino"])
    plano["done"] = True
    return plano
