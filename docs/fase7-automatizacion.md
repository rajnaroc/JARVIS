# Fase 7: automatización

Hecha el 13-dic-2026. JARVIS hace tareas solo, a una hora o cada cierto tiempo, y se puede parar en cualquier momento.

## 1. Cómo se usa

- **Desde el chat o la voz**: «dentro de 10 minutos recuérdame…», «cada mañana a las 8 mira si queda disco». Pide
  permiso enseñando el nombre, la hora y lo que hará.
- **Desde la web**, en Agentes: crear, lanzar, pausar, **parar** y ver la próxima fecha y las últimas ejecuciones.
- Al acabar o fallar una tarea programada sale un **aviso de Windows** con el resultado.

Solo trabajan con JARVIS abierto (la aplicación o `jarvisx serve`); la aplicación para el servidor al cerrarse. Arrancar
con Windows se decide en la fase 10.

## 2. Qué trae OpenJarvis y qué faltaba

Se reutiliza su gestor de agentes persistentes (SQLite), su planificador y su ejecutor, sin tocar su código.

| En OpenJarvis | Con JARVIS |
|---|---|
| Un agente que falla se relanza sin fin | 3 intentos por ejecución; tras 3 ejecuciones fallidas seguidas deja de lanzarse y pide atención |
| No se puede parar una ejecución | Se para en menos de 1 s, también con el modelo a mitad de una respuesta |
| `timeout_seconds` no para el trabajo | 20 minutos como máximo, y se para de verdad |
| Lo que tocaba con el PC apagado se pierde | Se hace una vez al volver, si no han pasado más de 12 h |
| Cambiar un horario exige reiniciar | Tiene efecto en 5 s |
| Un horario mal escrito impide arrancar los demás | Solo se para ese, y dice por qué |
| Se puede repetir cada segundo | 5 minutos como mínimo |
| La pausa de FrankyCoach cuenta como error | Espera a que acabe; si empieza a mitad, la tarea se repite entera después |
| Un reintento pierde los mensajes del usuario | Se conservan |
| Solo cron e intervalos | También una sola vez |

## 3. Módulos

| Archivo (`jarvis_ext/src/jarvis_ext/`) | Qué hace |
|---|---|
| `automatizacion.py` | Planificador, reintentos, límites e historial (`~/.openjarvis/automatizacion.db`) |
| `ejecuciones.py` | Cancelación y tiempo máximo. Cada ejecución habla con Ollama por su propia conexión: cortarla no corta el chat |
| `avisos.py` | Aviso de Windows |
| `herramientas/tareas.py` | `programar_tarea`, `listar_tareas`, `cancelar_tarea` |

Rutas nuevas: `GET /v1/jarvis/tareas` y `POST /v1/jarvis/tareas/{agente}/cancelar`. Los límites están en
`config/jarvis.toml`, sección `[automatizacion]`.

## 4. Seguridad

- Programar y borrar tareas pide confirmación. Listarlas no.
- **Una tarea no puede crear ni borrar tareas**: no se pueden multiplicar. Además, 30 como máximo desde el chat.
- Aprobar una tarea no aprueba lo que haga: si a su hora quiere escribir o ejecutar algo, vuelve a pedir permiso y, si
  nadie contesta en 180 s, no lo hace.
- Una ejecución cancelada no puede usar más herramientas, aunque el agente siguiera.
- Las tareas van de una en una: solo hay una gráfica.

## 5. Pruebas

| Prueba | Resultado |
|---|---|
| `pytest` en `jarvis_ext` | 185 pasan (antes, 137) |
| `vitest` en la web | 167 pasan (antes, 165) |
| `scripts/prueba_tareas.py`: servidor y modelo reales | 7 de 7, dos veces |
| `scripts/prueba_permisos.py`, por haber tocado los permisos | 10 de 10 |
| Tarea a la que le tocaba con el servidor parado | Se hizo sola al volver |
| Lanzar y parar con los botones de la web | Bien |
| Aviso de Windows | Windows lo acepta sin error; falta que lo confirme una persona |

Los reintentos, la parada por fallos, el tiempo máximo y la pausa de FrankyCoach están probados con el gestor y el
ejecutor reales de OpenJarvis, pero con fallos provocados, no con el modelo.

## 6. Límites conocidos

- El modelo elige la hora al programar desde el chat: conviene leerla en la petición de permiso.
- «Parar» deja a medias lo que hubiera hecho, no lo deshace. Una herramienta ya empezada termina.
- La tarjeta de la web tarda hasta 5 s en reflejar un cambio.

## 7. Roadmap

| Fase | Estado |
|---|---|
| 1 Auditoría, 2 Instalación, 3 Core, 4 Herramientas, 5 Interfaz | Hechas |
| 6 Voz | Hecha, a falta de probarla con micrófono |
| 7 Automatización | Hecha |
| 8 Remoto | **Siguiente**: uso desde el móvil, autenticación y Tailscale |
| 9 Seguridad y pruebas, 10 Versión definitiva | Pendientes |
