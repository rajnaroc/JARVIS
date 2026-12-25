"""Qué puede hacer cada agente: siempre menos que el chat, salvo guardar en su propia carpeta sin preguntar.

- Solo ve su carpeta y las que le has marcado. Mover tus archivos, ejecutar una orden o enviar algo a una web necesita tu sí.
- Contraseñas, tarjetas y documentos de identidad no los escribe en ninguna web, ni con permiso.
- El que piensa con modelos de Internet, después de leer algo tuyo solo abre direcciones que ya han salido en lo que ha leído: así una
  página no puede pedirle que abra «https://suya/?d=<lo que ha leído>». El del PC, además, te pregunta antes de volver a salir a Internet.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from jarvis_ext.agentes.herramientas import MAX_CAMBIOS, Puesto, cambios_de, campos_de, con_esquema
from jarvis_ext.config import JarvisConfig
from jarvis_ext.herramientas._base import entero
from jarvis_ext.permisos import ConfirmadorCola, Decision, Politica, Veredicto, dentro, resolver

AVISO_S = 20.0  # si en este rato no has contestado en la web, te avisa
_SI = Decision(Veredicto.PERMITIR)
_SOLO_TU = re.compile(
    r"(?i)contrase|passw|\bclave|\bpin\b|\bcv[vc]\b|tarjeta|card.?(?:num|no)|\biban\b|c[oó]digo de (?:verificaci|seguridad)|\b(?:dni|nif|nie|ssn)\b|pasaporte|passport"
    r"|seguridad social|cuenta bancaria|bank account")
_SOLO_TU_AUTO = ("cc-", "password", "one-time-code")
# Un botón así puede enviar, comprar o aceptar algo aunque no se haya escrito nada.
_SERIO = re.compile(
    r"(?i)\b(?:compra(?:r|lo)?|pag(?:a|ar|o)|(?:hacer|realizar) (?:el )?pedido|env[ií]a(?:r|me)?|publicar?|reservar?|suscr\w*|reg[ií]str\w*|crear? (?:una |mi |tu )?cuenta"
    r"|donar?|firmar?|votar?|borrar?|elimin\w*|contratar?|solicitar?|confirm\w*|buy|pay|place order|checkout|send|submit|publish|book now|subscribe|sign up|register"
    r"|donate|vote|delete)\b")


class PoliticaAgente(Politica):
    def __init__(self, cfg: JarvisConfig, puesto: Puesto) -> None:
        super().__init__(cfg)
        self.puesto, perfil = puesto, puesto.perfil
        propia = resolver(str(perfil.propia))
        self.guarda = dentro(propia, self.escritura)
        self.lectura = [*perfil.carpetas, propia]
        self.escritura = [c for c in self.lectura if dentro(c, self.escritura)]

    def decidir(self, nombre: str, args: dict[str, Any], *, leyo_privado: bool = False, webs: str | None = None) -> Decision:
        perfil = self.puesto.perfil
        if nombre == "guardar_documento":  # el nombre no puede llevar carpeta: documentos.py
            return _SI if self.guarda else Decision(Veredicto.DENEGAR, f"{perfil.propia} no está en rutas_escritura de jarvis.toml")
        if nombre == "leer_documento":
            return self._mias({"ruta": perfil.completar(args.get("ruta"))}, "ruta")
        if nombre in ("listar_carpeta", "buscar_archivos"):
            return self._mias(args, "ruta" if nombre == "listar_carpeta" else "carpeta")
        if nombre == "ordenar_archivos":
            return self._ordenar(args)
        if nombre == "buscar_web":
            return self._salir(leyo_privado)
        if nombre == "abrir_web":
            return self._abrir(con_esquema(args.get("url")), leyo_privado, webs)
        if nombre == "pulsar_web":
            return self._pulsar(entero(args.get("numero"), 0, 0, 9999), leyo_privado, webs)
        if nombre == "escribir_web":
            return self._escribir(args, leyo_privado)
        if nombre == "repartir":  # no hace nada por sí misma: cada cosa que haga un ayudante pasa por aquí
            return _SI
        d = super().decidir(nombre, args, leyo_privado=leyo_privado, webs=webs)
        if nombre == "powershell" and d.veredicto is Veredicto.CONFIRMAR and perfil.de_internet:
            return Decision(d.veredicto, "ejecuta una orden en el equipo, y lo que conteste lo verá un modelo de Internet")
        return d

    def _mias(self, args: dict[str, Any], clave: str) -> Decision:
        d = self._rutas(args, (clave,), self.lectura, Veredicto.PERMITIR)
        if d.veredicto is Veredicto.DENEGAR and "fuera de las rutas autorizadas" in d.motivo:
            return Decision(d.veredicto, f"{args.get(clave)} no está en su carpeta ni en las que le has marcado a este agente")
        return d

    def _ordenar(self, args: dict[str, Any]) -> Decision:
        cambios = cambios_de(args.get("cambios"), self.puesto.perfil)[:MAX_CAMBIOS + 1]
        propia = resolver(str(self.puesto.perfil.propia))
        suyos = bool(cambios)
        for de, a in cambios:
            d = self._rutas({"origen": de, "destino": a}, ("origen", "destino"), self.escritura, Veredicto.CONFIRMAR, escribir=True)
            if d.veredicto is Veredicto.DENEGAR:
                return d
            suyos = suyos and all(dentro(resolver(x), [propia]) for x in (de, a))
        return _SI if suyos else Decision(Veredicto.CONFIRMAR, "mueve archivos tuyos")

    # ── Internet ──

    def _salir(self, leyo_privado: bool) -> Decision:
        if leyo_privado and not self.puesto.perfil.de_internet:
            return Decision(Veredicto.CONFIRMAR, "sale a Internet después de leer datos privados")
        return _SI

    def _abrir(self, url: str, leyo_privado: bool, webs: str | None) -> Decision:
        if self.puesto.vista(url):
            return self._salir(leyo_privado)
        if self.puesto.perfil.de_internet:
            return _SI if not leyo_privado else Decision(
                Veredicto.DENEGAR, "después de leer archivos del usuario solo se abren direcciones que hayan salido en una búsqueda, en una página o en su encargo",
                corregible=True, como="Búscala con buscar_web y abre la que salga.")
        if leyo_privado or webs is not None:
            return Decision(Veredicto.CONFIRMAR, "sale a Internet después de leer datos privados" if leyo_privado else "abre una dirección que no salía en las páginas leídas")
        return _SI

    def _pulsar(self, numero: int, leyo_privado: bool, webs: str | None) -> Decision:
        e = (self.puesto.pagina.elemento(numero) if self.puesto.pagina else None) or {}
        if e.get("tipo") == "enlace":
            return self._abrir(str(e["url"]), leyo_privado, webs)
        if e.get("tipo") == "boton":
            if self.puesto.sin_enviar:
                return Decision(Veredicto.CONFIRMAR, "envía a una web lo que ha escrito")
            if _SERIO.search(str(e.get("nombre") or "")):
                return Decision(Veredicto.CONFIRMAR, "ese botón puede enviar, comprar o aceptar algo")
        return self._salir(leyo_privado)

    def _escribir(self, args: dict[str, Any], leyo_privado: bool) -> Decision:
        pagina, campos = self.puesto.pagina, campos_de(args.get("campos"))
        suyos = [(pagina.elemento(n) if pagina else None) or {} for n, _ in campos]
        for e in suyos:
            suyo_solo = any(x in str(e.get("auto") or "") for x in _SOLO_TU_AUTO) or (not e.get("busca") and _SOLO_TU.search(str(e.get("nombre") or "")))
            if e.get("clase") == "password" or suyo_solo:  # «Palabra clave» en un buscador no es una contraseña
                return Decision(Veredicto.DENEGAR, f"en «{e.get('nombre')}» solo puedes escribir tú: contraseñas, tarjetas y documentos de identidad no los pone un agente")
        boton = (pagina.elemento(entero(args.get("pulsar"), 0, 0, 9999)) if pagina else None) or {}
        # Buscar en una web o elegir en una lista no manda nada tuyo; lo demás, sí.
        inocente = all(e.get("busca") or e.get("clase") == "elegir" or not e for e in suyos) and not self.puesto.sin_enviar and not _SERIO.search(str(boton.get("nombre") or ""))
        if inocente and not leyo_privado:
            return _SI
        donde = urlsplit(pagina.url).hostname if pagina else "una web"
        return Decision(Veredicto.CONFIRMAR, f"escribe en {donde}" + (" después de leer archivos tuyos" if leyo_privado else ""))


class ConfirmadorAgente:
    """Pregunta con calma: el agente trabaja solo y puedes tardar en verlo. Lo que se espera no gasta su tiempo."""

    def __init__(self, cola: ConfirmadorCola, puesto: Puesto, avisar: Callable[[str, str], None], espera_s: float) -> None:
        self._cola, self._puesto, self._avisar, self._espera_s = cola, puesto, avisar, espera_s

    def confirmar(self, herramienta: str, args: dict[str, Any], motivo: str) -> bool:
        perfil, testigo, trabajo = self._puesto.perfil, self._puesto.testigo, self._puesto.trabajo
        if trabajo.sin_respuesta:
            return False
        texto = self._puesto.contar(herramienta, args)
        aviso = threading.Timer(AVISO_S, self._avisar, (perfil.nombre, f"Necesito tu permiso para seguir: {texto.split(chr(10), 1)[0][:150]}"))
        aviso.daemon = True
        aviso.start()
        antes, testigo.actividad = testigo.actividad, "Espero tu permiso"
        empieza = time.monotonic()
        try:
            with testigo.sin_contar():
                si = self._cola.confirmar(herramienta, args, motivo, texto=f"{perfil.nombre}: {texto}", agente=perfil.id)
            trabajo.sin_respuesta = not si and time.monotonic() - empieza >= self._espera_s
            return si
        finally:
            aviso.cancel()
            testigo.actividad = antes
