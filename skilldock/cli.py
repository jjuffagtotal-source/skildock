"""CLI do Dynamic Skill Connector.

Códigos de saída (estáveis, para integração):
  0 sucesso · 1 não encontrado · 2 manifesto/validação falhou
  3 permissão negada · 4 dependência em falta
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import deps as deps_mod
from . import checker, discovery, github_skills, manifest as manifest_mod, permissions, registry, rpc, translate, traducoes
from .paths import plat, state_dir

EXIT_OK, EXIT_NOT_FOUND, EXIT_INVALID, EXIT_DENIED, EXIT_DEP = 0, 1, 2, 3, 4


def _emit(payload, as_json, human):
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        human(payload)


def _print_issues(issues, prefix="  "):
    for issue in issues:
        tag = "[ERRO]" if issue.get("severity", "error") == "error" else "[AVISO]"
        print("%s%s %s: %s" % (prefix, tag, issue.get("field", "?"), issue.get("message", "")))


# ------------------------------------------------------------------ scan
def cmd_scan(args):
    con = registry.connect()
    result = discovery.scan_to_db(con, args.path or [], [])
    if args.json:
        _emit({
            "sources": {"total": len(result["sources"]),
                        "present": sum(1 for s in result["sources"] if s["present"])},
            "skills": [{"name": s["name"], "version": s["version"], "kind": s["kind"],
                        "tools": s["tools_count"], "risk": s["risk"]} for s in result["skills"]],
            "installs": len(result["installs"]),
            "mcps": result["mcps"],
            "issues": result["issues"],
        }, True, None)
        return EXIT_OK
    present = sum(1 for s in result["sources"] if s["present"])
    print("Fontes presentes: %d/%d" % (present, len(result["sources"])))
    print("\nSkills (%d):" % len(result["skills"]))
    print("  %-30s %-14s %-9s %5s %6s" % ("NOME", "VERSÃO", "TIPO", "TOOLS", "LOCAIS"))
    counts = {}
    for install in result["installs"]:
        counts[install["name"]] = counts.get(install["name"], 0) + 1
    for skill in sorted(result["skills"], key=lambda s: s["name"]):
        print("  %-30s %-14s %-9s %5d %6d" % (
            skill["name"][:30], skill["version"][:14], skill["kind"],
            skill["tools_count"], counts.get(skill["name"], 0)))
    if result["mcps"]:
        print("\nServidores MCP (%d):" % len(result["mcps"]))
        for item in result["mcps"]:
            print("  %-26s %-14s %s" % (item["name"][:26], item["agent"], item["command"][:60]))
    if result["issues"]:
        print("\nAvisos do varrimento:")
        _print_issues(result["issues"])
    print("\nRegistry: %s" % os.path.join(state_dir(), "state.db"))
    return EXIT_OK


# ------------------------------------------------------------------ list
def cmd_list(args):
    con = registry.connect()
    rows = registry.list_skills(con, agent=args.agent, kind=args.kind)
    if args.json:
        _emit([{"name": r["name"], "version": r["version"], "kind": r["kind"],
                "description": r["description"], "risk": r["risk"]} for r in rows], True, None)
        return EXIT_OK
    if not rows:
        print("Registry vazio para este filtro. Corre: skilldock scan")
        return EXIT_OK
    for row in rows:
        print("%s  %s  [%s]" % (row["name"], row["version"], row["kind"]))
        if row["description"]:
            print("    %s" % row["description"][:110])
    return EXIT_OK


# ------------------------------------------------------------------ show
def cmd_show(args):
    con = registry.connect()
    name = manifest_mod.slug(args.name)
    skill = registry.get_skill(con, name)
    if skill is None:
        if args.json:
            _emit({"error": "NOT_FOUND", "name": name}, True, None)
        else:
            print("Skill '%s' não está no registry. Corre: skilldock scan" % args.name)
        return EXIT_NOT_FOUND
    declared = skill["permissions"]
    granted = permissions.granted(con, name, skill["version"], skill["hash"])
    pending = permissions.missing(declared, granted)
    payload = {
        "name": skill["name"], "version": skill["version"], "kind": skill["kind"],
        "description": skill["description"], "hash": skill["hash"],
        "risk": skill["risk"], "permissions": declared, "granted": granted,
        "pending": [{"scope": s, "arg": a} for s, a in pending],
        "installs": skill["installs"], "issues": skill["issues"],
        "folder": skill.get("folder"),
    }
    if args.json:
        _emit(payload, True, None)
        return EXIT_OK
    print("%s  v%s  [%s]  risco=%s" % (skill["name"], skill["version"], skill["kind"], skill["risk"]))
    print("  hash:    %s" % skill["hash"][:16])
    print("  pasta:   %s" % (skill.get("folder") or "-"))
    if skill["description"]:
        print("  desc:    %s" % skill["description"][:110])
    print("  permissões pedidas: %s" % (json.dumps(declared, ensure_ascii=False) or "{}"))
    print("  permissões concedidas: %s" % (json.dumps(granted, ensure_ascii=False) or "{}"))
    if pending:
        print("  pendentes de aprovação: %s" % ", ".join("%s=%s" % (s, a) for s, a in pending))
    print("  instalações:")
    for install in skill["installs"]:
        gone = "" if os.path.exists(install["path"]) else "  (desapareceu)"
        print("    - %-16s %-11s %s%s" % (install["agent"], install["mode"], install["path"], gone))
    if skill["issues"]:
        print("  problemas:")
        _print_issues(skill["issues"], prefix="    ")
    return EXIT_OK


# ------------------------------------------------------------------ check
def cmd_check(args):
    con = registry.connect()
    result = checker.check_path(args.target, registry.available_versions(con))
    codes = {issue.get("code") for issue in result.get("issues", [])}

    if args.json:
        _emit(result, True, None)
    elif "SOURCE_MISSING" in codes:
        print("Pasta inexistente: %s" % result["target"])
    elif not result.get("name"):
        print("Não é uma skill (falta skill.json ou SKILL.md).")
    else:
        print("%s v%s [%s] - %s" % (result["name"], result["version"], result["kind"],
                                    "válido" if result["valid"] else "COM ERROS"))
        print("  risco: %s" % result["risk"])
        print("  permissões: %s" % (json.dumps(result["permissions"], ensure_ascii=False) or "{}"))
        if result["issues"]:
            print("  problemas:")
            _print_issues(result["issues"], prefix="    ")
        if result["kind"] == "document":
            print("  nota: skill documento — não há código para executar, só instruções.")
    return checker.exit_code(result)


# ------------------------------------------------------------------ perms
def cmd_perms(args):
    con = registry.connect()
    name = manifest_mod.slug(args.name)
    skill = registry.get_skill(con, name)
    if skill is None:
        print("Skill '%s' não está no registry." % args.name)
        return EXIT_NOT_FOUND

    changed = []
    try:
        if args.grant:
            declared = skill["permissions"]
            if args.grant == "all":
                scopes = declared
            else:
                scopes = {args.grant: declared.get(args.grant, [])}
                if args.grant not in declared:
                    print("A skill não pede o escopo '%s'." % args.grant)
                    return EXIT_INVALID
            for scope, values in scopes.items():
                values = args.arg or values
                granted = permissions.grant(con, name, skill["version"], skill["hash"],
                                            scope, values, actor=args.actor)
                changed.append({"scope": scope, "granted": granted})
            registry.log_event(con, "grant", json.dumps({"skill": name, "changed": changed}))
        if args.revoke:
            count = permissions.revoke(con, name, None if args.revoke == "all" else args.revoke,
                                       skill["version"], skill["hash"])
            changed.append({"revoked": count})
            registry.log_event(con, "revoke", json.dumps({"skill": name, "rows": count}))
    except ValueError as exc:
        print("Erro: %s" % exc)
        return EXIT_DENIED

    declared = skill["permissions"]
    granted = permissions.granted(con, name, skill["version"], skill["hash"])
    pending = permissions.missing(declared, granted)
    payload = {"skill": name, "version": skill["version"], "hash": skill["hash"],
               "declared": declared, "granted": granted,
               "pending": [{"scope": s, "arg": a} for s, a in pending], "changed": changed}
    if args.json:
        _emit(payload, True, None)
    else:
        print("%s v%s" % (name, skill["version"]))
        print("  pedidas:    %s" % (json.dumps(declared, ensure_ascii=False) or "{}"))
        print("  concedidas: %s" % (json.dumps(granted, ensure_ascii=False) or "{}"))
        if pending:
            print("  pendentes:  %s" % ", ".join("%s=%s" % (s, a) for s, a in pending))
        else:
            print("  nada pendente.")
        if changed:
            print("  alterações: %s" % json.dumps(changed, ensure_ascii=False))
    return EXIT_OK


# ------------------------------------------------------------------ events
def cmd_events(args):
    """Log de auditoria: tudo o que o DSC fez fica registado e é legível."""
    con = registry.connect()
    sql = "SELECT ts, kind, detail FROM events"
    params = []
    if args.kind:
        sql += " WHERE kind = ?"
        params.append(args.kind)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, args.limit))
    rows = [dict(r) for r in con.execute(sql, params)]
    if args.json:
        _emit(rows, True, None)
        return EXIT_OK
    if not rows:
        print("Sem eventos registados ainda.")
        return EXIT_OK
    for row in rows:
        print("%s  %-7s %s" % (row["ts"], row["kind"], row["detail"][:100]))
    return EXIT_OK


# ------------------------------------------------------------------ doctor
def cmd_doctor(args):
    con = registry.connect()
    sources = [dict(r) for r in con.execute("SELECT * FROM sources ORDER BY kind, agent")]
    gone = registry.missing_installs(con)
    conflict_rows = registry.conflicts(con)
    total_skills = con.execute("SELECT COUNT(*) AS c FROM skills").fetchone()["c"]
    total_installs = con.execute("SELECT COUNT(*) AS c FROM installs").fetchone()["c"]
    perms_rows = con.execute("SELECT COUNT(*) AS c FROM grants").fetchone()["c"]
    broken = []
    for row in con.execute("SELECT name, issues FROM skills"):
        try:
            issues = json.loads(row["issues"] or "[]")
        except ValueError:
            issues = []
        if manifest_mod.errors_only(issues):
            broken.append({"name": row["name"], "issues": manifest_mod.errors_only(issues)})

    payload = {
        "sources": sources, "skills": total_skills, "installs": total_installs,
        "grants": perms_rows, "missing_installs": gone,
        "conflicts": conflict_rows, "invalid_skills": broken,
    }
    if args.json:
        _emit(payload, True, None)
        return EXIT_OK
    print("Fontes:")
    for src in sources:
        flag = "OK " if src["present"] else "-- "
        print("  [%s] %-16s %-6s %s" % (flag, src["agent"], src["kind"], src["path"]))
    print("\nSkills: %d · instalações: %d · concessões: %d" % (total_skills, total_installs, perms_rows))
    print("Instalações desaparecidas: %d" % len(gone))
    for row in gone:
        print("  ! %s (%s) %s" % (row["name"], row["agent"], row["path"]))
    print("Conflitos de conteúdo: %d" % len(conflict_rows))
    for row in conflict_rows:
        print("  ! %s: %d versões distintas em disco" % (row["name"], row["versions"]))
    print("Skills com manifesto inválido: %d" % len(broken))
    for row in broken:
        print("  ! %s" % row["name"])
        _print_issues(row["issues"], prefix="      ")
    if total_skills == 0:
        print("\nRegistry vazio — corre: skilldock scan")
    return EXIT_OK


# ------------------------------------------------------------------ traduzir
def cmd_traduzir(args):
    """Traduz descrições para pt-BR com a chave do usuário (cache local por hash)."""
    con = registry.connect()
    alvos = []
    if args.todas:
        for linha in registry.list_skills(con):
            nome = linha["name"]
            if traducoes.resumo(nome, linha["hash"])[0]:
                continue                     # já tem resumo curado
            if translate.do_cache(nome, linha["hash"]):
                continue                     # já tem tradução automática
            alvos.append((nome, linha["description"], linha["hash"]))
    else:
        if not args.nome:
            print("Diga o nome da skill ou use --todas")
            return EXIT_INVALID
        skill = registry.get_skill(con, manifest_mod.slug(args.nome))
        if skill is None:
            print("Skill '%s' não está no registry." % args.nome)
            return EXIT_NOT_FOUND
        alvos.append((skill["name"], skill["description"], skill["hash"]))

    if not alvos:
        print("Nada a traduzir: todas as skills já têm resumo.")
        return EXIT_OK

    resultados = []
    for nome, descricao, hsh in alvos:
        try:
            saida = translate.traduzir(nome, descricao, hsh, gravar=args.gravar,
                                       modelo=args.modelo, base=args.base,
                                       usar_cache=not args.refazer)
        except translate.TraducaoError as exc:
            resultados.append({"name": nome, "ok": False, "code": exc.code,
                               "message": exc.message})
            if not args.json:
                print("%s: FALHOU (%s) %s" % (nome, exc.code, exc.message))
            if exc.code == "NO_KEY":
                break
            continue
        resultados.append({"name": nome, "ok": True, **saida})
        if not args.json:
            marca = "[cache]" if saida["origem"] == "cache" else "[%s]" % saida["modelo"]
            print("\n%s %s\n  %s" % (nome, marca, saida["resumo"]))
        if args.todas:
            import time as _t
            _t.sleep(0.8)                     # não martelar a API

    if args.json:
        _emit(resultados, True, None)
    if args.todas and not args.json:
        print("\n%d traduzida(s).%s" % (sum(1 for r in resultados if r.get("ok")),
                                        "" if args.gravar else
                                        "  Use --gravar para guardar no cache."))
    return EXIT_OK if all(r.get("ok") for r in resultados) else EXIT_INVALID


# ------------------------------------------------------------------ buscar/instalar
def cmd_buscar(args):
    """Procura skills no GitHub (somente leitura)."""
    try:
        achados = github_skills.procurar(args.termo, limite=args.limite)
    except github_skills.GitHubError as exc:
        if args.json:
            _emit({"erro": exc.code, "mensagem": exc.message}, True, None)
        else:
            print("%s: %s" % (exc.code, exc.message))
        return EXIT_INVALID
    if args.json:
        _emit(achados, True, None)
        return EXIT_OK
    if not achados:
        print("Nada encontrado para '%s'." % args.termo)
        return EXIT_OK
    print("Resultados para '%s':\n" % args.termo)
    for i, item in enumerate(achados, 1):
        print("%2d. %-42s ★%-6d %s" % (i, item["full_name"], item["estrelas"],
                                        item["atualizado"]))
        if item["descricao"]:
            print("    %s" % item["descricao"][:110])
    print("\nPara instalar:  skilldock instalar <dono/repo>")
    return EXIT_OK


def cmd_instalar(args):
    """Baixa um repositÃ³rio, mostra o que encontrou e (com --sim) instala a skill."""
    try:
        raiz = github_skills.baixar_repo(args.repo, args.ramo)
    except github_skills.GitHubError as exc:
        print("%s: %s" % (exc.code, exc.message))
        return EXIT_INVALID
    try:
        achadas = github_skills.encontrar_skills(raiz)
        if not achadas:
            print("Nenhuma skill (SKILL.md ou skill.json) encontrada em %s" % args.repo)
            return EXIT_NOT_FOUND
        if args.skill:
            alvo = [a for a in achadas if a["name"] == manifest_mod.slug(args.skill)]
            if not alvo:
                print("A skill '%s' não existe neste repositório. Encontrei: %s"
                      % (args.skill, ", ".join(a["name"] for a in achadas)))
                return EXIT_NOT_FOUND
        elif len(achadas) == 1:
            alvo = achadas
        else:
            print("Este repositório tem %d skills. Escolha uma com --skill:\n" % len(achadas))
            for item in achadas:
                print("  %-32s v%-8s %s" % (item["name"], item["version"], item["kind"]))
            return EXIT_INVALID
        escolhida = alvo[0]
        plano = github_skills.instalar(escolhida["pasta"], nome=escolhida["name"],
                                       dry_run=not args.sim)
    finally:
        import shutil as _sh
        _sh.rmtree(raiz, ignore_errors=True)

    if args.json:
        _emit(plano, True, None)
        return EXIT_OK
    print("skill:   %s v%s (%s)" % (plano["name"], plano["version"], plano["kind"]))
    print("destino: %s" % plano["destino"])
    if plano["existe"]:
        print("aviso:   já existe — a versão atual vai para %s" % plano["backup"])
    if not plano["done"]:
        print("\nSimulação. Nada foi escrito. Para instalar de verdade: acrescente --sim")
        return EXIT_OK
    print("\ninstalada.")
    return EXIT_OK


# ------------------------------------------------------------------ server
def cmd_server(args):
    """Servidor JSON-RPC para agentes. Só leitura: nunca instala nem executa skills."""
    if not args.stdio:
        print("Nesta versão o servidor só fala stdio. Usa: skilldock server --stdio",
              file=sys.stderr)
        return EXIT_INVALID
    return rpc.serve(db_path=args.db)


# ------------------------------------------------------------------ main
def build_parser():
    parser = argparse.ArgumentParser(prog="skilldock",
                                     description="Dynamic Skill Connector (motor de skills)")
    parser.add_argument("--version", action="version", version="skilldock 0.3.0")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add(name, func, help_text, json_flag=True):
        p = sub.add_parser(name, help=help_text)
        if json_flag:
            p.add_argument("--json", action="store_true", help="saída JSON")
        p.set_defaults(func=func)
        return p

    p = add("scan", cmd_scan, "descobrir skills e servidores MCP")
    p.add_argument("--path", action="append", help="fonte extra de skills (repetível)")

    p = add("list", cmd_list, "listar skills do registry")
    p.add_argument("--agent")
    p.add_argument("--kind")

    p = add("show", cmd_show, "detalhes de uma skill")
    p.add_argument("name")

    p = add("check", cmd_check, "validar uma pasta de skill sem instalar")
    p.add_argument("target")

    p = add("perms", cmd_perms, "ver e gerir permissões")
    p.add_argument("name")
    p.add_argument("--grant", metavar="ESCOPO", help="escopo a conceder, ou 'all'")
    p.add_argument("--arg", action="append", help="argumento do escopo (repetível)")
    p.add_argument("--revoke", metavar="ESCOPO", help="escopo a revogar, ou 'all'")
    p.add_argument("--actor", default="cli", help="quem concede (auditoria)")

    add("doctor", cmd_doctor, "estado das fontes, órfãos e conflitos")

    p = add("events", cmd_events, "log de auditoria (o que o DSC fez)")
    p.add_argument("--kind", help="filtrar por tipo: scan, grant, revoke")
    p.add_argument("--limit", type=int, default=20, help="quantos eventos mostrar")

    p = add("server", cmd_server, "servidor JSON-RPC só de leitura (padrão MCP)", json_flag=False)
    p.add_argument("--stdio", action="store_true",
                   help="falar JSON-RPC por stdin/stdout (é assim que um agente o arranca)")
    p.add_argument("--db", help="caminho alternativo da base (testes)")
    p = add("traduzir", cmd_traduzir, "traduz descrições para pt-BR (usa a sua chave)")
    p.add_argument("nome", nargs="?", help="nome da skill")
    p.add_argument("--todas", action="store_true", help="traduzir todas as que faltam")
    p.add_argument("--gravar", action="store_true", help="guardar no cache local")
    p.add_argument("--refazer", action="store_true", help="ignorar o cache e traduzir de novo")
    p.add_argument("--modelo", help="modelo (padrão: %s)" % translate.MODELO_PADRAO)
    p.add_argument("--base", help="URL base compatível com OpenAI")
    p = add("buscar", cmd_buscar, "procura skills no GitHub")
    p.add_argument("termo")
    p.add_argument("--limite", type=int, default=10)

    p = add("instalar", cmd_instalar, "baixa e instala uma skill do GitHub")
    p.add_argument("repo", help="dono/repositorio")
    p.add_argument("--skill", help="nome da skill dentro do repositório")
    p.add_argument("--ramo", default="main", help="branch (padrão: main)")
    p.add_argument("--sim", action="store_true", help="instalar de verdade (sem isto, só simula)")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
