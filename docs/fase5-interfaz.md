# JARVIS · Fase 5: interfaz web

12-dic-2026. Es la web oficial de OpenJarvis (React), adaptada. La sirve el propio servidor.

## 1. Uso

```powershell
.\OpenJarvis\.venv\Scripts\jarvisx.exe serve
```

Abrir `http://localhost:8000`. Solo responde en este ordenador.

| Página | Qué hace |
|---|---|
| Chat | Conversación con la respuesta según se escribe, lista de conversaciones y panel «Equipo» a la derecha |
| Equipo | CPU, RAM, gráfica, VRAM, temperatura, discos y modelo en memoria, cada 2 s. Avisa si JARVIS está en pausa |
| Memoria | Lo que ha aprendido de ti. Cada recuerdo se puede borrar |
| Agentes | Crear, lanzar, programar y borrar agentes |
| Actividad | Cada herramienta que ha usado o intentado usar, y si la permitiste |
| Conexiones | Fuentes externas (correo, calendario, carpetas) |
| Registros | Detalle técnico de la sesión |
| Ajustes | Aspecto, conexión, modelos, voz y datos |

**Permisos:** cuando JARVIS necesita un sí, el aviso se abre solo arriba a la derecha y el título de la pestaña
cambia. Tienes 180 s; si no contestas, no se hace.

## 2. Qué se ha cambiado

Parte de Python, en `jarvis_ext` (no toca OpenJarvis):

- `web.py`: rutas `GET /v1/jarvis/estado`, `GET /v1/jarvis/recuerdos`, `DELETE /v1/jarvis/recuerdos/{id}` y
  `GET /v1/jarvis/auditoria`. Si un dato no se puede medir, devuelve vacío, nunca un valor inventado.
- El servidor rechaza las peticiones cuyo `Host` no sea `127.0.0.1` o `localhost` (evita que una web externa le
  hable haciéndose pasar por local). En la fase 8 hay que añadir el nombre de Tailscale a `HOSTS`.
- `config/config.toml`: Ollama en `127.0.0.1` en vez de `localhost`. Windows probaba antes IPv6 y cada conexión
  tardaba 2,1 s; también en cada llamada al modelo. `/health` ha pasado de 2,2 s a 0,02 s.

Web, en `parches/0002-web-jarvis.patch`:

- Marca, tema oscuro por defecto y textos en español.
- Páginas nuevas Equipo, Memoria y Actividad; panel lateral con datos reales.
- Quitado: sorteo «Win a Mac mini», envío de datos de ahorro a un servidor externo, invitación a la analítica y
  páginas de demostración. La analítica está desactivada en el servidor.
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

Después de cambiar la web hay que rehacer el parche 0002 con `git diff` dentro de `OpenJarvis`, sin
`frontend/tsconfig.tsbuildinfo`.

## 4. Pruebas

| Prueba | Resultado |
|---|---|
| `pytest` en `jarvis_ext` | 92 pasan |
| `vitest` en `OpenJarvis/frontend` | 161 pasan (se cambiaron los textos de 3 ficheros de test al español) |
| Parches 0001 y 0002 sobre una copia limpia | Se aplican y el código queda idéntico |
| Pedir `Get-Date` por el chat y aprobar | Se ejecuta y responde con la hora real |
| Pedir `Get-Location` y denegar | No se ejecuta y lo dice |
| Guardar un recuerdo por el chat y borrarlo con el botón | Bien |
| Petición con otro `Host` | Rechazada (400) |
| Tamaño de móvil (375 × 812) | Chat, Equipo y aviso de permisos se ven bien |

## 5. Límites conocidos

- **Sigue en inglés**: plantillas de agentes y descripciones de herramientas (vienen del servidor), los pasos para
  conectar cada fuente o canal de mensajería y algún aviso de error.
- Sin probar: conectar una fuente de Conexiones, crear y lanzar un agente desde la web (por la API sí, fase 4) y
  descargar o borrar modelos desde el selector.
- Las conversaciones se guardan en el navegador, no en el servidor: desde otro navegador no se ven.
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

## 7. Roadmap

Al día en `docs/fase6-voz.md`, §7.
