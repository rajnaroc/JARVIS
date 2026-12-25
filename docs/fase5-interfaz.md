# JARVIS · Fase 5: interfaz web

12-dic-2026. Es la web oficial de OpenJarvis (React), adaptada. La sirve el propio servidor.

## 1. Uso

**Como aplicación de escritorio** (lo normal): doble clic en el icono «JARVIS» del escritorio. Abre una ventana
propia, arranca el servidor si hace falta (unos 20 s) y lo para al cerrarla. Si el servidor ya estaba en marcha, lo
deja como estaba. Si falla, el detalle queda en `~\.openjarvis\servidor.log`. Para crear el icono:

```powershell
.\OpenJarvis\.venv\Scripts\jarvisx.exe app --acceso-directo
```

**Como web**, con el servidor en una consola:

```powershell
.\OpenJarvis\.venv\Scripts\jarvisx.exe serve
```

Abrir `http://localhost:8000`. Solo responde en este ordenador.

| Página | Qué hace |
|---|---|
| Chat | Conversación con la respuesta según se escribe, lista de conversaciones y panel «Equipo» a la derecha |
| Equipo | CPU, RAM, gráfica, VRAM, temperatura, discos y modelo en memoria, cada 2 s. Avisa si JARVIS está en pausa |
| Memoria | Lo que ha aprendido de ti. Cada recuerdo se puede borrar |
| Agentes | Crear, lanzar, programar, cambiar y borrar agentes, y ver qué han hecho ([agentes.md](agentes.md)) |
| Actividad | Cada herramienta que ha usado o intentado usar, y si la permitiste |
| Conexiones | Lo que puede mirar cuando le preguntas: el tiempo, noticias, documentos, WhatsApp, correo… ([conexiones.md](conexiones.md)) |
| Registros | Detalle técnico de la sesión |
| Ajustes | Aspecto, conexión, modelos, voz (con cuál habla, `fase6-voz.md` §11) y datos |

**Permisos:** cuando JARVIS necesita un sí, el aviso se abre solo arriba a la derecha y el título de la pestaña
cambia. Tienes 180 s; si no contestas, no se hace.

## 2. Qué se ha cambiado

Parte de Python, en `jarvis_ext` (no toca OpenJarvis):

- `web.py`: rutas `GET /v1/jarvis/estado`, `GET /v1/jarvis/recuerdos`, `DELETE /v1/jarvis/recuerdos/{id}` y
  `GET /v1/jarvis/auditoria`. Si un dato no se puede medir, devuelve vacío, nunca un valor inventado.
- `espanol.py`: plantillas de agentes, herramientas y fuentes en español. Las plantillas mandan contestar en español.
  Al modelo le llegan las descripciones originales de las herramientas, que son con las que se midió (fase 4).
- `app.py`: la aplicación de escritorio. Es la misma web en una ventana de Edge con perfil propio. No se usa la
  aplicación Tauri de OpenJarvis porque arranca `jarvis serve`, sin permisos, pausa ni herramientas de JARVIS.
- `solo_local.py`: no deja crear ningún motor de nube. OpenJarvis añadía a la lista los modelos del catálogo público
  de NVIDIA; al elegir uno, el mensaje se habría enviado a sus servidores. Se cambia con `nube = true` en
  `[permisos]` de `jarvis.toml`.
- El servidor rechaza las peticiones cuyo `Host` no sea `127.0.0.1` o `localhost` (evita que una web externa le
  hable haciéndose pasar por local). En la fase 8 hay que añadir el nombre de Tailscale a `HOSTS`.
- `config/config.toml`: Ollama en `127.0.0.1` en vez de `localhost`. Windows probaba antes IPv6 y cada conexión
  tardaba 2,1 s; también en cada llamada al modelo. `/health` ha pasado de 2,2 s a 0,02 s.

Web, en `parches/0002-web-jarvis.patch`:

- Marca, tema oscuro por defecto y textos en español.
- Páginas nuevas Equipo, Memoria y Actividad; panel lateral con datos reales.
- Quitado: sorteo «Win a Mac mini», envío de datos de ahorro a un servidor externo, invitación a la analítica y
  páginas de demostración. La analítica está desactivada en el servidor.
- La página «Conexiones» se rehízo el 25-dic-2026 y ya no tiene la pestaña «Mensajería» ([conexiones.md](conexiones.md) §3).
- El micrófono solo aparece si hay reconocimiento de voz configurado (fase 6).

## 3. Compilar

En una copia nueva, con OpenJarvis en el commit `5d8352a`:

```powershell
git -C OpenJarvis apply ../parches/0001-agentes-streaming-fuera-del-bucle.patch
```

```powershell
git -C OpenJarvis apply ../parches/0002-web-jarvis.patch
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\compilar_web.ps1
```

El script baja un npm propio a `.uv\npm` (la web pide una versión más nueva que la del sistema) y no toca el otro.

Después de cambiar la web hay que rehacer el parche 0002: las órdenes están en la
[guía de mantenimiento](guia-de-mantenimiento.md#rehacer-el-parche-de-la-web).

## 4. Pruebas

| Prueba | Resultado |
|---|---|
| `pytest` en `jarvis_ext` | 137 pasan |
| `vitest` en `OpenJarvis/frontend` | 165 pasan (con los textos esperados en español) |
| Parches 0001 y 0002 sobre una copia limpia | Se aplican y el código queda idéntico |
| Pedir `Get-Date` por el chat y aprobar | Se ejecuta y responde con la hora real |
| Pedir `Get-Location` y denegar | No se ejecuta y lo dice |
| Guardar un recuerdo por el chat y borrarlo con el botón | Bien |
| Petición con otro `Host` | Rechazada (400) |
| Icono del escritorio: abrir, usar, cerrar | Arranca en 20 s; al cerrar, el servidor se para en 5 s |
| Modelos ofrecidos | Solo los dos locales; uno de nube pedido a mano falla sin salir del PC |
| Barrido de todas las páginas, las 26 fuentes y las pestañas buscando inglés | Solo quedan nombres propios y órdenes |
| Tamaño de móvil (375 × 812) | Chat, Equipo y aviso de permisos se ven bien |

## 5. Límites conocidos

- Siguen en inglés los nombres internos de las herramientas (`file_read`…), los botones de otras webs (GitHub,
  Notion…) que se citan en los pasos, y los errores que devuelven OpenJarvis o Windows tal cual.
- Sin probar: descargar o borrar modelos desde el selector.
- Las conversaciones se guardan en el navegador, no en el servidor: desde otro navegador no se ven. La
  aplicación de escritorio tiene su propio perfil: no comparte conversaciones con la web abierta en Edge.
- La política de seguridad del servidor bloquea una fuente y una textura incrustadas. Solo afecta al aspecto.
- En el navegador integrado de Claude no se registra el modo sin conexión (`sw.js`); en Edge no da error.
- Sin clave en la API, cualquier programa de este PC puede aprobar acciones. Fases 8 y 9.

## 6. Gráfica y memoria (medido el 12-dic-2026)

`qwen3.5:9b`, con un mensaje de 3656 tokens:

| Ajustes de Ollama | Contexto | Parte en la gráfica | Escribe |
|---|---|---|---|
| De fábrica | 16384 | 84 % | 24–25 tok/s |
| Solo flash attention | 16384 | 84 % | 24–25 tok/s |
| **Flash attention + caché q8_0 (elegido)** | 16384 | 88 % | **32–36 tok/s** |
| Flash attention + caché q8_0 | 10240 | 100 % | 43 tok/s |

Se mantiene el contexto de 16384 para no recortar conversaciones ni documentos largos (se cambia con
`JARVIS_NUM_CTX`). Con los ajustes elegidos, `scripts/prueba_permisos.py` dio 10 de 10 dos veces seguidas.

Son variables del usuario de Windows y Ollama las lee al arrancar:

```powershell
[Environment]::SetEnvironmentVariable('OLLAMA_FLASH_ATTENTION','1','User'); [Environment]::SetEnvironmentVariable('OLLAMA_KV_CACHE_TYPE','q8_0','User')
```

## 7. Icono junto al reloj y atajo (20-dic-2026)

`jarvisx bandeja` (`jarvis_ext/bandeja.py`) usa la API de Windows directamente con ctypes, sin librerías nuevas:
`Shell_NotifyIconW` para el icono, `RegisterHotKey` para el atajo y una ventana oculta para recibir los mensajes. Al
abrir lanza `jarvisx app` (la misma ventana de siempre, que arranca y para el servidor) o trae al frente la que haya,
reconocida por la clase de Edge y el título «JARVIS» (o «… · JARVIS» si hay permisos pendientes).

- Una sola copia, con un mutex. La segunda le pide a la primera que abra la ventana y le cede el permiso de ponerla
  delante (`AllowSetForegroundWindow`); sin eso Windows la restauraba pero la dejaba detrás.
- Si el atajo ya es de otro programa, no se rompe nada: el icono sigue y avisa con un globo.
- Si el explorador de Windows se reinicia, el icono vuelve (`TaskbarCreated`).
- Registro en `C:\Users\<tú>\.openjarvis\bandeja.log`.

Pruebas: `tests/test_bandeja.py`, incluida una con el icono de verdad y el atajo Ctrl+Alt+Mayús+F11. En real se ha
visto que pone el icono, abre la ventana con el servidor, registra Ctrl+Alt+J (otro proceso ya no puede), trae la
ventana minimizada al frente desde una segunda copia y se quita bien. Pulsar Ctrl+Alt+J con el teclado de verdad
falta por probar: las pulsaciones simuladas desde la sesión de pruebas no disparan ningún atajo de Windows, ni uno
registrado por el propio proceso de prueba.

## 8. Roadmap

Al día en `docs/fase10-version-definitiva.md`, §5.
