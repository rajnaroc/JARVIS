# Prueba de memoria persistente de JARVIS (fase 3).
# 1) arranca jarvisx serve, 2) le cuenta un dato, 3) espera a que la memoria lo extraiga,
# 4) reinicia el servidor y 5) pregunta por el dato en una conversación nueva.
param([string]$Dato = "Mi color favorito es el verde esmeralda.", [string]$Pregunta = "¿Cuál es mi color favorito?")

$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
$J = 'C:\Users\Usuario\Desktop\Proyectos\JARVIS\OpenJarvis\.venv\Scripts\jarvisx.exe'
$Log = 'C:\Users\Usuario\Desktop\Proyectos\JARVIS\.uv'

function Start-Jarvis([string]$Nombre) {
    $p = Start-Process -PassThru -WindowStyle Hidden -FilePath $J -ArgumentList 'serve' `
        -RedirectStandardOutput "$Log\$Nombre.log" -RedirectStandardError "$Log\$Nombre.err"
    for ($i = 0; $i -lt 90; $i++) {
        try { Invoke-RestMethod http://127.0.0.1:8000/health -TimeoutSec 2 | Out-Null; return $p } catch { Start-Sleep 2 }
    }
    throw "jarvisx serve no arrancó ($Nombre)"
}

function Stop-Jarvis($p) {
    Get-CimInstance Win32_Process -Filter "ParentProcessId=$($p.Id)" | ForEach-Object { Stop-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }
    Stop-Process -Id $p.Id -ErrorAction SilentlyContinue
    Start-Sleep 2
}

function Send-Chat([string]$Texto) {
    $cuerpo = @{ model = 'qwen3.5:4b'; messages = @(@{ role = 'user'; content = $Texto }) } | ConvertTo-Json -Depth 5
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($cuerpo)
    $r = Invoke-RestMethod http://127.0.0.1:8000/v1/chat/completions -Method Post -ContentType 'application/json; charset=utf-8' -Body $bytes -TimeoutSec 300
    return $r.choices[0].message.content
}

$p = Start-Jarvis 'memoria-1'
"1> $(Send-Chat $Dato)"
Start-Sleep 45   # la extracción de datos va en segundo plano
Stop-Jarvis $p
"--- memoria guardada:"
$ErrorActionPreference = 'Continue'
& $J memory list | Select-Object -Last 10
$ErrorActionPreference = 'Stop'

$p = Start-Jarvis 'memoria-2'
"2> $(Send-Chat $Pregunta)"
Stop-Jarvis $p
