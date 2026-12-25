# Instala JARVIS desde cero en esta carpeta. Se puede repetir: lo que ya está hecho no se vuelve a hacer.
#
#   powershell -ExecutionPolicy Bypass -File scripts\instalar.ps1
#
# -SinModelo   no descarga el modelo (6,6 GB)
# -SinProgramar no descarga OpenCode (131 MB), que es quien escribe el código en «Programar»
# -SinAcceso   no pone el icono en el escritorio
# -SinEntorno  no cambia las variables de usuario de Ollama
#
# No instala programas: si falta alguno, dice cuál y con qué orden se instala.
param([switch]$SinModelo, [switch]$SinProgramar, [switch]$SinAcceso, [switch]$SinEntorno)
$ErrorActionPreference = 'Stop'

$raiz = Split-Path $PSScriptRoot -Parent
$nucleo = Join-Path $raiz 'OpenJarvis'
$py = Join-Path $nucleo '.venv\Scripts\python.exe'
$jarvisx = Join-Path $nucleo '.venv\Scripts\jarvisx.exe'
$COMMIT = '5d8352a'
$MODELO = 'qwen3.5:9b'
$VOZ = 'es_ES-davefx-medium'
$VOZ_SHA = 'd2c9224e122321aac3c33343957fff4d0f465226cb74c66b0f520ca3f8c0dd07'
$OPENCODE = '2.6.7'  # la misma que VERSION en jarvis_ext\src\jarvis_ext\programar\motor.py
$OPENCODE_SHA = 'f0714eb89b2dc8390b75f1a739f7ac6bd1a873b046db6673672dd9d8d939f1c2'

# Todo dentro de la carpeta de JARVIS: no toca el Python del sistema.
if (-not $env:UV_CACHE_DIR) { $env:UV_CACHE_DIR = Join-Path $raiz '.uv\cache' }
if (-not $env:UV_PYTHON_INSTALL_DIR) { $env:UV_PYTHON_INSTALL_DIR = Join-Path $raiz '.uv\python' }
$env:PYTHONIOENCODING = 'utf-8'

function Invoke-Paso([string]$nombre, [scriptblock]$orden) {
    Write-Host "== $nombre"
    $global:LASTEXITCODE = 0
    & $orden
    if ($LASTEXITCODE -ne 0) { throw "$nombre ha fallado (código $LASTEXITCODE)" }
}

# --- 1. Programas ---
$faltan = @()
foreach ($p in @(
        @('git', 'winget install Git.Git'), @('uv', 'winget install astral-sh.uv'),
        @('node', 'winget install OpenJS.NodeJS.LTS'), @('cargo', 'winget install Rustlang.Rustup'),
        @('ollama', 'winget install Ollama.Ollama'))) {
    if (-not (Get-Command $p[0] -ErrorAction SilentlyContinue)) { $faltan += "  $($p[0]):  $($p[1])" }
}
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$msvc = if (Test-Path $vswhere) {
    & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
}
if (-not $msvc) {
    $faltan += '  compilador de C++:  winget install Microsoft.VisualStudio.2022.BuildTools --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"'
}
if ($faltan) {
    Write-Host "Faltan programas. Instálalos, abre otra terminal y repite:`n$($faltan -join "`n")"
    exit 1
}

# --- 2. OpenJarvis, en el commit probado y con los parches ---
if (-not (Test-Path (Join-Path $nucleo '.git'))) {
    Invoke-Paso 'Descargar OpenJarvis' {
        git clone -q -c core.autocrlf=false https://github.com/open-jarvis/OpenJarvis $nucleo
    }
    Invoke-Paso "Fijar el commit $COMMIT" { git -C $nucleo checkout -q --detach $COMMIT }
}
$actual = git -C $nucleo rev-parse HEAD
if (-not $actual.StartsWith($COMMIT)) { throw "OpenJarvis está en $actual y los parches son para $COMMIT" }
foreach ($parche in Get-ChildItem (Join-Path $raiz 'parches\*.patch') | Sort-Object Name) {
    # Si se puede deshacer, es que ya está puesto. En cmd: PowerShell 5.1 trata la salida de error de git como un fallo.
    cmd /c "git -C `"$nucleo`" apply --reverse --check `"$($parche.FullName)`" >nul 2>&1"
    if ($LASTEXITCODE -eq 0) { Write-Host "== $($parche.Name): ya estaba"; continue }
    Invoke-Paso "Parche $($parche.Name)" { git -C $nucleo apply --whitespace=nowarn $parche.FullName }
}

# --- 3. Python ---
Push-Location $nucleo
try {
    Invoke-Paso 'Python y dependencias (la primera vez compila Rust: unos minutos)' {
        uv sync --frozen --python 3.12 --inexact --extra dev --extra server --extra speech --extra pdf --group desktop-native
    }
} finally { Pop-Location }
Invoke-Paso 'Extensiones de JARVIS' {
    uv pip install -q -p $py -e (Join-Path $raiz 'jarvis_ext') -c (Join-Path $raiz 'jarvis_ext\versiones.txt')
}
Invoke-Paso 'Rust' { & $py -c "import openjarvis_rust" }
Invoke-Paso 'Identidad y configuración' { & $jarvisx instalar }

# --- 4. Voz ---
$datos = (& $py -c "from openjarvis.core.paths import get_config_dir; print(get_config_dir())").Trim()
$voces = Join-Path $datos 'voz'
New-Item -ItemType Directory -Force $voces | Out-Null
foreach ($f in "$VOZ.onnx", "$VOZ.onnx.json") {
    $final = Join-Path $voces $f
    if (Test-Path $final) { continue }
    Invoke-Paso "Voz: $f" {
        curl.exe -fsSL -o "$final.tmp" "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium/$f"
    }
    if ($f -eq "$VOZ.onnx" -and (Get-FileHash "$final.tmp" -Algorithm SHA256).Hash -ne $VOZ_SHA) {
        Remove-Item "$final.tmp"
        throw 'La voz descargada no es la esperada (SHA-256 distinto)'
    }
    Move-Item "$final.tmp" $final
}

# --- 5. OpenCode, para «Programar» ---
$codigo = Join-Path $raiz ".uv\opencode\$OPENCODE"
if (-not $SinProgramar -and -not (Test-Path (Join-Path $codigo 'opencode.exe'))) {
    New-Item -ItemType Directory -Force $codigo | Out-Null
    $zip = Join-Path $codigo 'opencode.zip'
    Invoke-Paso "OpenCode $OPENCODE" {
        curl.exe -fsSL -o $zip "https://github.com/anomalyco/opencode/releases/download/v$OPENCODE/opencode-windows-x64.zip"
    }
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $OPENCODE_SHA) {
        Remove-Item $zip
        throw 'El OpenCode descargado no es el esperado (SHA-256 distinto)'
    }
    Expand-Archive $zip $codigo -Force
    Remove-Item $zip
}

# --- 6. Web ---
Invoke-Paso 'Web' { powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'compilar_web.ps1') }

# --- 7. Modelo ---
if (-not $SinEntorno) {
    foreach ($v in @(@('OLLAMA_FLASH_ATTENTION', '1'), @('OLLAMA_KV_CACHE_TYPE', 'q8_0'))) {
        if ([Environment]::GetEnvironmentVariable($v[0], 'User') -ne $v[1]) {
            [Environment]::SetEnvironmentVariable($v[0], $v[1], 'User')
            Write-Host "== $($v[0])=$($v[1]) (menos memoria gráfica). Cierra Ollama y ábrelo otra vez"
        }
    }
}
if (-not $SinModelo) {
    $libre = (Get-PSDrive ($HOME.Substring(0, 1))).Free / 1GB
    if ($libre -lt 15) { throw "Quedan $([math]::Round($libre)) GB libres: el modelo necesita 6,6 GB y algo de margen" }
    Invoke-Paso "Modelo $MODELO" { ollama pull $MODELO }
}

# --- 8. Comprobar ---
Push-Location (Join-Path $raiz 'jarvis_ext')
# De las que usan OpenCode, solo la que hace un encargo entero: el resto son dos minutos más
try { Invoke-Paso 'Pruebas' { & $py -m pytest -q -p no:cacheprovider --tb=short -k 'not test_programar_encargos or principio' } } finally { Pop-Location }
if (-not $SinAcceso) { Invoke-Paso 'Icono en el escritorio' { & $jarvisx app --acceso-directo } }

$rutas = & $py -c "from jarvis_ext import config; c = config.cargar(); print('\n'.join([*c.permisos.rutas_lectura, *c.permisos.rutas_escritura]))"
$malas = $rutas | Where-Object { -not (Test-Path $_) } | Sort-Object -Unique
if ($malas) {
    Write-Host "AVISO: estas carpetas de config\jarvis.toml no existen aquí. Cámbialas por las tuyas:`n  $($malas -join "`n  ")"
}
Write-Host 'JARVIS instalado. Ábrelo con el icono del escritorio o con: OpenJarvis\.venv\Scripts\jarvisx.exe app'
