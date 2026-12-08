"""Testes das partes novas: tradução automática e GitHub (sem rede)."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from skilldock import github_skills, translate


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        self._home = os.environ.get("SKILLDOCK_HOME")
        os.environ["SKILLDOCK_HOME"] = self.root
        self.addCleanup(self._restaurar)

    def _restaurar(self):
        if self._home is None:
            os.environ.pop("SKILLDOCK_HOME", None)
        else:
            os.environ["SKILLDOCK_HOME"] = self._home

    def skill(self, nome, pasta, descricao="desc", corpo="# skill\n"):
        caminho = os.path.join(pasta, nome)
        os.makedirs(caminho, exist_ok=True)
        with open(os.path.join(caminho, "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nname: %s\ndescription: %s\n---\n\n%s" % (nome, descricao, corpo))
        return caminho


class TraducaoTests(Base):
    def test_cache_ida_e_volta(self):
        dados = {translate.chave_cache("x", "abcdef123"): {
            "resumo": "Faz algo.", "modelo": "m", "hash": "abcdef12", "data": "2026-01-01"}}
        translate._gravar_cache(dados)
        self.assertEqual(translate.do_cache("x", "abcdef123"), "Faz algo.")
        self.assertEqual(translate.info_cache("x", "abcdef123")["modelo"], "m")
        self.assertEqual(translate.do_cache("x", "outro"), "")

    def test_chave_usa_8_caracteres(self):
        self.assertEqual(translate.chave_cache("a", "1234567890zz"), "a@12345678")
        self.assertEqual(translate.chave_cache("a", None), "a@")

    def test_traduzir_guarda_no_cache(self):
        with mock.patch.object(translate, "chamar_llm", return_value="Resumo traduzido."):
            saida = translate.traduzir("s", "texto", "abcd1234", gravar=True)
        self.assertEqual(saida["resumo"], "Resumo traduzido.")
        self.assertTrue(saida["guardado"])
        self.assertEqual(translate.do_cache("s", "abcd1234"), "Resumo traduzido.")

    def test_segunda_chamada_usa_cache(self):
        with mock.patch.object(translate, "chamar_llm", return_value="Guardado."):
            translate.traduzir("s", "t", "abcd1234", gravar=True)
        with mock.patch.object(translate, "chamar_llm", side_effect=AssertionError("não devia chamar")):
            saida = translate.traduzir("s", "t", "abcd1234")
        self.assertEqual(saida["origem"], "cache")

    def test_sem_chave_da_erro_claro(self):
        with mock.patch.dict(os.environ, {k: "" for k in translate.CHAVES}):
            with self.assertRaises(translate.TraducaoError) as ctx:
                translate.chamar_llm("texto", "s")
        self.assertEqual(ctx.exception.code, "NO_KEY")

    def test_descricao_vazia(self):
        with self.assertRaises(translate.TraducaoError):
            translate.chamar_llm("", "s")

    def test_detecta_texto_ja_em_portugues(self):
        self.assertTrue(translate.parece_portugues(
            "Consulta, valida e traduz skills do computador para você, com o SkillDock."))
        self.assertFalse(translate.parece_portugues(
            "Use this skill when the user asks for a code review of the project."))
        self.assertFalse(translate.parece_portugues(""))


class GitHubTests(Base):
    def test_encontrar_skills_sem_duplicar(self):
        repo = os.path.join(self.root, "repo")
        self.skill("alpha", os.path.join(repo, "skills"))
        self.skill("alpha", os.path.join(repo, ".claude", "skills"))  # duplicada
        self.skill("beta", os.path.join(repo, "outra", "pasta"))
        os.makedirs(os.path.join(repo, "sem-skill"), exist_ok=True)
        achadas = github_skills.encontrar_skills(repo)
        self.assertEqual(sorted(a["name"] for a in achadas), ["alpha", "beta"])

    def test_instalar_simula_sem_escrever(self):
        skill = self.skill("gama", os.path.join(self.root, "origem"))
        destino = os.path.join(self.root, "destino")
        plano = github_skills.instalar(skill, destino, dry_run=True)
        self.assertFalse(plano["done"])
        self.assertFalse(os.path.isdir(destino))

    def test_instalar_copia_e_faz_backup(self):
        origem = self.skill("delta", os.path.join(self.root, "origem"))
        destino_base = os.path.join(self.root, "skills")
        antigo = self.skill("delta", destino_base, descricao="versao antiga")
        plano = github_skills.instalar(origem, destino_base)
        self.assertTrue(plano["done"])
        with open(os.path.join(plano["destino"], "SKILL.md"), encoding="utf-8") as fh:
            self.assertIn("desc", fh.read())
        # a versão antiga vai para backup, com o conteúdo original
        self.assertTrue(os.path.isdir(plano["backup"]))
        with open(os.path.join(plano["backup"], "SKILL.md"), encoding="utf-8") as fh:
            self.assertIn("versao antiga", fh.read())

    def test_recusa_pasta_sem_manifesto(self):
        vazia = os.path.join(self.root, "vazia")
        os.makedirs(vazia)
        with self.assertRaises(github_skills.GitHubError):
            github_skills.instalar(vazia, os.path.join(self.root, "skills"))

    def test_repo_invalido(self):
        with self.assertRaises(github_skills.GitHubError):
            github_skills.baixar_repo("sem-barra")

    def test_resumo_conteudo_conta_scripts(self):
        skill = self.skill("epsilon", os.path.join(self.root, "origem"))
        with open(os.path.join(skill, "run.py"), "w", encoding="utf-8") as fh:
            fh.write("print('x')\n")
        with open(os.path.join(skill, "logo.png"), "wb") as fh:
            fh.write(b"\x89PNG")
        resumo = github_skills.resumo_conteudo(skill)
        self.assertEqual(resumo["total"], 3)
        self.assertEqual(resumo["codigo"], 1)
        self.assertEqual(resumo["documentos"], 1)
        self.assertEqual(resumo["outros"], 1)
        self.assertGreater(resumo["tamanho"], 0)


if __name__ == "__main__":
    unittest.main()
