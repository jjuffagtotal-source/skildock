"""Tradução de descrições de skills para pt-BR, com cache e provedores plugáveis.

Dois níveis:
  - curado: `traducoes_ptbr.json` (revisado, vai no repositório)
  - automático: este módulo, usando a chave do próprio usuário, com cache local por hash

Nada do que é traduzido automaticamente vai para o repositório: fica em
`~/.skilldock/traducoes-auto.json`, na máquina de quem traduziu. Isso evita
redistribuir texto de terceiros sem licença.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from .paths import state_dir

BASE_PADRAO = os.environ.get("SKILLDOCK_LLM_BASE") or "https://api.deepseek.com/v1"
MODELO_PADRAO = os.environ.get("SKILLDOCK_LLM_MODEL") or "deepseek-chat"
CHAVES = ("SKILLDOCK_LLM_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY")

PROMPT = (
    "Você é tradutor técnico. Traduza para o português do Brasil a descrição abaixo de uma "
    "'skill' de agente de IA (arquivo SKILL.md).\n"
    "Formato: no máximo 2 frases e 320 caracteres. A primeira diz o que a skill FAZ; a segunda "
    "diz QUANDO usar (só se o original indicar).\n"
    "Regras: comece com um verbo; não invente capacidades; mantenha termos técnicos em inglês "
    "(git, MCP, SEO, CTR, prompt, JSON); sem markdown; responda só com a tradução.\n\n"
    "Skill: %s\n"
    "Descrição original: %s"
)


class TraducaoError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# ------------------------------------------------------------------ cache
def caminho_cache():
    return os.path.join(state_dir(), "traducoes-auto.json")


def _ler_cache():
    try:
        with open(caminho_cache(), "r", encoding="utf-8") as fh:
            dados = json.load(fh)
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def _gravar_cache(dados):
    caminho = caminho_cache()
    temporario = caminho + ".tmp"
    with open(temporario, "w", encoding="utf-8") as fh:
        json.dump(dados, fh, indent=2, ensure_ascii=False)
    os.replace(temporario, caminho)


def chave_cache(nome, hash_skill=None):
    return "%s@%s" % (nome, (hash_skill or "")[:8])


_MARCADORES_PT = ("ção", "ções", "não", "você", " para ", " quando ", " com ", " uma ",
                  " dos ", " das ", " pelo ", " pela ", " seu ", " sua ", " é ")
_MARCADORES_EN = (" the ", " and ", " when ", " use ", " with ", " for ", " this ",
                  " that ", " you ", " your ")


def parece_portugues(texto):
    """Heurística barata: evita dizer 'falta tradução' a um texto que já está em português."""
    t = " %s " % (texto or "").lower()
    if len(t) < 12:
        return False
    pt = sum(1 for m in _MARCADORES_PT if m in t)
    en = sum(1 for m in _MARCADORES_EN if m in t)
    return pt >= 1 and pt > en


def do_cache(nome, hash_skill=None):
    """Tradução automática já feita para esta versão? Devolve o texto ou ''."""
    entrada = _ler_cache().get(chave_cache(nome, hash_skill))
    if isinstance(entrada, dict):
        return str(entrada.get("resumo") or "")
    return ""


def info_cache(nome, hash_skill=None):
    entrada = _ler_cache().get(chave_cache(nome, hash_skill))
    return entrada if isinstance(entrada, dict) else {}


# ------------------------------------------------------------------ provedor
def chave_api(valor=None):
    if valor:
        return valor
    for nome in CHAVES:
        if os.environ.get(nome):
            return os.environ[nome]
    return ""


def chamar_llm(descricao, nome="", base=None, modelo=None, chave=None, timeout=60):
    """Chamada única a uma API compatível com OpenAI. Devolve o texto traduzido."""
    descricao = (descricao or "").strip()
    if not descricao:
        raise TraducaoError("EMPTY_INPUT", "descrição vazia")
    segredo = chave_api(chave)
    if not segredo:
        raise TraducaoError(
            "NO_KEY",
            "sem chave: defina SKILLDOCK_LLM_KEY, DEEPSEEK_API_KEY ou OPENAI_API_KEY")

    base = (base or BASE_PADRAO).rstrip("/")
    modelo = modelo or MODELO_PADRAO
    corpo = json.dumps({
        "model": modelo,
        "messages": [{"role": "user", "content": PROMPT % (nome or "?", descricao[:4000])}],
        "temperature": 0.1,
        "max_tokens": 400,
    }).encode("utf-8")
    pedido = urllib.request.Request(
        base + "/chat/completions", data=corpo, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + segredo})
    try:
        with urllib.request.urlopen(pedido, timeout=timeout) as resposta:
            dados = json.loads(resposta.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detalhe = exc.read().decode("utf-8", "replace")[:200]
        raise TraducaoError("HTTP_%d" % exc.code, "falha da API: %s" % detalhe)
    except urllib.error.URLError as exc:
        raise TraducaoError("SEM_REDE", "não consegui ligar: %s" % exc.reason)
    except ValueError:
        raise TraducaoError("RESPOSTA_INVALIDA", "a API devolveu algo que não é JSON")

    try:
        texto = dados["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise TraducaoError("RESPOSTA_INVALIDA", "resposta sem 'choices'")
    texto = " ".join(str(texto).split()).strip().strip('"').strip("'")
    if not texto:
        raise TraducaoError("RESPOSTA_VAZIA", "a API devolveu texto vazio")
    return texto[:600]


def traduzir(nome, descricao, hash_skill=None, gravar=False, base=None, modelo=None,
             chave_api_key=None, usar_cache=True):
    """Traduz uma skill. Devolve dict com resumo, origem e se ficou guardado."""
    if usar_cache:
        guardado = info_cache(nome, hash_skill)
        if guardado.get("resumo"):
            return {"resumo": guardado["resumo"], "origem": "cache",
                    "modelo": guardado.get("modelo", ""), "guardado": True}
    texto = chamar_llm(descricao, nome, base=base, modelo=modelo, chave=chave_api_key)
    if gravar:
        dados = _ler_cache()
        dados[chave_cache(nome, hash_skill)] = {
            "resumo": texto,
            "modelo": modelo or MODELO_PADRAO,
            "hash": (hash_skill or "")[:8],
            "data": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        _gravar_cache(dados)
    return {"resumo": texto, "origem": "api", "modelo": modelo or MODELO_PADRAO,
            "guardado": bool(gravar)}
