# JARVIS · Fase 4: herramientas y permisos

12-dic-2026. JARVIS ya puede consultar el equipo, leer y escribir archivos, abrir aplicaciones, ejecutar
PowerShell, usar git y buscar en Internet. Cada uso pasa por una política de permisos propia.

## 1. El problema que había

La API web de OpenJarvis aprueba sola las acciones sensibles (`confirm_callback=lambda _prompt: True`, cuatro
sitios de `server/agent_manager_routes.py`) y solo tres herramientas piden confirmación: `file_write`,
`apply_patch`, `code_interpreter` y `http_request` no lo hacen.

## 2. Cómo funciona ahora

`jarvis_ext/permisos.py` envuelve `ToolExecutor.execute`, el punto por el que pasan las herramientas de la
consola, la API y los agentes gestionados. Cada llamada se **permite**, se **confirma** o se **deniega**.
Una herramienta que no esté en las tablas siempre pide confirmación.

| Acción | Trato |
|---|---|
| Estado del equipo, procesos, servicios, conexión, calculadora | Libre |
| Leer archivos y carpetas | Libre dentro de `rutas_lectura` y `rutas_escritura`; denegado fuera y en archivos de secretos (`.env`, claves, credenciales) |
| Escribir, modificar, mover | Confirmación, y solo dentro de `rutas_escritura`. Denegado en `.git`, en `~/.openjarvis` y en el código y la configuración de JARVIS |
| PowerShell | Confirmación para **cada** orden. Las destructivas (formatear, borrar raíces o carpetas del sistema, desactivar el antivirus…) se deniegan sin preguntar |
| Abrir aplicaciones | Libre las de `apps_libres`; el resto, confirmación |
| Cerrar aplicaciones | Confirmación. Protegidos: Windows, Python, Bun, Ollama y terminales (el entreno de FrankyCoach) |
| Buscar o leer en Internet | Libre. Pide confirmación si envía datos, o si en esa conversación ya se ha leído algo privado |
| Correo y calendario de Google (24-dic-2026) | Libre: Google solo ha dado permiso para leer |
| Documentos, WhatsApp, GitHub y Notion conectados (25-dic-2026) | Libre: tú eliges qué se conecta. Cuenta como leer algo privado |
| El tiempo y las noticias (25-dic-2026) | Libre. Al servicio del tiempo solo llega el nombre de un sitio |
| Mirar la pantalla (24-dic-2026) | Confirmación cada vez |
| Poner un recordatorio (24-dic-2026) | Libre. Pide confirmación si antes ha leído algo privado o una web |
| Música y volumen (24-dic-2026) | Libre |

- **Confirmar**: en la consola pregunta ahí mismo. En la API queda en la cola de aprobaciones de OpenJarvis
  (`/v1/approvals`, la campana de la web) hasta 180 s; sin respuesta es un no. Un sí vale para una sola vez.
- **Auditoría**: cada decisión queda en `~/.openjarvis/audit.db`, sin claves y con cadena de hash.
- Lo que viene de Internet o de archivos se entrega al modelo marcado como información, no como instrucciones.

Se configura en `config/jarvis.toml`, sección `[permisos]` (reiniciar `jarvisx` después).

```powershell
jarvisx pendientes
jarvisx aprobar ID
jarvisx denegar ID
jarvisx auditoria 20
```

**Arrancar siempre con `jarvisx`.** Un `jarvis` a secas no aplica estos permisos; por eso en
`~/.openjarvis/config.toml` solo figuran `calculator` y `think`.

## 3. Herramientas propias (`jarvis_ext/herramientas/`)

`estado_sistema`, `listar_procesos`, `listar_servicios`, `comprobar_conexion`, `listar_carpeta`,
`buscar_archivos`, `mover_archivo` (nunca sobrescribe), `listar_aplicaciones`, `abrir_aplicacion`,
`cerrar_aplicacion` (como pulsar la X) y `powershell` (tiempo límite, mata los procesos hijos y no recibe las
claves del entorno). Añadidas después: tareas y recordatorios ([fase 7](fase7-automatizacion.md)), Google
([google.md](google.md)), `ver_pantalla` ([imagenes.md](imagenes.md)), `musica` y `volumen`; y `buscar_en_lo_mio`, `ver_noticias` y
`ver_tiempo` ([conexiones.md](conexiones.md)). De OpenJarvis se usan: `file_read`, `pdf_extract`, `file_write`, `apply_patch`, `git_*`,
`web_search`, `http_request`, `calculator` y `think`.

No hay herramienta para borrar archivos: solo mediante una orden de PowerShell aprobada.

## 4. Parche del núcleo

`parches/0001-agentes-streaming-fuera-del-bucle.patch`: los agentes gestionados en streaming ejecutaban la
herramienta dentro del bucle del servidor, así que esperar un sí congelaría el servidor entero. Ahora van en
un hilo. Sin el parche no se abre ningún agujero: esas acciones se deniegan. Para aplicarlo tras reinstalar:

```powershell
git -C OpenJarvis apply ../parches/0001-agentes-streaming-fuera-del-bucle.patch
```

## 5. El modelo y las herramientas (qwen3.5:9b, medido)

| | Sin razonar | Razonando | Razonando + regla final de SOUL.md |
|---|---|---|---|
| Usa la herramienta cuando toca y no cuando no | 28 de 44 | 42 de 44 | **44 de 44** |
| Escribe bien la llamada en «crea el archivo…» | 8 de 20 | 6 de 6 | no medido aparte |
| Tiempo de la primera respuesta del modelo | 1,8 s | 4,2 s | 3,9 s |

Sin razonar se **inventaba** datos: contestaba «15,7 GB libres de 32 GB» en un equipo de 16 GB. Por eso
`pausa.py` activa el razonamiento cuando hay que decidir si se usa una herramienta, baja la temperatura a 0,2
y repite (hasta 3 intentos) si Ollama rechaza una llamada mal escrita. Repetir es seguro: la herramienta aún
no se ha ejecutado. Quitar el `presence_penalty` de fábrica (1,5) no mejoraba nada.

## 6. Pruebas

| Prueba | Resultado |
|---|---|
| `pytest` en `jarvis_ext` | **85 pasan** |
| Tests de OpenJarvis sobre agentes gestionados, con el parche | 62 pasan |
| `scripts/prueba_permisos.py`: servidor real por API, streaming, consola y agente gestionado; deniega y aprueba, y mira en disco | **10 de 10** en la última pasada; antes, 10, 10 y 9 de 10 |
| Sueltas: web, http, SSRF a 127.0.0.1 (bloqueada), git, red, servicios, abrir y cerrar la Calculadora | Bien |

El 9 de 10 fue de la prueba: usaba el mismo agente tras un «no» y este prefirió preguntar.

## 7. Límites conocidos

- Sin clave en la API, **cualquier programa de este PC** puede aprobar acciones en `127.0.0.1:8000`. Fases 8 y 9.
- La lista de órdenes prohibidas es una red de seguridad, no una garantía: la protección es leer la orden antes
  de aprobarla.
- Las tareas de varios pasos dependen de un modelo de 9B: puede equivocarse. Nada sensible sale sin un sí.
- Con el modelo cargado quedan ~1,3 GB de RAM; con otros programas abiertos las respuestas pasan de ~10 s a
  20–50 s.
- No activar los agentes externos de OpenJarvis (`claude_code`, `opencode`, `openhands`): usan herramientas
  propias que no pasan por estos permisos. El `subprocess_sandbox` de OpenJarvis no funciona en Windows.
- Sin probar en real: `apply_patch`, `pdf_extract`, `git_commit` y la pregunta en la consola interactiva.

## 8. Roadmap

Al día en `docs/fase10-version-definitiva.md`, §5.
