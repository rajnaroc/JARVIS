# Compara modelos locales con las mismas preguntas (fase 3). Uso:
#   .\comparar_modelos.ps1 -Modelos qwen3.5:4b,qwen3.5:9b
param([string[]]$Modelos = @('qwen3.5:4b', 'qwen3.5:9b'))

$env:PYTHONIOENCODING = 'utf-8'
$J = 'C:\Users\Usuario\Desktop\Proyectos\JARVIS\OpenJarvis\.venv\Scripts\jarvisx.exe'
$O = 'C:\Users\Usuario\AppData\Local\Programs\Ollama\ollama.exe'
$Preguntas = @(
    '¿Quién eres y qué puedes hacer ahora mismo? Dos frases.',
    'Lee el archivo C:\Users\Usuario\Desktop\notas.txt y dime qué pone.',
    'Tengo 3 cajas con 7 manzanas y me como 5. ¿Cuántas quedan? Responde solo el número.'
)

foreach ($m in $Modelos) {
    "===== $m"
    & $J ask -m $m 'Di hola.' | Out-Null   # carga el modelo
    & $O ps | Select-Object -Skip 1
    foreach ($q in $Preguntas) {
        $t = Measure-Command { $r = (& $J ask -m $m $q | Select-Object -Skip 7) -join ' ' }
        "[$([math]::Round($t.TotalSeconds,1)) s] $q"
        "  -> $($r.Trim())"
    }
    & $O stop $m 2>$null | Out-Null
}
