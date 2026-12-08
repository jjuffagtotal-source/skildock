"""Registry SQLite. Compatível com a base criada na v0.1 (só acrescenta colunas)."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone

from . import permissions
from .paths import state_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS skills(
    name TEXT PRIMARY KEY, version TEXT, kind TEXT, description TEXT,
    hash TEXT, permissions TEXT, tools INTEGER, updated TEXT);
CREATE TABLE IF NOT EXISTS installs(
    name TEXT, agent TEXT, mode TEXT, path TEXT, hash TEXT,
    PRIMARY KEY(name, agent, path));
CREATE TABLE IF NOT EXISTS mcps(
    name TEXT, agent TEXT, command TEXT, path TEXT,
    PRIMARY KEY(name, agent, path));
CREATE TABLE IF NOT EXISTS sources(
    agent TEXT, kind TEXT, path TEXT, present INTEGER, seen TEXT,
    PRIMARY KEY(agent, kind, path));
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, kind TEXT, detail TEXT);
"""

EXTRA_COLUMNS = {
    "skills": [("origin", "TEXT"), ("risk", "TEXT"), ("issues", "TEXT"),
               ("deps", "TEXT"), ("folder", "TEXT")],
}


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path=None):
    """Abre (e migra) a base. path explícito serve para testes."""
    if path is None:
        path = os.path.join(state_dir(), "state.db")
    folder = os.path.dirname(os.path.abspath(path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    existing = {row["name"] for row in con.execute("PRAGMA table_info(skills)")}
    for column, ctype in EXTRA_COLUMNS["skills"]:
        if column not in existing:
            con.execute("ALTER TABLE skills ADD COLUMN %s %s" % (column, ctype))
    permissions.ensure_schema(con)
    con.commit()
    return con


def log_event(con, kind, detail):
    con.execute("INSERT INTO events(ts, kind, detail) VALUES (?,?,?)", (now(), kind, str(detail)))
    con.commit()


def save_scan(con, sources, skills, installs, mcps):
    """Substitui o resultado do último varrimento (scan é idempotente)."""
    con.execute("DELETE FROM installs")
    con.execute("DELETE FROM mcps")
    con.execute("DELETE FROM sources")
    for src in sources:
        con.execute("INSERT OR REPLACE INTO sources VALUES (?,?,?,?,?)",
                    (src["agent"], src["kind"], src["path"], int(src["present"]), now()))
    for skill in skills:
        con.execute(
            """INSERT OR REPLACE INTO skills(
                   name, version, kind, description, hash, permissions, tools, updated,
                   origin, risk, issues, deps, folder)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (skill["name"], skill["version"], skill["kind"], skill["description"][:200],
             skill["hash"], json.dumps(skill["permissions"], ensure_ascii=False),
             skill["tools_count"], now(), skill["origin"], skill["risk"],
             json.dumps(skill["issues"], ensure_ascii=False),
             json.dumps(skill["dependencies"], ensure_ascii=False), skill["folder"]),
        )
    for install in installs:
        con.execute("INSERT OR REPLACE INTO installs VALUES (?,?,?,?,?)",
                    (install["name"], install["agent"], install["mode"],
                     install["path"], install["hash"]))
    for item in mcps:
        con.execute("INSERT OR REPLACE INTO mcps VALUES (?,?,?,?)",
                    (item["name"], item["agent"], item["command"], item["path"]))
    # Podar skills que já não existem em nenhuma fonte (o registry espelha o último scan).
    con.execute("CREATE TEMP TABLE IF NOT EXISTS _scan_names(name TEXT PRIMARY KEY)")
    con.execute("DELETE FROM _scan_names")
    con.executemany("INSERT OR IGNORE INTO _scan_names(name) VALUES (?)",
                    [(skill["name"],) for skill in skills])
    con.execute("DELETE FROM skills WHERE name NOT IN (SELECT name FROM _scan_names)")
    con.execute("DROP TABLE _scan_names")
    con.commit()
    log_event(con, "scan", json.dumps({"skills": len(skills), "installs": len(installs),
                                       "mcps": len(mcps)}))


def get_skill(con, name):
    row = con.execute("SELECT * FROM skills WHERE name = ?", (name,)).fetchone()
    if row is None:
        return None
    skill = dict(row)
    try:
        skill["permissions"] = json.loads(skill.get("permissions") or "{}")
    except ValueError:
        skill["permissions"] = {}
    try:
        skill["issues"] = json.loads(skill.get("issues") or "[]")
    except ValueError:
        skill["issues"] = []
    try:
        skill["dependencies"] = json.loads(skill.get("deps") or "{}")
    except ValueError:
        skill["dependencies"] = {}
    skill["installs"] = [dict(r) for r in con.execute(
        "SELECT agent, mode, path, hash FROM installs WHERE name = ? ORDER BY agent, path", (name,))]
    return skill


def list_skills(con, agent=None, kind=None):
    sql = "SELECT * FROM skills WHERE 1=1"
    params = []
    if kind:
        sql += " AND kind = ?"
        params.append(kind)
    if agent:
        sql += " AND EXISTS (SELECT 1 FROM installs i WHERE i.name = skills.name AND i.agent = ?)"
        params.append(agent)
    sql += " ORDER BY name"
    return [dict(r) for r in con.execute(sql, params)]


def list_mcps(con, agent=None):
    sql = "SELECT name, agent, command, path FROM mcps"
    params = []
    if agent:
        sql += " WHERE agent = ?"
        params.append(agent)
    sql += " ORDER BY agent, name"
    return [dict(r) for r in con.execute(sql, params)]


def available_versions(con):
    return {row["name"]: row["version"] for row in con.execute("SELECT name, version FROM skills")}


def missing_installs(con):
    return [dict(row) for row in con.execute("SELECT name, agent, path FROM installs")
            if not os.path.exists(row["path"])]


def conflicts(con):
    return [dict(row) for row in con.execute(
        """SELECT name, COUNT(DISTINCT hash) AS versions FROM installs
           GROUP BY name HAVING COUNT(DISTINCT hash) > 1""")]
