"""Lançador do servidor do SkillDock para agentes (Claude Code, etc.).

Existe porque `python -m skilldock` depende do diretório de trabalho, e um agente
arranca o servidor a partir do projeto dele. Aqui o caminho do pacote é fixo.

Uso (o agente é que o arranca):
    python "C:\\...\\v0.3\\skilldock_server.py"
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from skilldock import rpc  # noqa: E402  (depois do ajuste de sys.path)

if __name__ == "__main__":
    sys.exit(rpc.serve())
