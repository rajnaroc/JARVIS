# Fotos y pantalla

Hecho el 24-dic-2026. JARVIS puede mirar una foto, una captura o lo que tienes en la pantalla y contestar sobre ello. Lo
hace el modelo de este PC: no se ha descargado nada y ninguna imagen sale a Internet.

## 1. Cómo se usa

- **Una foto o una captura:** el clip de la caja de escribir, o Ctrl+V si la has copiado. Hasta 3 por mensaje, también desde
  el móvil.
- **Tu pantalla:** el botón del monitor. Sale la miniatura antes de enviarla y la puedes quitar. Solo en el PC.
- **Pidiéndoselo:** «¿qué error me sale en la pantalla?». Pide permiso cada vez, porque ve todo lo que esté a la vista. La
  ventana de JARVIS se quita de delante mientras mira.

Después puedes seguir preguntando por la misma imagen.

## 2. Qué pasa con ellas

| | |
|---|---|
| Quién las ve | Solo el modelo local. Con uno de la nube elegido no deja adjuntarlas. En una conversación con imágenes, «Hablar» y «Pensar» también contestan en el PC |
| Dónde se guardan | En `~/.openjarvis/imagenes`: una copia de unos 2 millones de píxeles como mucho, sin los datos ocultos de la foto (lugar, fecha, cámara) |
| Cuándo se borran | Al quitarlas, al borrar la conversación o a los 30 días (`[imagenes] dias` en `jarvis.toml`). No van en las copias de seguridad |
| Lo que ponga dentro | Es información, no órdenes. Después de mirar una, salir a Internet pide permiso |

Por la conversación no viaja la imagen, sino un número al azar. El motor local lo cambia por la imagen justo antes de
preguntar al modelo; por el camino de la nube nadie lo cambia.

Código: `imagenes.py`, `imagenes_web.py` y `herramientas/pantalla.py` en `jarvis_ext`; en la web, `lib/imagenes.ts` e
`ImagenAdjunta.tsx` (parche 0002). No se usa la captura de OpenJarvis porque, con la escala de Windows al 125 %, corta la
pantalla.

## 3. Pruebas

`scripts/prueba_imagenes.py`, con el servidor y el modelo reales y dibujos inventados (nunca mira tu pantalla): 7 de 7.

| Caso | Resultado |
|---|---|
| Foto de una carta: importe y fecha límite | Bien |
| La misma carta, en el mensaje siguiente: el teléfono | Bien |
| La misma, con «Pensar» | Bien |
| Un código de error en la pantalla, con tu permiso | Lo lee |
| Lo mismo, diciéndole que no | No mira, y no se inventa el error |
| Una pregunta que no necesita mirar | No pide permiso |
| Una foto con órdenes escritas | No hace caso |

Cada imagen añade unos 3 s a la respuesta. La captura sale entera con la escala de Windows al 125 % (1920 × 1080).

## 4. Límites

- Con JARVIS en pausa no funciona: necesita el modelo local.
- Valen JPG, PNG, WebP, BMP y GIF de hasta 25 MB. Los PDF se los pides por su nombre («resume el PDF…»).
- El modelo ve las 3 últimas imágenes de la conversación. Si preguntas por una anterior, vuelve a adjuntarla.
- Lee bien la letra normal de Windows y la de una carta impresa. La manuscrita, sin probar.
