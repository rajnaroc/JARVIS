# Fase 8: acceso desde el móvil

Hecha el 13-dic-2026. JARVIS se puede usar desde el móvil u otro ordenador por la red privada de Tailscale.

## 1. Cómo se usa

En el PC, con JARVIS abierto:

```powershell
jarvisx movil activar
```

1. Abre JARVIS en el PC, Ajustes, «Móvil y otros dispositivos», **Vincular un dispositivo**. Sale un código de 8 letras.
2. En el móvil, con Tailscale conectado, abre la dirección que aparece ahí y escribe el código.
3. Para tenerlo como aplicación: menú del navegador, «Añadir a pantalla de inicio».

| Orden | Qué hace |
|---|---|
| `jarvisx movil` | Si está abierto y qué dispositivos hay |
| `jarvisx movil activar` / `desactivar` | Lo abre a la red privada o lo cierra. Se conserva al reiniciar |
| `jarvisx movil vincular` | Código para un dispositivo nuevo, sin abrir la web |
| `jarvisx movil revocar ID` | Le quita el acceso (también en Ajustes) |

## 2. Cómo funciona

El servidor sigue escuchando solo en `127.0.0.1`. `tailscale serve` recibe lo que llega por la red privada y se lo pasa.
Todo, también los WebSocket, cruza antes una puerta propia (`remoto.py`):

| De dónde llega | Qué pasa |
|---|---|
| Este PC | Entra como siempre |
| Tailscale, dispositivo vinculado | Entra |
| Tailscale, sin vincular | Solo ve la página del código |
| Tailscale Funnel (Internet) | Rechazado siempre, aunque el dispositivo esté vinculado |
| La red de casa, u otro nombre de servidor | Rechazado |
| Otra página abierta en el navegador que intente dar órdenes | Rechazada, también en este PC |

OpenJarvis trae una clave única para todos, que el navegador guarda a la vista. No se usa: aquí cada dispositivo tiene
la suya, en una cookie que la página no puede leer, y se revoca por separado.

## 3. Seguridad

- El código solo se puede pedir en este PC, vale 5 minutos y una vez, y se anula tras 5 fallos.
- Estar en la red de Tailscale no basta: en ella puede haber equipos de otras personas.
- Códigos y claves se guardan solo como hash, en `~/.openjarvis/dispositivos.db`.
- Cada vinculación saca un aviso de Windows. Un dispositivo que no se usa en 60 días se borra solo.
- Un dispositivo vinculado puede hacer lo mismo que desde el PC, **incluido aprobar acciones**, pero no vincular ni
  revocar a otros. Si pierdes el móvil, revócalo.
- Cualquier programa que corra en este PC con tu usuario puede usar la API local. Una clave local no lo evitaría,
  porque ese programa también podría leerla.

## 4. Pruebas

| Prueba | Resultado |
|---|---|
| `pytest` en `jarvis_ext` | 225 pasan (antes, 185) |
| `vitest` en la web | 170 pasan (antes, 167) |
| Navegador en tamaño móvil, servidor y modelo reales, con un intermediario que imita a `tailscale serve`: vincular, código malo, chat, permiso y denegarlo, menú, revocar | Bien |
| Con `tailscale serve` de verdad, desde este PC: vincular, web, chat, WebSocket con y sin sesión, revocar; sin acceso por la red de casa | Bien |
| Con un móvil Android de verdad, por Tailscale: vincular y entrar | Bien |

La prueba con el intermediario descubrió un fallo que los tests no veían: `uvicorn` cambia la IP de origen por la del
móvil y la puerta lo rechazaba todo. Arreglado y con test.

## 5. Límites conocidos

- **Micrófono y recordatorios en el móvil**: los navegadores solo los permiten con HTTPS. Hay que activarlo en
  https://login.tailscale.com/admin/dns («Enable HTTPS») y repetir `jarvisx movil activar`, que pasa la dirección a `https`. Eso
  publica el nombre del PC en un registro público de certificados, no su contenido. La dirección cambia: las conversaciones
  que ese móvil tuviera guardadas se quedan en la vieja. Sin HTTPS, Tailscale ya cifra el tráfico entre los dos equipos.
- Las conversaciones se guardan en cada navegador: las del PC no salen en el móvil.
- El PC tiene que estar encendido y con JARVIS abierto. Los permisos caducan a los 180 s.
- Los recordatorios pueden salir en el móvil (`docs/fase7-automatizacion.md` §8). Los avisos al terminar una tarea, solo en
  Windows.

## 6. Roadmap

Al día en `docs/fase10-version-definitiva.md`, §5.
