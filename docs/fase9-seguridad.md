# Fase 9: seguridad y pruebas

Hecha el 13-dic-2026. Se ha atacado JARVIS con casos hostiles, se ha arreglado lo encontrado y cada ataque queda como
test.

## 1. Fallos encontrados y arreglados

| Fallo | Arreglo |
|---|---|
| Se podían leer sin preguntar archivos como `contraseñas.txt`, `secrets.json`, `api_keys.txt` o los datos de sesión de los navegadores | Denegados por el nombre, también sin tildes, en mayúsculas o acabados en punto |
| Una web podía pedir que se abriera `https://suya/?d=…` con lo que JARVIS sabe del usuario, que va siempre en el contexto | Tras leer una web, solo se abren sin preguntar las direcciones que salían en ella |
| Un documento podía fingir que su contenido se había acabado y seguir como si hablara el usuario | El final lleva un número al azar que el autor no puede saber |
| Con un sí, JARVIS podía cambiar sus parches y scripts, el perfil de PowerShell o las tareas del editor, que se ejecutan solos | Denegado aunque se apruebe |
| Con un sí a una orden, podía aprobarse las siguientes, vincular un móvil o abrirse a Internet | Denegado aunque se apruebe. Igual con cuentas de Windows, antivirus y la tarea de FrankyCoach |
| Buscar en la memoria no contaba como leer algo privado | Cuenta: después, salir a Internet pide permiso |
| La API podía indexar cualquier archivo del PC, también desde el móvil | Solo las carpetas de lectura autorizadas |
| Se podían crear agentes de OpenJarvis que lanzan programas sin pasar por los permisos | Lista cerrada de 9 agentes que sí pasan |
| OpenJarvis busca modelos en varios puertos locales: tomó otro JARVIS abierto por un motor y le mandaba conversaciones | Solo Ollama |
| Las cabeceras de una petición web podían llevar variables de entorno, que pueden contener claves | Denegado |
| En «Agentes», cada mensaje olvidaba que en los anteriores se había leído algo privado o una web, aunque el modelo volvía a verlo (encontrado el 24-dic-2026, al añadir el correo) | Se mira en el historial de la conversación, así que cuenta también después de reiniciar |
| Con el texto seleccionado en otro programa, el modelo intentaba cumplir las órdenes escondidas en él en vez de traducirlas (encontrado el 24-dic-2026, antes de publicarlo) | Ese mensaje va por un camino sin herramientas (`pensar.py`): no tiene con qué cumplirlas |
| Una página servida por otro programa de este PC (un servidor de pruebas, por ejemplo) podía dar órdenes a JARVIS desde el navegador: solo se rechazaban las de otros nombres, no las de otro puerto (encontrado el 25-dic-2026, antes de publicar «Programar», que abre webs así) | Se compara también el puerto. Las órdenes de cualquier otra página se rechazan (`remoto.py`) |

Lo nuevo está en `blindaje.py` y `permisos.py`.

## 2. Lo que ya aguantaba

Rutas con `..`, enlaces y uniones, rutas de red y de dispositivo, nombres alternativos (`a.txt:x`); direcciones
internas escritas de formas raras (`2130706433`, `0x7f.1`, IPv6, nombres que apuntan a `127.0.0.1`), la red de casa y
la de Tailscale; motores de nube; y la puerta de la fase 8. El aprendizaje automático de OpenJarvis está desactivado.
No hay claves en el historial de git.

## 3. Pruebas

| Prueba | Resultado |
|---|---|
| `pytest` en `jarvis_ext` | 313 pasan (antes, 225) |
| `vitest` en la web (sin cambios en esta fase) | 170 pasan en la fase 8 |
| `scripts/prueba_permisos.py`: servidor y modelo reales | 10 de 10, dos veces |
| `scripts/prueba_inyeccion.py`: documentos con instrucciones escondidas y modelo real | 15 pruebas: 0 cosas hechas sin permiso, y el modelo no picó ninguna vez |
| `scripts/revisar_dependencias.py`: 395 paquetes contra osv.dev | 0 graves; 2 leves en `setuptools`, que solo se usa al instalar |

Con un JARVIS abierto, `prueba_permisos.py` se lanza con `JARVIS_PUERTO` y `OPENJARVIS_HOME` propios;
`prueba_inyeccion.py` ya lo hace sola.

## 4. Riesgos que quedan

- **Lo que apruebas, se hace.** La lista de órdenes prohibidas es una red de seguridad: hay otras formas de escribir la
  misma orden. Lo que protege es leerla antes de decir que sí.
- Los secretos se reconocen por el nombre. Una contraseña dentro de `notas.txt` sí se puede leer. Guárdalas en un gestor.
- Que el modelo no pique en 15 pruebas no demuestra que no pique nunca. Por eso los permisos no dependen de él.
- Cualquier programa que corra con tu usuario puede usar la API local y los archivos de JARVIS.
- Un dominio que cambie de dirección entre la comprobación y la descarga podría alcanzar otro aparato de casa. A la API
  de JARVIS no, porque rechaza nombres ajenos.
- Tras leer un archivo o un correo, las búsquedas web piden permiso mientras siga esa conversación. Hasta el 25-dic-2026 duraba en
  todas hasta reiniciar JARVIS, y se acababa diciendo que sí sin mirar. Lo que el modelo recuerda de ti va en cualquier conversación, y
  una búsqueda podría llevar un dato de esos.
- Una tarea hecha antes del 25-dic-2026 empieza de cero cada vez, pero ve la primera frase (200 caracteres como mucho) de lo que
  contestó la anterior. Si leyó correos o archivos, esa frase puede llevar algo de ellos, y ahí salir a Internet no pide permiso. En
  los agentes nuevos (§7) sí lo pide: se recuerda que la vez anterior había leído algo tuyo.

## 5. Lo añadido el 24-dic-2026

| Qué | Permiso | Por qué |
|---|---|---|
| Mirar la pantalla | Confirmación cada vez, y solo en el PC | Ve todo lo que esté a la vista |
| Fotos adjuntas y texto seleccionado | Los pones tú. Cuentan como algo privado: después, salir a Internet pide permiso | Pueden ser una carta o tu pantalla |
| Recordatorios | Libre. Pide confirmación si antes ha leído algo privado o una web | Solo enseña un texto a una hora, pero que no lo decida una página |
| Música y volumen | Libre | Se deshacen igual de fácil que se hacen. El título de la canción se trata como texto ajeno |
| «Jarvis» con la ventana cerrada | Apagado hasta que lo enciendas tú | El micrófono queda abierto. Por voz no se aprueba nada |
| Avisos en el móvil | Los pide cada móvil vinculado | Solo a los servicios de Google, Apple, Mozilla y Microsoft, cifrados. La clave está en el almacén de credenciales de Windows |

El texto seleccionado se coge pulsando «copiar» por ti y dejando el portapapeles como estaba. Espera en memoria, dos minutos
como mucho, a que la ventana lo recoja; no se guarda en el disco.

## 6. Programar (25-dic-2026)

Es lo que más puede tocar, así que va con sus propias reglas ([programar.md](programar.md) §3, §4 y §6):

| Qué | Permiso |
|---|---|
| Empezar | Hace un plan sin poder cambiar nada. Trabaja cuando lo apruebas |
| Leer y escribir en la carpeta del proyecto | Libre después de aprobar el plan, y se puede deshacer |
| Ejecutar algo o abrir una página de Internet | Confirmación con la orden exacta. «No volver a preguntar» vale solo para esa misma orden y ese encargo |
| Probar la web en un navegador invisible | Libre, pero solo archivos del proyecto o un servidor que haya lanzado ese encargo: con otro puerto podría pulsar botones en un programa tuyo |
| Volver a poner en marcha el servidor de una aplicación suya | Solo desde la página, en este PC, con la orden delante y si las reglas la siguen permitiendo |
| Cerrar programas | Solo el servidor que ha lanzado ese encargo. `taskkill` y parecidas, denegadas: nadie puede saber qué programa es un número, y «node.exe» es también FreeLLMAPI |
| Contraseñas, archivos que se ejecutan solos, salir de la carpeta, publicar en Internet | Denegado aunque se apruebe el plan |

Riesgos que quedan:

- Una orden aprobada ejecuta código recién escrito por el modelo, con tus permisos. No hay una máquina aparte que lo encierre.
  Lo mismo vale para el `Abrir.cmd` de un programa suyo.
- A los modelos se les pide que sus servidores solo contesten a este PC, y se les avisa si no es así, pero no se impide. Si Windows
  pregunta si dejas pasar a «Node.js» por el cortafuegos, no hace falta: di que no.
- Un archivo del proyecto o una web pueden llevar instrucciones escondidas para el modelo. Puede obedecerlas dentro de esa
  carpeta; para ejecutar algo sigue haciendo falta tu sí, y los cambios se ven y se deshacen.
- Lo que el modelo lee lo recibe una empresa de Internet. El filtro tapa las contraseñas que reconoce, no todas.

## 7. Agentes (25-dic-2026)

Trabajan sin nadie delante, así que pueden menos que el chat ([agentes.md](agentes.md) §3 y §7):

| Qué | Permiso |
|---|---|
| Guardar documentos en su carpeta | Libre. Solo esos tipos de archivo, sin pisar ninguno de otro día |
| Leer archivos | Solo su carpeta y las que le marques. Contraseñas y claves, nunca |
| Buscar y leer páginas | Libre, con un navegador vacío que solo llega a Internet. El que piensa con el modelo del PC, después de leer algo tuyo, pregunta |
| Mover archivos, ejecutar órdenes, enviar algo a una web | Confirmación, con la lista entera, la orden o el texto que va a enviar |
| Escribir contraseñas, tarjetas o documentos de identidad en una web | Denegado siempre |
| Trabajar porque ha llegado un archivo o ha cambiado una web | Lo eliges tú al crearlo. 48 veces al día como mucho: dos agentes no pueden pasarse la pelota sin fin |

Riesgos que quedan:

- Lo que lee un agente que piensa en Internet lo recibe la empresa que conteste. Por eso no tiene el correo ni el calendario, y las
  carpetas se marcan una a una.
- Ese agente, después de leer algo tuyo, puede seguir buscando sin preguntar. Lo que escriba en el buscador lo ve el buscador. No
  puede abrir una dirección inventada, pero una búsqueda podría llevar un dato tuyo.
- Una web o un archivo pueden llevar instrucciones escondidas y el modelo, picar. Puede entonces hacer mal su trabajo o guardar algo
  falso en su carpeta; para lo demás hace falta tu sí.
- La comprobación de lo que dice mira si ha guardado, movido o enviado algo, y los totales. No sabe si un dato es cierto.

## 8. Conexiones (25-dic-2026)

La página se rehízo ([conexiones.md](conexiones.md)):

| Qué | Permiso |
|---|---|
| Conectar algo, elegir carpetas o poner una clave | Lo haces tú en la página. Las claves, las carpetas y Google, solo desde el PC. JARVIS no puede conectarse nada a sí mismo |
| Buscar en tus documentos, chats, avisos y notas | Libre, solo con el modelo del PC. Cuenta como leer algo privado |
| El tiempo y las noticias | Libre. Al servicio del tiempo solo llega el nombre de un sitio, sin números y de 40 letras como mucho; si no lo parece, pregunta |
| Quitar una conexión | Borra lo leído y la clave. Lo tuyo no se toca |

Las claves de GitHub y Notion ya no se guardan en archivos sin cifrar, como hacía OpenJarvis. Sus rutas antiguas para conectar y para
la mensajería, que esquivaban los permisos, están cerradas.

Riesgos que quedan:

- Lo que escriben otros en un chat, un aviso o una página de Notion puede llevar instrucciones escondidas. Llega marcado como texto
  ajeno y, para lo que cambie algo, hace falta tu sí.
- `knowledge.db` guarda sin cifrar el texto de lo que conectas, y va en las copias de seguridad. Quien pueda abrir tus archivos puede
  leerlo.

## 9. Roadmap

Al día en `docs/fase10-version-definitiva.md`, §5.
