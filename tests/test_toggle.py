"""Testes do ligar/desligar (quarentena reversível)."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from skilldock import paths, toggle


class ToggleTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

        self.skills = os.path.join(self.root, "skills")
        os.makedirs(self.skills)
        self.skill_path = os.path.join(self.skills, "graphify")
        os.makedirs(self.skill_path)
        with open(os.path.join(self.skill_path, "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nname: graphify\ndescription: d\n---\n")

        # Estado isolado: nada toca no ~/.skilldock real do utilizador.
        self._home_antigo = os.environ.get("SKILLDOCK_HOME")
        os.environ["SKILLDOCK_HOME"] = os.path.join(self.root, "estado")
        self.addCleanup(self._restaurar_env)

        # A raiz permitida é a pasta temporária, não a do utilizador.
        patcher = mock.patch.object(paths, "skill_sources",
                                   return_value=[{"agent": "claude-code", "kind": "skills",
                                                  "path": self.skills}])
        patcher.start()
        self.addCleanup(patcher.stop)

    def _restaurar_env(self):
        if self._home_antigo is None:
            os.environ.pop("SKILLDOCK_HOME", None)
        else:
            os.environ["SKILLDOCK_HOME"] = self._home_antigo

    # ------------------------------------------------------------------
    def test_desligar_move_para_quarentena_e_regista(self):
        resultado = toggle.disable("graphify", self.skill_path)
        self.assertTrue(resultado["done"])
        self.assertFalse(os.path.exists(self.skill_path))
        self.assertTrue(os.path.isdir(resultado["to"]))
        self.assertTrue(toggle.is_disabled("graphify"))
        with open(toggle.journal_path(), encoding="utf-8") as fh:
            diario = json.load(fh)
        self.assertEqual(diario[0]["original"], os.path.abspath(self.skill_path))

    def test_ligar_devolve_a_pasta_ao_lugar(self):
        toggle.disable("graphify", self.skill_path)
        resultado = toggle.enable("graphify")
        self.assertTrue(resultado["done"])
        self.assertTrue(os.path.isfile(os.path.join(self.skill_path, "SKILL.md")))
        self.assertFalse(toggle.is_disabled("graphify"))
        self.assertEqual(toggle.read_journal(), [])

    def test_dry_run_nao_mexe_em_nada(self):
        plano = toggle.disable("graphify", self.skill_path, dry_run=True)
        self.assertFalse(plano["done"])
        self.assertTrue(os.path.isdir(self.skill_path))
        self.assertFalse(toggle.is_disabled("graphify"))
        self.assertEqual(toggle.read_journal(), [])

    def test_recusa_caminho_fora_das_raizes_conhecidas(self):
        fora = os.path.join(self.root, "outra-pasta")
        os.makedirs(fora)
        with self.assertRaises(toggle.ToggleError) as ctx:
            toggle.disable("intrusa", fora)
        self.assertEqual(ctx.exception.code, "PATH_NOT_ALLOWED")
        self.assertTrue(os.path.isdir(fora))  # nada foi movido

    def test_caminho_inexistente(self):
        with self.assertRaises(toggle.ToggleError) as ctx:
            toggle.disable("fantasma", os.path.join(self.skills, "fantasma"))
        self.assertEqual(ctx.exception.code, "NOT_FOUND")

    def test_ligar_o_que_nao_esta_desligado(self):
        with self.assertRaises(toggle.ToggleError) as ctx:
            toggle.enable("graphify")
        self.assertEqual(ctx.exception.code, "NOT_DISABLED")

    def test_toggle_ida_e_volta(self):
        self.assertTrue(toggle.toggle("graphify", self.skill_path)["done"])
        self.assertTrue(toggle.is_disabled("graphify"))
        self.assertTrue(toggle.toggle("graphify")["done"])
        self.assertFalse(toggle.is_disabled("graphify"))
        self.assertTrue(os.path.isdir(self.skill_path))

    def test_historico(self):
        toggle.disable("graphify", self.skill_path)
        historico = toggle.history("graphify")
        self.assertEqual(len(historico), 1)
        self.assertEqual(historico[0]["state"], "disabled")


if __name__ == "__main__":
    unittest.main()
