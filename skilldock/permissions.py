"""Sistema de permissões declarativo do DSC.

Escopos conhecidos, normalização, concessões (SQLite) e deteção de escalada.
Tudo negado por omissão: uma permissão só vale se tiver uma linha em `grants`
que case com (skill, versão, hash) — assim uma atualização que reescreve a skill
não herda silenciosamente os poderes da versão anterior.
"""
from __future__ import annotations

SCOPE_SPEC = {
    "fs.read": {"args": True, "risk": "low", "help": "ler ficheiros dentro dos caminhos"},
    "fs.write": {"args": True, "risk": "high", "help": "escrever dentro dos caminhos"},
    "net": {"args": True, "risk": "medium", "help": "ligações de saída para hosts"},
    "process.exec": {"args": True, "risk": "high", "help": "lançar executáveis"},
    "env": {"args": True, "risk": "low", "help": "ler variáveis de ambiente"},
    "ui": {"args": False, "risk": "low", "help": "mostrar janelas e notificações"},
}
ANY = "*"


def _issue(field, message, severity="error", code="MANIFEST_INVALID"):
    return {"code": code, "field": field, "message": message, "severity": severity}


def normalize(raw):
    """Converte `permissions` do manifesto em {escopo: [args ordenados]}.

    Aceita: {"fs.read": ["a", "b"]}, {"ui": true}, {"fs.read": "a"}.
    Devolve (perms, issues) — nunca lança.
    """
    perms = {}
    issues = []
    if raw is None:
        return perms, issues
    if not isinstance(raw, dict):
        return perms, [_issue("permissions", "deve ser um objeto")]
    for scope, value in raw.items():
        spec = SCOPE_SPEC.get(scope)
        if spec is None:
            issues.append(_issue("permissions." + str(scope),
                                 "escopo desconhecido (válidos: %s)" % ", ".join(sorted(SCOPE_SPEC))))
            continue
        if not spec["args"]:
            if value in (False, None, [], {}):
                continue
            perms[scope] = []
            continue
        if value in (None, False):
            continue
        if isinstance(value, str):
            values = [value]
        elif isinstance(value, (list, tuple, set)):
            values = [str(v) for v in value]
        else:
            issues.append(_issue("permissions." + scope, "deve ser lista de strings"))
            continue
        clean = sorted({v.strip() for v in values if str(v).strip()})
        if not clean:
            continue
        if ANY in clean:
            issues.append(_issue("permissions." + scope,
                                 "curinga '*' não é permitido; enumere os valores", "error"))
            continue
        perms[scope] = clean
    return perms, issues


def flatten(perms):
    """{escopo: [args]} -> {("escopo", "arg")} com '*' para escopos sem args."""
    out = set()
    for scope, args in (perms or {}).items():
        if not SCOPE_SPEC.get(scope, {}).get("args", True):
            out.add((scope, ANY))
        else:
            for arg in args or []:
                out.add((scope, arg))
    return out


def risk_of(perms):
    """Maior risco entre os escopos pedidos."""
    order = {"low": 0, "medium": 1, "high": 2}
    worst = "low"
    for scope in (perms or {}):
        r = SCOPE_SPEC.get(scope, {}).get("risk", "high")
        if order[r] > order[worst]:
            worst = r
    return worst


# ------------------------------------------------------------------ store
def ensure_schema(con):
    con.execute(
        """CREATE TABLE IF NOT EXISTS grants(
               skill TEXT NOT NULL, version TEXT NOT NULL, hash TEXT NOT NULL,
               scope TEXT NOT NULL, argument TEXT NOT NULL DEFAULT '',
               granted_at TEXT NOT NULL, actor TEXT NOT NULL DEFAULT 'cli',
               PRIMARY KEY(skill, version, hash, scope, argument))"""
    )
    con.commit()


def granted(con, skill, version=None, hsh=None):
    """Concessões de uma skill; filtra por versão/hash se indicados."""
    sql = "SELECT scope, argument FROM grants WHERE skill = ?"
    params = [skill]
    if version is not None:
        sql += " AND version = ?"
        params.append(version)
    if hsh is not None:
        sql += " AND hash = ?"
        params.append(hsh)
    out = {}
    for scope, arg in con.execute(sql, params):
        out.setdefault(scope, [])
        if arg and arg != ANY:
            out[scope].append(arg)
        elif scope not in out:
            out[scope] = []
    return out


def grant(con, skill, version, hsh, scope, args=None, actor="cli", ts="1970-01-01T00:00:00Z"):
    """Concede escopo. `args` None/vazio é válido para escopos sem argumentos."""
    if scope not in SCOPE_SPEC:
        raise ValueError("escopo desconhecido: %s" % scope)
    needs = SCOPE_SPEC[scope]["args"]
    values = []
    if needs:
        values = sorted({str(a).strip() for a in (args or []) if str(a).strip()})
        if not values:
            raise ValueError("escopo %s exige pelo menos um valor" % scope)
        if ANY in values:
            raise ValueError("curinga '*' não é permitido")
    else:
        values = [ANY]
    for value in values:
        con.execute(
            "INSERT OR IGNORE INTO grants(skill, version, hash, scope, argument, granted_at, actor)"
            " VALUES (?,?,?,?,?,?,?)",
            (skill, version, hsh, scope, value, ts, actor),
        )
    con.commit()
    return values


def revoke(con, skill, scope=None, version=None, hsh=None):
    sql = "DELETE FROM grants WHERE skill = ?"
    params = [skill]
    if scope:
        sql += " AND scope = ?"
        params.append(scope)
    if version:
        sql += " AND version = ?"
        params.append(version)
    if hsh:
        sql += " AND hash = ?"
        params.append(hsh)
    cur = con.execute(sql, params)
    con.commit()
    return cur.rowcount


def missing(declared, granted_perms):
    """Pares (escopo, arg) pedidos e não concedidos."""
    return sorted(flatten(declared) - flatten(granted_perms))


def is_granted(declared, granted_perms, scope, arg=None):
    if scope not in SCOPE_SPEC:
        return False
    key = (scope, arg if SCOPE_SPEC[scope]["args"] else ANY)
    return key in flatten(granted_perms)


def needs_approval(declared, granted_perms):
    """Escalada: o que a versão atual pede e a concessão existente não cobre."""
    return missing(declared, granted_perms)
