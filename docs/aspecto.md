# Aspecto de la web y respuestas sinceras

Hecho el 13-dic-2026, después de la fase 10.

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

Código: `components/Jarvis/Nucleo.tsx` (dibujo) y `lib/nucleo.ts` (estado y volumen), dentro de `parches/0002`.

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
