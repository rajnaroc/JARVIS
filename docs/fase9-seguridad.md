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
- Tras leer un archivo o un correo, las búsquedas web piden permiso hasta reiniciar JARVIS; en «Agentes», mientras siga en
  esa conversación. Es más molesto, pero más seguro.
- Una tarea programada empieza de cero cada vez, pero ve la primera frase (200 caracteres como mucho) de lo que contestó la
  anterior. Si leyó correos o archivos, esa frase puede llevar algo de ellos, y ahí salir a Internet no pide permiso.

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

## 6. Roadmap

Al día en `docs/fase10-version-definitiva.md`, §5.
