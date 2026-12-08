# Verificacao do Dynamic Skill Connector v0.3, do principio ao fim.
# Corre:  .\verificar.ps1
# Nao altera nada fora de ~/.skilldock/ .

$ErrorActionPreference = "Continue"
# UTF-8 SEM BOM: [Text.Encoding]::UTF8 acrescenta BOM e corrompe o primeiro pedido JSON.
$utf8SemBom = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8SemBom
$OutputEncoding = $utf8SemBom
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

function Titulo($texto) {
    Write-Host ""
    Write-Host ("=" * 68) -ForegroundColor DarkGray
    Write-Host " $texto" -ForegroundColor Cyan
    Write-Host ("=" * 68) -ForegroundColor DarkGray
}

Titulo "1. Testes automaticos (esperado: OK, 45 testes)"
python -m unittest discover -s tests 2>&1 | Select-String -Pattern "Ran |^OK|FAILED"

Titulo "2. Varrimento do computador"
python -m skilldock scan | Select-Object -First 12

Titulo "3. Estado geral (fontes, orfaos, conflitos)"
python -m skilldock doctor | Select-Object -Last 6

Titulo "4. Servidor JSON-RPC: handshake + uma consulta real"
$pedidos = @'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
'@
$respostas = $pedidos | python -m skilldock server --stdio
foreach ($linha in $respostas) {
    $obj = $linha | ConvertFrom-Json
    if ($obj.result.protocolVersion) {
        Write-Host "initialize OK -> protocolo $($obj.result.protocolVersion), servidor $($obj.result.serverInfo.name) v$($obj.result.serverInfo.version)"
    } elseif ($obj.result.tools) {
        Write-Host "tools/list OK -> $($obj.result.tools.Count) ferramentas: $(($obj.result.tools | ForEach-Object { $_.name }) -join ', ')"
    } else {
        Write-Host $linha
    }
}

Titulo "5. Validar uma skill real sem instalar"
$alvo = Join-Path $env:USERPROFILE ".claude\skills\graphify"
if (Test-Path $alvo) {
    python -m skilldock check $alvo
    Write-Host "codigo de saida: $LASTEXITCODE  (0 = valido)" -ForegroundColor DarkGray
} else {
    Write-Host "skill 'graphify' nao encontrada nesta maquina - salto este passo" -ForegroundColor Yellow
}

Titulo "6. Ligacao ao Claude Code (se instalado)"
if (Get-Command claude -ErrorAction SilentlyContinue) {
    claude mcp get skilldock 2>&1 | Select-String -Pattern "Status|Scope" | ForEach-Object { Write-Host $_.Line.Trim() }
} else {
    Write-Host "claude CLI nao encontrado - salto este passo" -ForegroundColor Yellow
}

Titulo "7. Log de auditoria"
python -m skilldock events --limit 5

Titulo "Resumo"
Write-Host "Base de dados: $env:USERPROFILE\.skilldock\state.db"
Write-Host "Para voltar ao estado zero: apagar a pasta .skilldock (nada dos agentes e tocado)."
Write-Host ""
