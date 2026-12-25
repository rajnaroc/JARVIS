# Fase 7: automatización

Hecha el 13-dic-2026. JARVIS hace tareas solo, a una hora o cada cierto tiempo, y se puede parar en cualquier momento.

**Desde el 25-dic-2026 las tareas son [agentes](agentes.md)**, con más herramientas, su propia página y otros límites. El planificador,
los reintentos y la cancelación de aquí abajo siguen siendo los suyos. Las que ya tenías funcionan como cuenta este documento hasta que
las cambies y las guardes.

## 1. Cómo se usa

- **Desde el chat o la voz**: «cada mañana a las 8 mira si queda disco». Pide permiso enseñando el nombre, la hora y lo que
  hará. Para avisarte de algo sin que JARVIS tenga que hacer nada están los recordatorios (apartado 8).
- **Desde la web**, en Agentes: crear, lanzar, pausar, **parar** y ver la próxima fecha y las últimas ejecuciones.
- Al acabar o fallar una tarea programada sale un **aviso de Windows** con el resultado.

Solo trabajan con JARVIS en marcha. Desde el 24-dic-2026, al cerrar la ventana el servidor sigue mientras quede alguna tarea
o recordatorio esperando su hora, y lo dice con un aviso. Para pararlo: «Cerrar JARVIS del todo», en el menú del icono.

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
- Las que usan el modelo del PC van de una en una: solo hay una gráfica.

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

Al día en `docs/fase10-version-definitiva.md`, §5.

## 8. Recordatorios y órdenes al momento (24-dic-2026)

Un recordatorio era una tarea más: la hacía el modelo. Llegaba tarde y, de noche, con JARVIS en pausa, no llegaba. Ahora es un
texto y una hora, sin modelo.

| | |
|---|---|
| Entenderlo | `ordenes.py` y `tiempo.py`: «en 20 minutos», «mañana a las 10», «todos los lunes a las 9», «cada 2 horas». Si la frase deja dudas, la entiende el modelo y usa la herramienta `recordar` |
| Avisar | `recordatorios.py`: un hilo que mira cada segundo. En Windows, un aviso que se queda en pantalla, con «Hecho» y «Posponer»; y en los móviles que lo hayan pedido |
| JARVIS cerrado a esa hora | Sale al abrirlo y dice de cuándo era. Los que se repiten no repasan todos los perdidos |
| Límites | 50 a la vez, 200 letras, y 5 minutos como mínimo entre repeticiones |

Se guardan en `~/.openjarvis/recordatorios.db` y van en las copias de seguridad. Se ven en `GET /v1/jarvis/tareas` y se quitan con
`DELETE /v1/jarvis/recordatorios/{id}`.

**Órdenes al momento.** Las frases cortas de música, volumen, recordatorios, la hora y el día no esperan a ningún modelo. Pasan
por los mismos permisos y quedan en la misma auditoría. Solo valen frases enteras que no puedan querer decir otra cosa:
«¿cómo pauso un vídeo?» la contesta el modelo. La música va por los controles de Windows (`multimedia.py`), así que dice si de
verdad se ha hecho.

**Avisos en el móvil** (`push.py`). Es Web Push, la única forma de despertar a un móvil: cada aviso sale del PC cifrado para ese
navegador y lo reparte su fabricante, que ve que llega algo, no lo que dice. Se pide desde cada móvil vinculado, hace falta
HTTPS (`docs/fase8-remoto.md` §5) y a uno revocado no se le manda nada.

| Prueba | Resultado |
|---|---|
| `scripts/prueba_ordenes.py`: servidor y modelo reales, con reproductor y altavoz de mentira | Bien: elige la herramienta y calcula el día |
| `scripts/prueba_push.py`: un aviso real, por Google, a un Chrome vacío | 12 de 12. El primero en un navegador nuevo puede tardar ~27 s |
| Un recordatorio en Windows, con el mismo código | Sale con su texto y los botones «Posponer» y «Hecho» |
| En un móvil de verdad | Sin probar: falta activar HTTPS |
