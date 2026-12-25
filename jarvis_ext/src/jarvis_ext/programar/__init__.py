"""Programar con modelos gratis: webs, programas y juegos en tu carpeta de proyectos.

Quien escribe el código es OpenCode (https://opencode.ai, MIT), el agente para el que OpenJarvis ya trae conector. JARVIS lo
encierra y pone lo demás:

- trabajo.py    los programas que abre se cierran con JARVIS, aunque se cuelgue
- motor.py      OpenCode aislado: sin tus claves, sin tu configuración y sin salir a Internet por su cuenta
- reglas.py     decide cada lectura, escritura y orden con la ruta real del archivo
- salida.py     tapa las contraseñas en todo lo que sale hacia un modelo
- modelos.py    reparte las peticiones entre los modelos gratis de FreeLLMAPI y espera cuando se acaba el cupo
- vista.py      enseña la web del proyecto y la prueba en un navegador invisible
- encargos.py   plan, tu sí, trabajo, límites y deshacer
- rutas.py      lo que usa la página «Programar»
"""
