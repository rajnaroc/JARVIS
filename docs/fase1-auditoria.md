# JARVIS · Fase 1: auditoría de OpenJarvis y del hardware

Fecha: 12-dic-2026, 02:00. Solo lectura: no se ha instalado nada ni se ha tocado el sistema.
Repositorio auditado: `open-jarvis/OpenJarvis`, commit `5d8352a` (11-dic-2026), clonado en
`C:\Users\Usuario\Desktop\Proyectos\JARVIS\OpenJarvis` (clon superficial, `--depth 1`).

## 1. Hardware y software del PC

| Elemento | Valor | Consecuencia |
|---|---|---|
| SO | Windows 11 Pro 10.0.26300 | Soportado («Native Windows», fase 1 del RFC #298). WSL2 es la vía recomendada por ellos |
| CPU | AMD Ryzen 7 5800X, 8 núcleos / 16 hilos | Suficiente para backend, STT pequeño y embeddings |
| RAM | 15,9 GB; **0,1 GB libres** en el momento de medir | Muy justo. Ahora mismo corre la tarea nocturna de FrankyCoach |
| GPU | NVIDIA RTX 4060, **8 GB VRAM**, driver 617.42, 48 °C | CUDA disponible por driver. No hay `nvcc` (no hace falta para Ollama ni faster-whisper) |
| GPU extra | Parsec Virtual Display Adapter | Irrelevante |
| Discos | C: 438 GB libres · D: 385 GB · E: 608 GB | Sobra espacio para modelos (mejor en D: o E:) |
| Python | 3.14.4 (único instalado) | **Incompatible**: OpenJarvis exige `>=3.11,<3.14` (numpy sin ruedas cp314 en Windows). Solución: `uv` con Python 3.12 gestionado, sin tocar el 3.14 |
| uv / Ollama / Rust | No instalados | Necesarios: uv (siempre), Ollama (motor local), Rust + VS Build Tools solo para la extensión nativa `openjarvis-rust` |
| Node | 24.15 (pide >=22.22) | Vale para compilar el frontend |
| git, Docker, winget, Tailscale | Instalados | Docker sirve para el sandbox de `shell_exec`; Tailscale para el acceso remoto |

### Conflicto importante: este PC es el de producción de FrankyCoach

La tarea programada «FrankyCoach diario» estaba en estado **Running** durante la auditoría (02:00).
Usa la RTX 4060 (entreno PPO con CUDA) y 12 procesos de CPU, y deja la RAM casi a cero.
Un LLM local de 7–9 B ocupa 5–6 GB de VRAM y 1–2 GB de RAM. Ambos no caben a la vez sin degradar el entreno.
Hace falta decidir cómo convivir (ver §6).

## 2. Qué trae OpenJarvis (ya implementado)

Proyecto Apache-2.0 de Stanford (Hazy Research / Scaling Intelligence Lab), estado «Alpha», muy grande:
1451 ficheros `.py`, 678 ficheros de test, crates Rust, frontend React + Tauri, CI con job de Windows.

| Pilar / área | Módulos | Estado frente a lo pedido |
|---|---|---|
| Intelligence | `intelligence/model_catalog.py` (catálogo, ids por motor, modelos descubiertos), `learning/routing` | Hay catálogo y enrutado. Detección de hardware en `cli/doctor_cmd`, `cli/init_cmd`, `cli/host_cmd`, `core/config` |
| Engine | `engine/`: Ollama, llama.cpp, vLLM, SGLang, LM Studio, MLX, Exo, Nexa, NIM, gemma.cpp, LiteLLM, cloud (OpenAI/Anthropic/Google), `multi` | Completo. Configuración central en `~/.openjarvis/config.toml` |
| Agents | `simple`, `orchestrator`, `native_react`, `deep_research`, `research_loop`, `operative`, `monitor_operative`, `proactive_agent`, `morning_digest`, `claude_code`, `openhands`, `opencode`, `rlm`, `hybrid/`, `manager`, `executor`, `loop_guard` | Cubre conversación, investigación, programación, automatización, persistente y orquestación. Hay protección contra bucles (`loop_guard`) |
| Memory | `memory/` (extractor + servicio en segundo plano), `tools/storage/` (SQLite, BM25, FAISS, ColBERT, denso, híbrido, grafo de conocimiento, ingesta), `sessions/` | Memoria persistente y RAG documental existen. Falta comprobar la gestión/borrado desde la UI |
| Learning | `traces/` (colector, almacén SQLite, analizador), `learning/` (optimize, spec_search, training, routing), `evals/`, `bench/`, `telemetry/` | Trazas y evaluación locales. La telemetría externa (PostHog) está **desactivada por defecto** |
| Herramientas | 44 en `tools/`: `shell_exec`, `file_read/write`, `apply_patch`, `git_tool`, `code_interpreter(_docker)`, `web_search`, `http_request`, `browser` (Playwright), `pdf_tool`, `knowledge_*`, `memory_manage`, `text_to_speech`, `mcp_adapter`, `weather`… | Archivos, terminal, Git, web y PDF existen. **No hay** herramientas de sistema (CPU/RAM/GPU/procesos), ni de abrir/cerrar aplicaciones de Windows |
| Voz | `speech/`: faster-whisper, OpenAI Whisper, Deepgram (STT); Kokoro, OpenAI, ElevenLabs, Cartesia (TTS); `voice_io` (grabar hasta silencio, reproducir); `cli/_voice_chat.py` | STT y TTS reales. Kokoro tiene español (`e`). faster-whisper trae VAD (Silero) y `hotwords`. **No hay** palabra de activación ni interrupción de la respuesta hablada (barge-in) |
| Interfaz | `frontend/` (React + Vite): Chat, Dashboard, Agents, DataSources, Logs, Settings, GetStarted; `jarvis gui`; app de escritorio Tauri | Existe y está conectada al backend. Habrá que comprobar qué muestra el Dashboard (GPU/VRAM) y añadir lo que falte |
| API | `server/` (FastAPI): API compatible con OpenAI, streaming, websockets, agentes, aprobaciones, conectores, sesiones | Completa. `jarvis serve` en 127.0.0.1:8000 |
| Automatización | `scheduler/` (cron con `croniter`, almacén SQLite), `workflow/`, `operators/`, `daemon/`, `deploy/windows/jarvis-service.ps1` (tarea programada de Windows) | Existe |
| Integraciones | `mcp/` (cliente y servidor), `a2a/`, 40 conectores (Gmail, Google Calendar/Drive/Tasks, Outlook, Notion, Obsidian, Slack, GitHub, IMAP…), 30 canales (Telegram, Discord, WhatsApp, Signal…), `skills/` | Muy completo |
| Acceso remoto | `auth_middleware.py` (Bearer `OPENJARVIS_API_KEY`), `check_bind_safety` (no deja abrir a la red sin clave), `cli/tunnel_cmd.py` (solo cloudflared) | Base correcta. No hay integración específica con Tailscale (basta con escuchar en la IP de Tailscale + clave) |
| Seguridad | `security/`: auditoría, capacidades (`default_deny`), guardrails, escáner de prompt injection, taint, SSRF, limitador, sandbox de subprocesos, `file_policy`, firma, `credential_stripper`; `sandbox/` (Docker, WASM); `vault_cmd` | Mucho hecho. Ver huecos en §3 |

## 3. Limitaciones y riesgos detectados

1. **`shell_exec` sin límites.** La propia doc (`docs/user-guide/system-access.md`) lo dice: «Any command, as your user… no command allowlist, no denylist, and no sandbox unless you turn one on». `allowed_dirs` solo limita `file_read` y `file_write`; vacío = todo permitido.
2. **La API web aprueba sola las acciones sensibles.** `server/agent_manager_routes.py` (líneas 1042, 1331, 1902, 1985) crea agentes con `confirm_callback=lambda _prompt: True`. La confirmación de `requires_confirmation` solo funciona de verdad en la CLI interactiva. Existe `approval_store` + `/v1/approvals/*`, pero los agentes gestionados no lo usan en esas rutas. **Es lo primero que hay que arreglar** antes de dar herramientas peligrosas a la interfaz web.
3. **Herramientas por defecto: ninguna.** `tools.enabled` vacío = agente sin herramientas. Hay que elegirlas explícitamente.
4. **Sin palabra de activación ni barge-in** (§2, Voz).
5. **Sin herramientas de sistema/aplicaciones de Windows** (CPU, RAM, GPU, procesos, servicios, red, abrir/cerrar apps).
6. **Windows nativo es «avanzado»**: su recomendación es WSL2. Windows nativo tiene CI propio, así que es viable, pero puede haber fallos sueltos.
7. **Python 3.14** del sistema no vale (ver §1).
8. **8 GB de VRAM compartidos con FrankyCoach** (ver §1).
9. Proyecto en «Alpha» y muy activo (commits diarios): conviene fijar un commit y actualizar a propósito, no a ciegas.

## 4. Modelos realistas para este hardware (sin FrankyCoach usando la GPU)

Estimación por tamaño de cuantización Q4 (pesos + caché de contexto moderado); a confirmar con `jarvis doctor` y el catálogo una vez instalado:

| Uso | Tamaño | VRAM aprox. | Comentario |
|---|---|---|---|
| Conversación rápida, enrutado | 3–4 B | 2,5–3,5 GB | Cabe junto a Whisper en GPU |
| Principal (agentes, herramientas, español) | 7–9 B | 5–6,5 GB | El preset de OpenJarvis usa `qwen3.5:9b`; justo con Whisper `small` en GPU |
| Código | 7 B de código o el mismo principal | 5–6 GB | |
| Embeddings | modelo pequeño (≈0,3–0,6 GB) | CPU o GPU | Para la memoria documental |
| STT | faster-whisper `small` o `medium` (int8/float16) | 1–2,5 GB | `medium` mejora mucho el español |
| TTS | Kokoro 82 M | CPU vale | Voces españolas `ef_dora`, `em_alex` (a comprobar tras instalar) |

13 B o más no caben en 8 GB sin descargar capas a la CPU, y con 16 GB de RAM eso va lento. Para tareas pesadas: proveedor cloud opcional.

## 5. Plan de trabajo propuesto

Principio: **OpenJarvis queda intacto como núcleo** (clon fijado en un commit). Lo propio de JARVIS va en un paquete aparte
(`jarvis_ext/`) que se registra en los registros de OpenJarvis (`EngineRegistry`, herramientas, agentes, plantillas).
Los arreglos que haya que hacer al núcleo (p. ej. el punto 3.2) se guardan como parches numerados, igual que en FrankyCoach.

| Fase | Qué se hace | Cómo se verifica |
|---|---|---|
| 2 Instalación | uv + Python 3.12 gestionado; `uv sync --extra dev --extra server --extra speech --extra voice --extra memory-faiss --extra pdf --extra browser`; Ollama nativo con modelos en D:/E:; 1 modelo pequeño; `jarvis doctor`; tests originales (`pytest -m "not live and not cloud and not docker …"`) | Tests en verde (o lista de fallos de Windows), chat real con el modelo |
| 3 Core | Identidad JARVIS (plantilla de agente + prompt en español), `config.toml` propio, memoria persistente activada, sesiones, agente por defecto `orchestrator` | Tests de persistencia tras reiniciar |
| 4 Herramientas | Nuevas: sistema (psutil + `nvidia-ml-py`, ya son dependencias), procesos, apps de Windows (lista blanca), red. Endurecer: `allowed_dirs`, lista blanca/negra de comandos para `shell_exec`, **aprobación real vía `approval_store` en la API** | Tests de permisos: lo peligroso se queda pendiente hasta aprobar |
| 5 Interfaz | Reutilizar el frontend: tema oscuro estilo JARVIS, panel de CPU/RAM/GPU/VRAM/temperatura, cola de aprobaciones, gestión de memoria | Datos reales de los endpoints |
| 6 Voz | faster-whisper (CUDA) + Kokoro español + openWakeWord («hey jarvis» trae modelo preentrenado; «Jarvis» solo requiere entrenar uno propio) + barge-in | Prueba con micrófono real |
| 7 Automatización | Scheduler + agentes persistentes existentes, con límites de reintentos y cancelación | Tareas que sobreviven a reinicio |
| 8 Remoto | `jarvis serve` en la IP de Tailscale con `OPENJARVIS_API_KEY`; nunca en 0.0.0.0 sin clave | Acceso desde el móvil por Tailscale |
| 9–10 | Auditoría, pruebas, documentación, copias de seguridad, inicio automático | |

## 6. Decisiones tomadas (12-dic-2026)

1. **Convivencia con FrankyCoach: pausa nocturna.** Mientras corre la tarea «FrankyCoach diario», JARVIS descarga
   el modelo local y no usa la GPU (queda en espera). Se implementa en la fase 3/7 comprobando el estado de esa tarea.
   Tampoco se lanzan instalaciones pesadas, tests largos ni descargas de modelos mientras el entreno esté en marcha.
2. **Instalación: Windows nativo** con uv y Python 3.12 gestionado (el Python 3.14 del sistema no se toca) y Ollama nativo.
3. **Modelos: ruta por defecto de Ollama en C:\\** (438 GB libres).
4. **Cloud: solo local por ahora.** El motor cloud de OpenJarvis queda disponible para activarlo más adelante con la clave en variable de entorno.
5. Ubicación del proyecto: `C:\Users\Usuario\Desktop\Proyectos\JARVIS` (clon de OpenJarvis + `jarvis_ext` + docs).
