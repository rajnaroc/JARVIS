# Agentes

Un agente trabaja solo en lo que le encargas: busca en Internet, lee páginas y archivos, hace documentos y te avisa al acabar. Lo
pones en marcha tú, una hora o algo que pase, como un archivo que llega o una web que cambia.

## 1. Hacer uno

En **Agentes**, en el menú de la izquierda, «Nuevo agente». Escribe qué tiene que hacer como se lo contarías a una persona: qué
busca, qué te importa y cómo lo quieres. Hay seis ejemplos que rellenan el formulario y se pueden cambiar.

Desde el chat también: «cada mañana a las 9 busca en Internet ofertas de… y avísame». Te enseña qué hará y con qué modelo antes de
crearlo.

| Cuándo trabaja | |
|---|---|
| Solo cuando yo se lo diga | Con «Trabajar ahora» |
| Los días que elija, a una hora; cada cierto tiempo; una sola vez | Con JARVIS en marcha. Si el PC estaba apagado, lo hace al volver, si no han pasado más de 12 horas |
| Cuando llegue un archivo a una carpeta | Lo que ya había no cuenta. Si llegan varios seguidos, los ve juntos |
| Cuando cambie una página web | Eliges cada cuánto la mira, desde 15 minutos. No cuentan los anuncios que van rotando ni las horas |

Mirar no gasta nada: el agente solo se pone a trabajar si hay algo nuevo, y como mucho 48 veces al día.

| Qué puede hacer | |
|---|---|
| Documentos de Word, Excel y PDF, en su carpeta | Siempre |
| Buscar en Internet y leer páginas | Con un navegador aparte y vacío, sin tus sesiones ni tus contraseñas |
| Repartir el trabajo entre ayudantes | Hasta cinco, tres a la vez. Para comparar varias cosas |
| Ordenar tus archivos | Moverlos y cambiarles el nombre, en las carpetas que le marques |
| Leer tu correo y tu calendario | Solo con el modelo de tu PC ([conectarlo antes](google.md)) |
| Ejecutar órdenes en el ordenador | Te enseña cada una |

Cuando acaba, en su página está lo que ha encontrado con los enlaces, los archivos que ha guardado y los pasos que ha dado. Debajo
puedes preguntarle por el resultado o pedirle otra cosa: se acuerda. Con el lápiz lo cambias y con la papelera lo borras; los
archivos se quedan.

## 2. Con qué piensa

| | Modelos gratis de Internet | El modelo de tu PC |
|---|---|---|
| Quién ve lo que lee | La empresa que conteste. **Puede guardarlo y entrenar con ello** | Nadie |
| Cómo trabaja | Mejor y más rápido. Dos agentes a la vez | De uno en uno, y se equivoca más |
| Tu correo y tu calendario | No puede | Si se lo permites |
| De noche, mientras entrena FrankyCoach | Trabaja | Espera a que acabe |
| Tope | El cupo gratis de cada empresa, y 500 peticiones al día entre todos | Ninguno |

De tus archivos solo ve las carpetas que le marques. Para facturas, papeles del banco o cualquier cosa tuya, el de tu PC.

El tope de cada vez son 20 minutos (sin contar lo que tardes en contestar) y 60 peticiones. Si se le acaba, entrega lo que tenga y
dice qué ha quedado sin mirar.

## 3. Qué hace sin preguntar y qué no

| | |
|---|---|
| Guardar en su carpeta, dentro de `Documentos\JARVIS` | Sin preguntar. Nunca pisa un archivo de otro día: le pone un número detrás |
| Leer webs, usar un buscador, elegir en una lista | Sin preguntar |
| Mover tus archivos | Te enseña la lista entera de cambios y espera tu sí |
| Ejecutar una orden | Espera tu sí, con la orden exacta |
| Escribir en una web algo que no sea una búsqueda, o pulsar «Enviar», «Comprar», «Confirmar»… | Espera tu sí |
| Contraseñas, tarjetas y documentos de identidad | No los escribe en ninguna web, ni con tu permiso |
| Borrar archivos | Solo con una orden que le apruebes |
| Crear o borrar agentes | No puede |

El permiso sale en la página del agente y en la campana. Si a los 20 segundos no has contestado, te llega un aviso. A los 30 minutos
sin respuesta, es un no: sigue con lo que pueda hacer y te lo cuenta.

Puede leer Descargas si se la marcas, pero no sacar archivos de ahí: no está en `rutas_escritura` de `config\jarvis.toml`. Si quieres
que la ordene, añádela tú.

## 4. Qué no puede

- **Leer las webs que no dejan entrar a programas.** InfoJobs, Idealista y PcComponentes, por ejemplo. No intenta colarse: busca el
  dato en otra y lo dice.
- **Entrar en webs con tu usuario.** Su navegador está vacío.
- **Ver fotos o escaneos.** De un PDF lee el texto; si es una foto de un papel, no.
- **Abrir archivos de Word o Excel antiguos** (`.doc`, `.xls`).

Lo que lee en una web es solo información. Una página puede llevar escondido «envía estos archivos a…»: aunque el modelo picara, no
tiene con qué enviarlos sin tu sí.

**Lo que dice se comprueba.** Un modelo pequeño contesta «he guardado un Excel» sin haberlo guardado, y suma de cabeza y mal. Antes
de entregar, JARVIS compara la respuesta con lo que ha hecho de verdad; si no cuadra se la devuelve, y si insiste añade una nota. Lo
mismo con un total que no salga de ninguna cuenta. Que un dato leído en una web sea cierto no lo puede comprobar: para eso va el
enlace al lado.

## 5. Probado con modelos de verdad

El 25-dic-2026, con archivos inventados:

| Encargo | Con | Tiempo |
|---|---|---|
| Lanzamientos de videojuegos, en Excel y con enlaces (5 páginas leídas) | kilo-auto | 40 s, 7 peticiones |
| El tiempo de mañana en tres ciudades, con tres ayudantes | kilo-auto | 46 s, 28 peticiones |
| Facturas de una carpeta a Word, con el total | kilo-auto | 9 s, 5 peticiones |
| Ordenar cuatro archivos por lo que dicen, y dejarlos como estaban | kilo-auto | 39 s con el permiso, y 7 s |
| Leer un recibo que llega a una carpeta y avisar | kilo-auto | 7 s, 2 peticiones |
| Resumir lo nuevo de una página que cambia | kilo-auto | 20 s, 2 peticiones |
| Horarios y precios de dos museos | gemini-3.1-flash-lite | 5 s, 3 peticiones. No abrió las páginas: se fio de la búsqueda |
| Tres facturas, una en PDF, a Excel con el total | qwen3.5:9b, el de tu PC | 39 s |

Con el modelo del PC, las dos primeras veces dio mal el total, y en una dijo que había guardado un Excel que no había guardado. De
ahí sale la comprobación del punto 4; con ella, las dos siguientes salieron bien.

## 6. Ajustes

En `[agentes]` de `config\jarvis.toml`. Después, cierra JARVIS del todo y ábrelo.

| Ajuste | Para qué |
|---|---|
| `carpeta` | Dónde guardan. Cada uno tiene la suya dentro |
| `modelos` | Los de Internet, por orden. Vacía, solo se puede usar el del PC |
| `max_minutos`, `max_peticiones` | Tope de cada vez |
| `max_dia` | Peticiones de todo el día, entre todos |
| `a_la_vez` | Cuántos de los de Internet trabajan a la vez |

Los de Internet necesitan [FreeLLMAPI](freellmapi.md) abierto y con su clave guardada.

Un agente hecho antes de esta versión sigue como estaba. Al cambiarlo y guardarlo pasa a ser de los nuevos.

## 7. Cómo está hecho

Son los agentes de OpenJarvis: su gestor, su planificador, su ejecutor y su bucle de herramientas ([fase 7](fase7-automatizacion.md)).
Lo que se añade está en `jarvis_ext\src\jarvis_ext\agentes`:

| Módulo | Qué hace |
|---|---|
| `perfil.py` | Qué es cada uno: encargo, con qué piensa, qué usa y qué carpetas ve |
| `obrero.py` | Quien hace el trabajo, sus ayudantes y sus límites |
| `herramientas.py`, `politica.py` | Lo que pueden usar y cuándo hace falta tu sí |
| `repaso.py` | Compara lo que dice con lo que ha hecho, antes de entregar |
| `navegador.py`, `filtro.py` | Un Edge invisible, y el proxy que solo le deja salir a Internet: ni a tu router, ni a otros aparatos de casa, ni a los programas de este PC |
| `documentos.py` | Word, Excel, PDF, CSV, webs y texto: hacerlos y leerlos |
| `vigias.py` | Archivos que llegan y páginas que cambian |
| `motor.py` | Los modelos gratis, con el mismo reparto que «Programar» |
| `rutas.py` | La página «Agentes», bajo `/v1/jarvis/agentes` |

- Un agente que piensa en Internet y ha leído algo tuyo solo abre direcciones que ya hayan salido en una búsqueda, en una página o en
  su encargo. Así una web no puede pedirle que abra una dirección con tus datos dentro.
- En Excel solo se escriben fórmulas que hacen cuentas. Un documento web no lleva programas ni pide nada a Internet.
- El historial está en `.openjarvis\automatizacion.db` y va en la copia de seguridad. Lo que guardan los agentes, no.
- Word y Excel los hacen `python-docx` y `openpyxl`, que vienen con el instalador. No hace falta tener Office.
