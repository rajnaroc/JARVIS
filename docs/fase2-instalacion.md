# JARVIS · Fase 2: instalación y funcionamiento

Fecha: 12-dic-2026, 02:10–02:40. Windows nativo, sin WSL2.
FrankyCoach se paró para hacerlo (`datos-motor/PARAR.txt`, parada limpia tras la iteración 26 a las 02:08).

## 1. Qué hay instalado y dónde

| Pieza | Versión | Ubicación |
|---|---|---|
| OpenJarvis | commit `5d8352a` (versión interna `0.0.1.dev1+unknown.g5d8352a34`) | `JARVIS\OpenJarvis` |
| Python del proyecto | 3.12.16 (gestionado por uv; el 3.14 del sistema no se toca) | `JARVIS\.uv\python` |
| Entorno virtual | extras `dev server speech pdf` + grupo `desktop-native` | `JARVIS\OpenJarvis\.venv` |
| Extensión Rust `openjarvis_rust` | compilada en local (`RUST_AVAILABLE = True`) | dentro del `.venv` |
| Caché de uv | | `JARVIS\.uv\cache` |
| uv | 0.13.14 | winget |
| Rust | rustc 1.100.1 | `%USERPROFILE%\.cargo` |
| MSVC | Visual Studio Build Tools 2026 (ya estaba) | |
| Ollama | 0.40.21 (SHA256 del instalador comprobado contra winget: `613c3d71…5cd2`) | `%LOCALAPPDATA%\Programs\Ollama` |
| Modelo | `qwen3.5:4b` (3,7 GB en VRAM, 100 % GPU, contexto 16384) | ruta por defecto de Ollama en C: |
| Configuración | | `C:\Users\Usuario\.openjarvis\config.toml` (copia maestra en `JARVIS\config\config.toml`) |

La extensión Rust **no es opcional**: sin ella fallan `loop_guard`, `file_policy`, las herramientas de archivos,
`git_tool`, `http_request` y la memoria SQLite/BM25 (`get_rust_module()` lanza `ImportError`).

### Notas de instalación

- Esta app de Claude ve `%APPDATA%` y `%LOCALAPPDATA%` como copia privada. Por eso Ollama y uv se instalaron desde la
  terminal normal, y Python y la caché de uv se dejaron en `JARVIS\.uv` (fuera de AppData).
- winget descargaba Ollama a ~0,1 MB/s; curl a ~2,5 MB/s. Se bajó con curl y se comprobó el SHA256 del manifiesto de winget.
- `Start-Process -Wait` sobre el instalador de Ollama no vuelve nunca (espera a la app que lanza). No hace falta `-Wait`.

## 2. Configuración (fase 2)

- Motor `ollama`, modelo `qwen3.5:4b`, agente `simple` **sin herramientas** (ver §4).
- Servidor solo en `127.0.0.1:8000`, `security.profile = "personal"` (límite de peticiones, sin atajos locales).
- Analítica externa (PostHog) apagada y decisión registrada. Trazas y telemetría locales activas (SQLite en `~/.openjarvis`).
- Voz preparada: faster-whisper `small`, español, CUDA; TTS Kokoro con voz `ef_dora` (Kokoro aún no instalado: fase 6).

## 3. Pruebas

| Prueba | Resultado |
|---|---|
| `jarvis doctor` | **10 OK, 0 fallos**, 17 avisos (motores no instalados, extras opcionales). Ollama alcanzable, modelo por defecto encontrado, faster-whisper listo, Rust listo |
| `jarvis ask` en español | Respuesta correcta en español. 106,9 s la primera vez (carga del modelo), **9,4 s en caliente** |
| `jarvis serve` | `/health` → `{"status":"ok"}`; `/v1/models` devuelve `qwen3.5:4b` (y además la lista pública de modelos NIM de NVIDIA, que necesitarían clave: no se usan) |
| Tests originales (`pytest -n 6`, sin `live cloud docker nvidia amd apple macos15 live_channel slow hub live_external modal`) | **9939 pasan, 82 fallan, 184 omitidos** en 122 s |

### Los 82 fallos: todos de portabilidad a Windows

| Grupo | Fallos | Causa |
|---|---|---|
| `tests/cli/test_daemon_identity.py` | 32 | Identidad del proceso del daemon (`start_ticks`) pensada para Linux/macOS |
| `security/subprocess_sandbox.py` | 7 | **Usa `os.setsid` y `os.killpg`, que no existen en Windows** |
| `tests/tools/test_shell_exec.py` | 7 | Los tests llaman a `python`/`python3` y en este PC responde el alias de la Microsoft Store («no se encontró Python») |
| `connectors/apple_calendar.py` | 7 | `strftime` con formato no válido en Windows (conector de Apple: no aplica) |
| `tests/security/test_file_permissions.py`, `test_credentials.py` | 6 | Permisos POSIX (`0o600`): Windows no los aplica con `chmod` |
| `tests/deployment/*`, `deploy/test_render_blueprint.py`, `install/test_version_history.py` | 14 | Scripts bash, notarización de Apple, empaquetado de escritorio |
| Resto (`model_convert`, `scan`, `template_loader_security`, `channel_contract`, `memory/test_ingest`, `bench/test_throughput`) | 9 | Rutas de Windows, enlaces simbólicos sin privilegio (WinError 1314), codificación cp1252 |

**Importa para JARVIS:** `subprocess_sandbox` (aislamiento de comandos) no funciona en Windows y los permisos de
ficheros de credenciales no se aplican. Se tendrá en cuenta en la fase 4 (herramientas) y la fase 9 (seguridad).

## 4. Pendiente que pasa a la fase 3 y 4

1. Pausa nocturna: descargar el modelo de Ollama y no usar la GPU mientras corre «FrankyCoach diario».
2. Identidad JARVIS (prompt y plantilla en español), memoria persistente, sesiones, agente `orchestrator`.
3. Antes de activar herramientas: confirmación real en la API (hoy `confirm_callback=lambda _prompt: True` en
   `server/agent_manager_routes.py`), `allowed_dirs`, lista de comandos para `shell_exec`, y alternativa a
   `subprocess_sandbox` en Windows.
4. Modelo principal: valorar `qwen3.5:9b` frente a `4b` (la tabla de OpenJarvis elige `2b` para 8 GB).

## 5. Cómo usarlo

```powershell
cd C:\Users\Usuario\Desktop\Proyectos\JARVIS\OpenJarvis
.\.venv\Scripts\jarvis.exe ask "hola"
.\.venv\Scripts\jarvis.exe chat
.\.venv\Scripts\jarvis.exe serve
.\.venv\Scripts\jarvis.exe doctor
```

Tests (los mismos de esta fase):

```powershell
cd C:\Users\Usuario\Desktop\Proyectos\JARVIS\OpenJarvis
.\.venv\Scripts\python.exe -m pytest tests -q -n 6 -m "not live and not cloud and not docker and not nvidia and not amd and not apple and not macos15 and not live_channel and not slow and not hub and not live_external and not modal"
```
