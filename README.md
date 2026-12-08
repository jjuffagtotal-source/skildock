# SkillDock

Barra vertical de skills para agentes de IA. Vê todas as skills instaladas na
máquina, **passa o mouse para saber para que serve cada uma**, e liga ou desliga
com um clique para **poupar tokens**.

![SkillDock em funcionamento](captura.png)

---

## Para que serve (a vantagem real)

Skills são úteis. Trinta skills ligadas ao mesmo tempo, não.

Cada skill instalada ocupa espaço no contexto do agente: o nome e a descrição
entram no prompt em todas as sessões, mesmo quando a skill não tem nada a ver com
a tarefa. O corpo do `SKILL.md` só é lido ao ser usada, mas o **catálogo** viaja
sempre. Com 40 skills acumuladas de tutoriais e experimentos, isso é contexto
gasto antes de escreveres a primeira palavra — e um modelo a escolher entre 40
ferramentas irrelevantes erra mais do que a escolher entre 6.

O SkillDock trata as skills como **interruptores**:

| Antes | Com SkillDock |
|---|---|
| 40 skills sempre ligadas | só as que o trabalho de hoje pede |
| contexto ocupado por ferramentas que não usas | contexto livre para o problema |
| desinstalar para limpar (e perder) | desligar e voltar a ligar em 1 segundo |
| "não sei o que é isto, deixo estar" | passar o mouse e saber |

Desligar **não apaga nada**: a pasta vai para `~/.skilldock/disabled/` com
registo em `journal.json`. Ligar devolve-a exatamente ao mesmo lugar.

## As três coisas que fazem a diferença

### 1. O mouse responde "para que serve isto?"

Metade das skills instaladas tem nomes tipo `asd-ste100`, `brain-dump` ou
`moneyprinterturbo-video`. Sem abrir ficheiro nenhum, passas o mouse e aparece:

- a função em **português** (tradução), com o original em inglês por baixo
- versão, permissões pedidas e o caminho onde está instalada
- aviso quando a skill mudou depois de ter sido traduzida (hash diferente)

### 2. Busca no GitHub que instala a skill

Campo de busca + botão **GitHub** dentro da barra. Procuras um repositório,
o SkillDock lista as skills que ele contém e instala em `~/.claude/skills` com
**um resumo antes de copiar**: quantos ficheiros, quantos KB, e um aviso em
vermelho se houver código (`.py`, `.js`, `.exe`). Se já existir skill com aquele
nome, a antiga vai para backup — nunca é sobrescrita em silêncio.

### 3. Interruptor com risco à vista

Cada linha tem um ponto colorido, tirado do manifesto da skill:

- 🟢 **verde** = risco baixo (`fs.read`, `env`, `ui`)
- 🟡 **âmbar** = risco médio (`net`)
- 🔴 **vermelho** = risco alto (`process.exec`, `fs.write`)

Um "desligar" é uma decisão informada, não um chute.

## Instalar (Windows)

Baixa o `SkillDock.exe` em [Releases](../../releases) e executa.
Não precisa de Python, não instala nada, ~13 MB. Windows 10/11, 64 bits.

> O Windows vai avisar do SmartScreen porque o binário não é assinado:
> **Mais informações** → **Executar assim mesmo**.

Dentro do zip vem um `LEIA-ME.txt` com estas orientações em texto, para quem
preferir ler offline.

## Correr a partir do código

```powershell
python barra_skills.pyw             # a interface

python -m skilldock scan            # descobre skills e MCP no PC
python -m skilldock list            # lista o registry
python -m skilldock show <nome>     # detalhes, permissões, instalações
python -m skilldock check <pasta>   # valida uma skill sem instalar
python -m skilldock doctor          # fontes, órfãos, conflitos
python -m skilldock server --stdio  # servidor JSON-RPC para agentes
```

Testes (66, sem dependências):

```powershell
python -m unittest discover -s tests
```

## Servidor MCP

`python skilldock_server.py` fala JSON-RPC 2.0, um pedido por linha, no formato
do MCP. **Só de leitura:** não instala, não ativa, não executa nada de nenhuma skill.

| Ferramenta | Para quê | Parâmetros |
|---|---|---|
| `skills_list` | que skills existem | `agent`, `kind` (opcionais) |
| `skills_get` | versão, hash, permissões, onde está instalada | `name` |
| `skills_check` | validar uma pasta | `path` |

Registar no Claude Code:

```powershell
claude mcp add skilldock -s user -- python C:/caminho/para/skilldock_server.py
```

## Permissões

Negadas por omissão. A concessão vale para o par **(versão, hash)**: se a skill
mudar, volta a pedir aprovação.

| Escopo | Risco |
|---|---|
| `fs.read`, `env`, `ui` | baixo |
| `net` | médio |
| `process.exec`, `fs.write` | alto |

`*` é sempre rejeitado.

## Onde ficam os dados

```
%USERPROFILE%\.skilldock\
  state.db            registry SQLite (skills descobertas)
  barra.json          posição da barra no ecrã
  disabled\           skills desligadas, com carimbo de data/hora
  journal.json        de onde cada uma veio, para poder voltar
  traducoes-auto.json cache de traduções
```

Apagar essa pasta volta tudo ao zero. As pastas das skills em si não são tocadas
a não ser quando **tu** desligas uma ou instalas uma do GitHub.

## Estrutura

```
barra_skills.pyw    interface (Tkinter, sem dependências)
skilldock_server.py launcher do servidor MCP
skilldock/
  paths.py          fontes por SO (sempre caminho absoluto)
  manifest.py       skill.json + frontmatter, hash, validação
  permissions.py    escopos, concessões, escalada
  deps.py           semver-lite, requisitos, checagens
  registry.py       SQLite (migra bases antigas)
  discovery.py      varrimento + parsing de MCP
  checker.py        validação de uma skill
  rpc.py            servidor JSON-RPC stdio
  toggle.py         ativar/desativar com journal reversível
  github_skills.py  procurar e instalar skills de um repo
  traducoes.py      camada de leitura pt-BR (nunca escreve nos ficheiros)
  tray.py, icon.py  ícone da bandeja
  cli.py            comandos, saída humana e --json
```

## Limites conhecidos

- Só liga/desliga skills que estejam em diretórios conhecidos (`~/.claude/skills` e equivalentes).
- Desativar uma skill não avisa uma sessão do agente já aberta: ela só deixa de
  ser vista ao reiniciar.
- Só Windows foi testado, apesar de o código prever Linux e macOS.
- O binário não é assinado.
- A tradução pt-BR é um dicionário local: skills novas aparecem em inglês até
  serem traduzidas.

## Licença

MIT.
