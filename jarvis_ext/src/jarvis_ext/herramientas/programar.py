"""Encargar algo de programación desde el chat. Lo hace programar/encargos.py; aquí solo se prepara el plan."""

from __future__ import annotations

from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta


class Programar(Herramienta):
    tool_id = "programar"
    descripcion = (
        "Encarga hacer o cambiar una web, una aplicación, un juego o un programa en la carpeta de un proyecto del usuario. Primero sale un "
        "plan, que el usuario aprueba en la página «Programar»; hasta entonces no se cambia nada. Úsala cuando te pida desarrollar algo o "
        "cambiar el código de un proyecto: no escribas tú los archivos.")
    parametros = {
        "proyecto": {"type": "string", "description": "Nombre de la carpeta del proyecto. Para algo nuevo, un nombre corto que lo describa."},
        "pedido": {"type": "string", "description": "Todo lo que ha pedido el usuario, con sus palabras y sus detalles."},
    }
    obligatorios = ("proyecto", "pedido")
    confirmar = True

    def hacer(self, proyecto: str, pedido: str) -> str:
        from jarvis_ext.programar import encargos

        taller = encargos.actual()
        if taller is None:
            raise ErrorHerramienta("Aquí no se puede programar: hay que pedirlo en la ventana de JARVIS, con [programar] activo en jarvis.toml.")
        nombre = str(proyecto).strip()
        try:
            e = taller.nuevo(nombre, str(pedido), crear=not (taller.raiz / nombre).is_dir())
        except encargos.ErrorProgramar as exc:
            raise ErrorHerramienta(f"No se ha empezado nada: {exc}") from None
        return (f"Se está preparando el plan para «{e.proyecto}». Todavía no se ha cambiado nada. Dile al usuario que lo tiene en "
                f"[Programar](/programar?encargo={e.id}) y que tiene que aprobarlo ahí.")


HERRAMIENTAS = (Programar,)
