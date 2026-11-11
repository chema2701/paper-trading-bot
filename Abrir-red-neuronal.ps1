param(
    [string]$Captura = (Join-Path $PSScriptRoot '..\captura-20261109'),
    [switch]$SinDatos,
    [ValidateRange(1024,65535)][int]$Puerto = 8791,
    [string]$Origen = '',
    [string]$Autenticacion = 'C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\config\dashboard-auth.local.json'
)
$ErrorActionPreference = 'Stop'
$ResearchPython = 'C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe'
if ($Puerto -eq 8787) { throw '8787 queda reservado a la instancia de evaluacion. Usa un puerto independiente.' }
if (-not (Test-Path -LiteralPath $ResearchPython -PathType Leaf)) { throw 'No se encontro el Python de investigacion existente.' }
if (-not (Test-Path -LiteralPath $Autenticacion -PathType Leaf)) { throw 'Indica el archivo de autenticacion existente con -Autenticacion. No se crea ni copia.' }
$ConsultaArgs = @('-B', '-m', 'neural_view', 'serve', '--auth-file', $Autenticacion, '--port', "$Puerto")
if ($SinDatos) { $ConsultaArgs += '--empty' }
else { $ConsultaArgs += @('--capture', $Captura) }
if ($Origen) { $ConsultaArgs += @('--origin', $Origen) }
Push-Location -LiteralPath $PSScriptRoot
try { & $ResearchPython @ConsultaArgs }
finally { Pop-Location }
