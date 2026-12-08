"""Testes do núcleo (sem dependências externas): python -m unittest discover -s tests"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from skilldock import deps, discovery, manifest, permissions, registry


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def make(self, name, files):
        folder = os.path.join(self.root, name)
        os.makedirs(folder, exist_ok=True)
        for fname, content in files.items():
            path = os.path.join(folder, fname)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(content)
        return folder

    def errors(self, issues):
        return manifest.errors_only(issues)


class ManifestTests(Base):
    def test_code_skill_ok(self):
        folder = self.make("s1", {
            "skill.json": json.dumps({
                "name": "PC Diagnostic",
                "version": "1.2.0",
                "kind": "code",
                "description": "diagnóstico",
                "entrypoint": {"command": "python", "args": ["main.py"]},
                "tools": [{"name": "check"}],
                "permissions": {"fs.read": ["C:/x", "C:/a"]},
            }),
            "main.py": "print('x')\n",
        })
        man, issues = manifest.load(folder)
        self.assertIsNotNone(man)
        self.assertEqual(man["name"], "pc-diagnostic")
        self.assertEqual(man["version"], "1.2.0")
        self.assertEqual(man["kind"], "code")
        self.assertEqual(man["tools_count"], 1)
        self.assertEqual(man["permissions"]["fs.read"], ["C:/a", "C:/x"])
        self.assertEqual(self.errors(issues), [])

    def test_document_skill_derives_version_from_hash(self):
        folder = self.make("s2", {
            "SKILL.md": "---\nname: graphify\ndescription: grafos de código\n---\n\nCorpo.\n",
        })
        man, issues = manifest.load(folder)
        self.assertEqual(man["kind"], "document")
        self.assertTrue(man["version"].startswith("0.0.0+"))
        self.assertEqual(man["version"].replace("0.0.0+", ""), man["hash"][:8])
        self.assertEqual(self.errors(issues), [])

    def test_not_a_skill(self):
        folder = self.make("s3", {"leiame.txt": "nada"})
        man, issues = manifest.load(folder)
        self.assertIsNone(man)
        self.assertEqual(issues, [])

    def test_invalid_json_reports_manifest_invalid(self):
        folder = self.make("s4", {"skill.json": "{ isto não é json"})
        man, issues = manifest.load(folder)
        self.assertIsNone(man)
        self.assertEqual(issues[0]["code"], "MANIFEST_INVALID")

    def test_code_kind_without_entrypoint_is_error(self):
        folder = self.make("s5", {"skill.json": json.dumps({"name": "x", "kind": "code"})})
        man, issues = manifest.load(folder)
        codes = [i["field"] for i in self.errors(issues)]
        self.assertIn("entrypoint", codes)

    def test_wildcard_permission_rejected(self):
        folder = self.make("s6", {
            "skill.json": json.dumps({"name": "x", "permissions": {"fs.write": ["*"]}})})
        man, issues = manifest.load(folder)
        self.assertNotIn("fs.write", man["permissions"])
        self.assertTrue(any(i["severity"] == "error" and "curinga" in i["message"]
                            for i in issues))

    def test_hash_is_content_stable(self):
        a = self.make("a", {"SKILL.md": "---\nname: a\n---\n", "dados/x.txt": "1"})
        b = self.make("b", {"dados/x.txt": "1", "SKILL.md": "---\nname: a\n---\n"})
        self.assertEqual(manifest.tree_hash(a), manifest.tree_hash(b))
        c = self.make("c", {"SKILL.md": "---\nname: a\n---\n", "dados/x.txt": "2"})
        self.assertNotEqual(manifest.tree_hash(a), manifest.tree_hash(c))

    def test_frontmatter_parser(self):
        meta, body = manifest.read_frontmatter("---\nname: 'x'\ndescription: y z\n---\nresto")
        self.assertEqual(meta["name"], "x")
        self.assertEqual(meta["description"], "y z")
        self.assertIn("resto", body)


class DepsTests(unittest.TestCase):
    def test_compare(self):
        self.assertEqual(deps.compare("1.2.3", "1.2.10"), -1)
        self.assertEqual(deps.compare("2.0.0", "2.0.0"), 0)
        self.assertEqual(deps.compare("0.0.0+abc", "0.0.0"), -1)

    def test_requirement_parse(self):
        self.assertEqual(deps.parse_requirement("nome>=1.0,<2"),
                         ("nome", [(">=", "1.0"), ("<", "2")]))
        self.assertEqual(deps.parse_requirement("simples"), ("simples", []))
        self.assertIsNone(deps.parse_requirement("nome ~ 1.0"))

    def test_compatible_release(self):
        self.assertTrue(deps.satisfies("1.4.9", [("~=", "1.4.2")]))
        self.assertFalse(deps.satisfies("1.5.0", [("~=", "1.4.2")]))
        self.assertFalse(deps.satisfies("1.4.1", [("~=", "1.4.2")]))

    def test_python_check(self):
        self.assertEqual(deps.check_python(">=3.6"), [])
        self.assertTrue(deps.check_python(">=99.0"))

    def test_skill_dependency_missing_and_conflict(self):
        issues = deps.check_skills(["ausente>=1.0"], {})
        self.assertEqual(issues[0]["code"], "DEPENDENCY_MISSING")
        issues = deps.check_skills(["a>=2.0"], {"a": "1.0"})
        self.assertEqual(issues[0]["code"], "VERSION_CONFLICT")
        self.assertEqual(deps.check_skills(["a>=1.0"], {"a": "1.0"}), [])


class PermissionsTests(Base):
    def setUp(self):
        super().setUp()
        self.con = registry.connect(os.path.join(self.root, "state.db"))
        self.addCleanup(self.con.close)

    def test_normalize(self):
        perms, issues = permissions.normalize({"fs.read": ["b", "a", "a"], "ui": True})
        self.assertEqual(perms["fs.read"], ["a", "b"])
        self.assertEqual(perms["ui"], [])
        self.assertEqual(issues, [])
        _, issues = permissions.normalize({"root": ["/"]})
        self.assertEqual(issues[0]["code"], "MANIFEST_INVALID")

    def test_denied_by_default_then_grant(self):
        declared = {"fs.read": ["C:/x"]}
        self.assertEqual(permissions.granted(self.con, "s", "1.0", "h"), {})
        self.assertEqual(permissions.missing(declared, {}), [("fs.read", "C:/x")])
        permissions.grant(self.con, "s", "1.0", "h", "fs.read", ["C:/x"])
        granted = permissions.granted(self.con, "s", "1.0", "h")
        self.assertEqual(permissions.missing(declared, granted), [])

    def test_new_version_does_not_inherit_grants(self):
        permissions.grant(self.con, "s", "1.0", "hash1", "fs.read", ["C:/x"])
        self.assertEqual(permissions.granted(self.con, "s", "2.0", "hash2"), {})
        pending = permissions.needs_approval({"fs.read": ["C:/x"]},
                                             permissions.granted(self.con, "s", "2.0", "hash2"))
        self.assertEqual(pending, [("fs.read", "C:/x")])

    def test_grant_requires_argument_for_arg_scopes(self):
        with self.assertRaises(ValueError):
            permissions.grant(self.con, "s", "1.0", "h", "fs.read", [])

    def test_unknown_scope_and_wildcard_rejected(self):
        with self.assertRaises(ValueError):
            permissions.grant(self.con, "s", "1.0", "h", "root", ["/"])
        with self.assertRaises(ValueError):
            permissions.grant(self.con, "s", "1.0", "h", "net", ["*"])

    def test_revoke(self):
        permissions.grant(self.con, "s", "1.0", "h", "ui")
        self.assertEqual(permissions.revoke(self.con, "s", "ui", "1.0", "h"), 1)
        self.assertEqual(permissions.granted(self.con, "s", "1.0", "h"), {})

    def test_risk_of(self):
        self.assertEqual(permissions.risk_of({}), "low")
        self.assertEqual(permissions.risk_of({"net": ["a.com"]}), "medium")
        self.assertEqual(permissions.risk_of({"net": ["a.com"], "fs.write": ["C:/x"]}), "high")


class DiscoveryTests(Base):
    def test_scan_finds_skill_in_extra_path(self):
        source = os.path.join(self.root, "fonte")
        os.makedirs(source, exist_ok=True)
        self.make(os.path.join("fonte", "manual"), {
            "SKILL.md": "---\nname: skill-de-teste\ndescription: d\n---\n"})
        con = registry.connect(os.path.join(self.root, "state.db"))
        self.addCleanup(con.close)
        result = discovery.scan_to_db(con, [source], [])
        names = [s["name"] for s in result["skills"]]
        self.assertIn("skill-de-teste", names)
        self.assertTrue(any(i["agent"] == "custom" and i["name"] == "skill-de-teste"
                            for i in result["installs"]))
        stored = registry.get_skill(con, "skill-de-teste")
        self.assertIsNotNone(stored)
        self.assertEqual(stored["kind"], "document")

    def test_mcp_json_and_toml_parsing(self):
        json_path = os.path.join(self.root, "cfg.json")
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump({"mcpServers": {"alpha": {"command": "npx", "args": ["-y", "x"]},
                                      "beta": {"url": "http://localhost:1"}}}, fh)
        found = {item["name"]: item["command"] for item in discovery.parse_mcp_file(json_path)}
        self.assertEqual(found["alpha"], "npx -y x")
        self.assertEqual(found["beta"], "http://localhost:1")

        toml_path = os.path.join(self.root, "cfg.toml")
        with open(toml_path, "w", encoding="utf-8") as fh:
            fh.write("[mcp_servers.gamma]\ncommand = 'x'\n")
        self.assertEqual(discovery.parse_mcp_file(toml_path)[0]["name"], "gamma")

    def test_broken_config_does_not_raise(self):
        path = os.path.join(self.root, "mau.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("{ quebrado")
        self.assertEqual(discovery.parse_mcp_file(path), [])

    def test_sources_are_always_absolute(self):
        from skilldock import paths
        for item in paths.skill_sources(["relativo"]) + paths.mcp_sources(["relativo"]):
            self.assertTrue(os.path.isabs(item["path"]), item["path"])

    def test_scan_prunes_skills_that_disappeared(self):
        source = os.path.join(self.root, "efemera")
        self.make(os.path.join("efemera", "tmp"), {"SKILL.md": "---\nname: efemera\n---\n"})
        con = registry.connect(os.path.join(self.root, "state.db"))
        self.addCleanup(con.close)
        discovery.scan_to_db(con, [source], [])
        self.assertIsNotNone(registry.get_skill(con, "efemera"))
        discovery.scan_to_db(con, [], [])
        self.assertIsNone(registry.get_skill(con, "efemera"))

    def test_scan_reports_conflict_when_same_name_different_content(self):
        source = os.path.join(self.root, "duas")
        self.make(os.path.join("duas", "um"), {"SKILL.md": "---\nname: gemea\n---\nA"})
        self.make(os.path.join("duas", "dois"), {"SKILL.md": "---\nname: gemea\n---\nB"})
        con = registry.connect(os.path.join(self.root, "state.db"))
        self.addCleanup(con.close)
        result = discovery.scan_to_db(con, [source], [])
        self.assertTrue(any(i["code"] == "VERSION_CONFLICT" for i in result["issues"]))
        installs = [i for i in result["installs"] if i["name"] == "gemea"]
        self.assertEqual(len(installs), 2)


if __name__ == "__main__":
    unittest.main()
