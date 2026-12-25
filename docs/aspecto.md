# Aspecto de la web y respuestas sinceras

Hecho el 13-dic-2026, después de la fase 10. Rediseñado el 25-dic-2026.

## El inicio

Todo lo llamativo está en un solo sitio, el núcleo, que es además un reloj de 12 horas. La aguja blanca marca la hora y cada
señal ámbar, un recordatorio de las próximas 12 horas; al pasar el ratón dice cuál es. El arco ámbar va de ahora al
siguiente. Debajo, el saludo, el día y tus próximos recordatorios. Si no hay ninguno, cuatro cosas que puedes pedirle.

Alrededor, todo está callado: sin rejillas, brillos ni recuadros, y con dos colores que significan algo.

- **Cian:** JARVIS y lo que se puede pulsar.
- **Ámbar:** lo que te espera a ti (un permiso, un recordatorio) o lo que sale del PC (la nube).

Mientras trabaja, cada paso es una línea en palabras («Ha buscado archivos: factura»), que se abre para ver los datos. En
Actividad está todo lo que ha hecho, por días, con lo que le dejaste y lo que no. El modelo, los segundos y los tókenes de
cada respuesta están en su botón «Detalles».

Los títulos van en Bahnschrift, la letra de las señales de tráfico, y el texto en Segoe UI: las dos vienen con Windows y no se
descarga nada (en el móvil, las del sistema). Hay tema claro y oscuro. En los dos, cada color de texto tiene un contraste de
4,5 o más con cualquiera de los fondos.

## El núcleo

Mezcla de las películas: anillos cian de visor alrededor de una esfera holográfica dorada. Grande con el chat vacío;
detrás de la conversación, muy tenue. Cada estado es real:

| Estado | Se ve |
|---|---|
| En línea | Cian, giro lento |
| Escuchando | Late con el volumen del micrófono |
| Pensando | Gira cinco veces más rápido y la esfera se deshace |
| Respondiendo | Rápido, más ordenado |
| Hablando | Late con la voz que suena |
| Esperando tu permiso | Ámbar |
| En pausa (FrankyCoach) | Gris y quieto |
| Sin conexión | Rojo |

Código, dentro de `parches/0002`: `components/Jarvis/Nucleo.tsx` (dibujo), `lib/nucleo.ts` (estado y volumen),
`Jarvis/Reloj.tsx`, `Chat/Inicio.tsx`, `lib/pasos.ts` (cada herramienta, en palabras) y los colores, al principio de `index.css`.

**Coste.** 28 fotogramas por segundo, 0,4 ms cada uno, y ~5 % de la gráfica. El modelo escribe igual: 35–36 tokens/s sin
él y 35–37 con él. En pausa no dibuja nada. Con la ventana en segundo plano baja a 15; oculta, se para.

Se quita en Ajustes, «Animaciones». No sigue la opción de Windows, que en este PC está desactivada.

## Respuestas sinceras

Probándolo salió un fallo: se denegó crear un archivo por una ruta incompleta, y el modelo contestó «creado
correctamente». Ahora:

- Si una acción no se ha ejecutado, el sistema lo añade a la respuesta («No se ha hecho»), diga lo que diga el modelo.
  Vale para el chat, la consola, la voz y las tareas (`jarvis_ext/honestidad.py`).
- Con `Documentos\x.txt`, el modelo recibe la ruta buena y lo repite; entonces te pide permiso.

Límite: si el modelo dice haber hecho algo sin haber llamado a ninguna herramienta, no se detecta. El registro
(`jarvisx auditoria`) sí dice la verdad.

Pruebas: 336 tests propios, 188 de la web y `prueba_permisos.py`, 10 de 10 con el modelo real.

## Versión vieja al actualizar

El navegador guarda la web, y tras actualizar JARVIS la primera apertura enseñaba la anterior. Ahora la página mira al
abrirse si hay versión nueva y se recarga sola (`lib/actualizar.ts`), salvo que estés escribiendo o hayan pasado más de
20 s. Comprobado en Edge con dos versiones reales: cambia a los 3 s.
