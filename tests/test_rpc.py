"""Testes do servidor JSON-RPC (caminho A: só leitura)."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from skilldock import discovery, registry, rpc


class RpcTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        self.db = os.path.join(self.root, "state.db")

        fonte = os.path.join(self.root, "fonte")
        pasta = os.path.join(fonte, "demo-rpc")
        os.makedirs(pasta)
        with open(os.path.join(pasta, "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nname: demo-rpc\ndescription: skill de teste do rpc\n---\n")
        con = registry.connect(self.db)
        discovery.scan_to_db(con, [fonte], [])
        con.close()

        self.handler = rpc.Handler(self.db)
        self.addCleanup(self.handler.close)

    def call(self, method, params=None, rid=1):
        return rpc.process_request(self.handler, {"jsonrpc": "2.0", "id": rid,
                                                  "method": method, "params": params or {}})

    def result(self, method, params=None):
        response = self.call(method, params)
        self.assertIn("result", response, response)
        return response["result"]

    # ------------------------------------------------------------ handshake
    def test_initialize_responde_protocolo_e_servidor(self):
        result = self.result("initialize")
        self.assertEqual(result["protocolVersion"], rpc.PROTOCOL_VERSION)
        self.assertEqual(result["serverInfo"]["name"], "skilldock")
        self.assertIn("tools", result["capabilities"])

    def test_ping_diz_que_e_so_leitura(self):
        self.assertTrue(self.result("ping")["readOnly"])

    # ------------------------------------------------------------ ferramentas
    def test_tools_list_tem_tres_ferramentas_de_leitura(self):
        tools = self.result("tools/list")["tools"]
        nomes = {t["name"] for t in tools}
        self.assertEqual(nomes, {"skills_list", "skills_get", "skills_check"})
        for tool in tools:
            self.assertIn("inputSchema", tool)

    def test_tools_call_devolve_conteudo_mcp(self):
        result = self.result("tools/call", {"name": "skills_list", "arguments": {}})
        self.assertFalse(result["isError"])
        self.assertEqual(result["content"][0]["type"], "text")
        nomes = {item["name"] for item in json.loads(result["content"][0]["text"])}
        self.assertIn("demo-rpc", nomes)

    def test_tools_call_desconhecida_e_erro_de_parametros(self):
        response = self.call("tools/call", {"name": "apagar_tudo", "arguments": {}})
        self.assertEqual(response["error"]["code"], rpc.INVALID_PARAMS)

    # ------------------------------------------------------------ leitura
    def test_skills_list_ve_a_skill_do_registry(self):
        nomes = {item["name"] for item in self.result("skills/list")}
        self.assertIn("demo-rpc", nomes)

    def test_skills_get_mostra_permissoes_pendentes(self):
        skill = self.result("skills/get", {"name": "demo-rpc"})
        self.assertEqual(skill["kind"], "document")
        self.assertTrue(skill["version"].startswith("0.0.0+"))
        self.assertEqual(skill["pending"], [])

    def test_skills_get_inexistente_devolve_not_found(self):
        response = self.call("skills/get", {"name": "nao-existe"})
        self.assertEqual(response["error"]["code"], rpc.APP_ERROR)
        self.assertEqual(response["error"]["data"]["code"], "NOT_FOUND")

    def test_skills_get_sem_nome_e_erro_de_parametros(self):
        response = self.call("skills/get", {})
        self.assertEqual(response["error"]["code"], rpc.INVALID_PARAMS)

    def test_skills_check_valida_a_skill_de_exemplo(self):
        caminho = os.path.join(RAIZ, "examples", "demo-diagnostico")
        result = self.result("skills/check", {"path": caminho})
        self.assertTrue(result["valid"], result["issues"])
        self.assertEqual(result["name"], "demo-diagnostico")
        self.assertEqual(result["risk"], "high")

    # ------------------------------------------------------------ robustez
    def test_metodo_desconhecido(self):
        response = self.call("skills/apagar")
        self.assertEqual(response["error"]["code"], rpc.METHOD_NOT_FOUND)

    def test_params_que_nao_sao_objeto(self):
        response = rpc.process_request(self.handler, {"jsonrpc": "2.0", "id": 1,
                                                      "method": "ping", "params": [1, 2]})
        self.assertEqual(response["error"]["code"], rpc.INVALID_PARAMS)

    def test_notificacao_nao_tem_resposta(self):
        resposta = rpc.process_request(self.handler, {"jsonrpc": "2.0",
                                                      "method": "notifications/initialized"})
        self.assertIsNone(resposta)

    def test_json_invalido_nao_derruba_o_servidor(self):
        resposta = rpc.process_line(self.handler, "{ isto nao e json")
        self.assertEqual(resposta["error"]["code"], rpc.PARSE_ERROR)

    def test_tolera_bom_no_inicio_da_linha(self):
        # PowerShell e alguns editores Windows prependem BOM ao primeiro pedido.
        linha = "\ufeff" + json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"})
        resposta = rpc.process_line(self.handler, linha)
        self.assertEqual(resposta["id"], 9)
        self.assertTrue(resposta["result"]["readOnly"])

    def test_linha_vazia_nao_e_erro(self):
        self.assertIsNone(rpc.process_line(self.handler, "   \n"))

    def test_lote_de_pedidos(self):
        resposta = rpc.process_request(self.handler, [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ])
        self.assertEqual(len(resposta), 2)

    def test_serve_escreve_uma_linha_por_resposta(self):
        entrada = io.StringIO(
            '{"jsonrpc":"2.0","id":1,"method":"initialize"}\n'
            '{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            '{"jsonrpc":"2.0","id":2,"method":"skills/list"}\n'
        )
        saida = io.StringIO()
        codigo = rpc.serve(stdin=entrada, stdout=saida, handler=self.handler)
        self.assertEqual(codigo, 0)
        linhas = [linha for linha in saida.getvalue().splitlines() if linha.strip()]
        self.assertEqual(len(linhas), 2)
        for linha in linhas:
            json.loads(linha)  # todas as linhas têm de ser JSON válido


class ServidorSubprocessoTests(unittest.TestCase):
    """Prova de ponta a ponta: o processo real, arrancado como um agente o arranca."""

    def test_stdio_puro_em_processo_separado(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = dict(os.environ, SKILLDOCK_HOME=tmp.name, PYTHONIOENCODING="utf-8")
        pedidos = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "skills/list"}),
        ]) + "\n"
        processo = subprocess.run(
            [sys.executable, "-m", "skilldock", "server", "--stdio"],
            input=pedidos, capture_output=True, text=True, encoding="utf-8",
            cwd=RAIZ, env=env, timeout=90,
        )
        self.assertEqual(processo.returncode, 0, processo.stderr)
        linhas = [linha for linha in processo.stdout.splitlines() if linha.strip()]
        self.assertEqual(len(linhas), 3, processo.stdout)
        respostas = [json.loads(linha) for linha in linhas]
        self.assertEqual(respostas[0]["result"]["protocolVersion"], rpc.PROTOCOL_VERSION)
        self.assertEqual(respostas[1]["result"]["tools"][0]["name"], "skills_list")
        self.assertEqual(respostas[2]["result"], [])


if __name__ == "__main__":
    unittest.main()
