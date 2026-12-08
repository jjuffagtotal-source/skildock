"""Servidor JSON-RPC 2.0 sobre stdio, compatível com MCP — **só leitura**.

Expõe três operações: listar skills, ver uma skill e validar uma pasta.
Não instala, não ativa, não executa nada de nenhuma skill, não escreve no disco
(exceto a própria base de dados do DSC, se ainda não existir).

Um pedido por linha JSON; uma resposta por linha JSON; nada mais em stdout.
"""
from __future__ import annotations

import json
import sys

from . import checker, manifest as manifest_mod, permissions, registry
from .paths import plat

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "skilldock"
SERVER_VERSION = "0.3.0"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
APP_ERROR = -32000

INSTRUCTIONS = (
    "Servidor de leitura do Dynamic Skill Connector. Permite consultar que skills existem, "
    "que permissões pedem e se uma pasta de skill é válida. Não instala nem executa skills."
)

TOOLS = [
    {
        "name": "skills_list",
        "description": "Lista as skills conhecidas, opcionalmente filtrando por agente ou tipo.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent": {"type": "string",
                          "description": "claude-code, claude-desktop, codex, opencode, cursor, vscode, windsurf, project, custom"},
                "kind": {"type": "string", "enum": ["code", "document", "hybrid", "mcp"]},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "skills_get",
        "description": "Detalhes de uma skill: versão, hash, permissões pedidas, concedidas e pendentes, onde está instalada.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "nome da skill"}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "skills_check",
        "description": "Valida uma pasta de skill (manifesto, dependências, plataforma) sem instalar nada.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "caminho da pasta da skill"}},
            "required": ["path"],
            "additionalProperties": False,
        },
    },
]


class RpcError(Exception):
    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def _error(rid, code, message, data=None):
    payload = {"code": code, "message": message}
    if data is not None:
        payload["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": payload}


class Handler:
    """Implementa os métodos. Uma única ligação à base, aberta à primeira chamada."""

    def __init__(self, db_path=None):
        self._db_path = db_path
        self._con = None

    # ---------------------------------------------------------- infraestrutura
    @property
    def con(self):
        if self._con is None:
            self._con = registry.connect(self._db_path)
        return self._con

    def close(self):
        if self._con is not None:
            self._con.close()
            self._con = None

    def methods(self):
        return {
            "initialize": self.mcp_initialize,
            "ping": self.ping,
            "tools/list": self.tools_list,
            "tools/call": self.tools_call,
            "skills/list": self.skills_list,
            "skills/get": self.skills_get,
            "skills/check": self.skills_check,
        }

    # ---------------------------------------------------------- handshake
    def mcp_initialize(self, params):
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": INSTRUCTIONS,
        }

    def ping(self, params):
        return {"ok": True, "readOnly": True, "version": SERVER_VERSION, "platform": plat()}

    def tools_list(self, params):
        return {"tools": TOOLS}

    def tools_call(self, params):
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise RpcError(INVALID_PARAMS, "'arguments' deve ser objeto")
        table = {"skills_list": self.skills_list,
                 "skills_get": self.skills_get,
                 "skills_check": self.skills_check}
        handler = table.get(name)
        if handler is None:
            raise RpcError(INVALID_PARAMS, "ferramenta desconhecida: %s" % name)
        try:
            result = handler(arguments)
            is_error = False
        except RpcError as exc:
            result = {"error": exc.message, "code": (exc.data or {}).get("code", "APP_ERROR")}
            is_error = True
        return {
            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
            "isError": is_error,
        }

    # ---------------------------------------------------------- leitura
    def skills_list(self, params):
        agent = params.get("agent")
        kind = params.get("kind")
        rows = registry.list_skills(self.con, agent=agent, kind=kind)
        return [
            {"name": row["name"], "version": row["version"], "kind": row["kind"],
             "description": row["description"], "risk": row["risk"],
             "tools": row["tools"], "origin": row.get("origin")}
            for row in rows
        ]

    def skills_get(self, params):
        name = params.get("name")
        if not name or not str(name).strip():
            raise RpcError(INVALID_PARAMS, "parâmetro 'name' é obrigatório")
        skill = registry.get_skill(self.con, manifest_mod.slug(name))
        if skill is None:
            raise RpcError(APP_ERROR, "skill '%s' não está no registry" % name,
                           {"code": "NOT_FOUND", "name": name})
        granted = permissions.granted(self.con, skill["name"], skill["version"], skill["hash"])
        pending = permissions.missing(skill["permissions"], granted)
        return {
            "name": skill["name"],
            "version": skill["version"],
            "kind": skill["kind"],
            "description": skill["description"],
            "hash": skill["hash"],
            "risk": skill["risk"],
            "folder": skill.get("folder"),
            "permissions": skill["permissions"],
            "granted": granted,
            "pending": [{"scope": scope, "argument": arg} for scope, arg in pending],
            "installs": skill["installs"],
            "issues": skill["issues"],
        }

    def skills_check(self, params):
        path = params.get("path")
        if not path or not str(path).strip():
            raise RpcError(INVALID_PARAMS, "parâmetro 'path' é obrigatório")
        return checker.check_path(path, registry.available_versions(self.con))


def process_request(handler, request):
    """Processa um pedido já descodificado. Devolve resposta ou None (notificação)."""
    if isinstance(request, list):
        if not request:
            return _error(None, INVALID_REQUEST, "lote vazio")
        responses = [r for r in (process_request(handler, item) for item in request) if r]
        return responses or None

    if not isinstance(request, dict):
        return _error(None, INVALID_REQUEST, "pedido deve ser um objeto JSON")

    rid = request.get("id")
    is_notification = "id" not in request
    method = request.get("method")
    if not isinstance(method, str) or not method:
        return None if is_notification else _error(rid, INVALID_REQUEST,
                                                   "campo 'method' ausente")
    params = request.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return None if is_notification else _error(rid, INVALID_PARAMS,
                                                   "'params' deve ser um objeto")

    if method.startswith("notifications/"):
        return None  # initialized, cancelled: nada a responder

    table = handler.methods()
    if method not in table:
        return None if is_notification else _error(rid, METHOD_NOT_FOUND,
                                                   "método desconhecido: %s" % method)
    try:
        result = table[method](params)
    except RpcError as exc:
        return None if is_notification else _error(rid, exc.code, exc.message, exc.data)
    except Exception as exc:  # um pedido mau nunca pode derrubar o servidor
        return None if is_notification else _error(
            rid, INTERNAL_ERROR, "erro interno: %s" % exc, {"type": type(exc).__name__})
    if is_notification:
        return None
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def process_line(handler, line):
    # Alguns clientes Windows (PowerShell, editores) prependem BOM ao primeiro pedido.
    limpo = str(line).lstrip("\ufeff").strip()
    if not limpo:
        return None
    try:
        request = json.loads(limpo)
    except ValueError:
        return _error(None, PARSE_ERROR, "JSON inválido")
    return process_request(handler, request)


def serve(stdin=None, stdout=None, db_path=None, handler=None):
    """Laço principal: uma linha de entrada, uma linha de saída. Nunca escreve em stdout."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    own = handler is None
    handler = handler or Handler(db_path)
    try:
        for line in stdin:
            if not line.strip():
                continue
            response = process_line(handler, line)
            if response is None:
                continue
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()
    except KeyboardInterrupt:
        pass
    finally:
        if own:
            handler.close()
    return 0
