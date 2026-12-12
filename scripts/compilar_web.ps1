# Compila la web de JARVIS y la deja donde la sirve `jarvisx serve`. Tarda unos 20 s.
# Antes hay que tener OpenJarvis clonado y los parches de `parches\` aplicados (docs\fase5-interfaz.md).
# npm: la web pide >= 11.19 y < 13. Se usa una copia propia en .uv\npm, sin tocar la del sistema.
$ErrorActionPreference = 'Stop'
$raiz = Split-Path $PSScriptRoot -Parent
$web = Join-Path $raiz 'OpenJarvis\frontend'
$npm = Join-Path $raiz '.uv\npm\node_modules\npm\bin\npm-cli.js'

function Invoke-Paso([string]$nombre, [scriptblock]$orden) {
    Write-Host "== $nombre"
    & $orden
    if ($LASTEXITCODE -ne 0) { throw "$nombre ha fallado (código $LASTEXITCODE)" }
}

if (-not (Test-Path (Join-Path $web 'src\lib\jarvis.ts'))) {
    throw 'Falta aplicar parches\0002-web-jarvis.patch en OpenJarvis'
}
if (-not (Test-Path $npm)) {
    Invoke-Paso 'npm propio' { npm install --prefix (Join-Path $raiz '.uv\npm') npm@11.21.3 --no-audit --no-fund }
}
Push-Location $web
try {
    if (-not (Test-Path 'node_modules')) { Invoke-Paso 'Dependencias' { node $npm ci } }
    Invoke-Paso 'Compilar' { node $npm run build }
    # La compilación reescribe este fichero, que está en el git de OpenJarvis
    git checkout -q tsconfig.tsbuildinfo
} finally { Pop-Location }
Write-Host 'Hecho. Recarga la página (Ctrl+F5).'
