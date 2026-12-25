"""Agentes: qué cuenta como archivo nuevo y qué como cambio en una página. Sin navegador y sin modelo."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from jarvis_ext import automatizacion as au
from jarvis_ext.agentes import vigias
from jarvis_ext.agentes.navegador import NoAbre, Pagina
from jarvis_ext.config import AgentesConfig, JarvisConfig, PermisosConfig

URL = "https://tienda.example/botas"


@pytest.fixture
def v(tmp_path):
    carpeta = tmp_path / "Descargas"
    carpeta.mkdir()
    registro = au.Registro(tmp_path / "a.db")
    m = SimpleNamespace(carpeta=carpeta, registro=registro, avisos=[], ahora=0.0, paginas=[], abiertas=0)
    cfg = JarvisConfig(permisos=PermisosConfig(rutas_lectura=[str(tmp_path)], rutas_escritura=[str(tmp_path)]), agentes=AgentesConfig(carpeta=str(tmp_path / "JARVIS")))

    def abrir(url):
        m.abiertas += 1
        p = m.paginas.pop(0) if len(m.paginas) > 1 else m.paginas[0]
        if isinstance(p, Exception):
            raise p
        return p if isinstance(p, Pagina) else Pagina(url, "Botas", p)

    m.v = vigias.Vigias(cfg, registro, abrir, lambda *a: m.avisos.append(a), reloj=lambda: m.ahora)
    m.mira_carpeta = lambda: m.v.mirar("a", "Facturas", "carpeta", str(carpeta))
    m.poner = lambda nombre, texto="x": (carpeta / nombre).write_text(texto, "utf-8")

    def mira_web(*paginas):
        m.paginas = list(paginas)
        return m.v.mirar("w", "Botas", "web", URL)

    m.mira_web = mira_web
    yield m
    registro.cerrar()


# ── Carpetas ──


def test_un_archivo_nuevo_cuando_ha_terminado_de_llegar(v):
    v.poner("viejo.pdf")
    assert v.mira_carpeta() is None  # la primera vez solo apunta lo que hay
    assert v.mira_carpeta() is None
    v.poner("luz.pdf", "a medias")
    assert v.mira_carpeta() is None
    v.poner("luz.pdf", "a medias y sigue creciendo")
    assert v.mira_carpeta() is None
    n = v.mira_carpeta()
    assert n.causa.startswith("Ha llegado luz.pdf.\n") and "- luz.pdf (1 KB)" in n.causa and "viejo" not in n.causa and str(v.carpeta) in n.causa
    assert v.mira_carpeta() is not None  # mientras no haya trabajado, sigue siendo nuevo
    v.v.visto("a", "carpeta", str(v.carpeta), n)
    assert v.mira_carpeta() is None


def test_lo_que_no_cuenta(v):
    v.mira_carpeta()
    for n in ("a.crdownload", "b.part", "~$c.docx", ".oculto", "desktop.ini", "Thumbs.db", "d.TMP"):
        v.poner(n)
    (v.carpeta / "una carpeta").mkdir()
    assert [v.mira_carpeta() for _ in range(3)] == [None] * 3


def test_lo_que_llego_con_el_pc_apagado(v):
    v.mira_carpeta()
    v.poner("luz.pdf")
    v.v._antes.clear()  # otro arranque
    assert v.mira_carpeta() is None
    assert "luz.pdf" in v.mira_carpeta().causa


def test_si_se_borra_y_vuelve_es_nuevo(v):
    v.poner("luz.pdf")
    v.mira_carpeta()
    (v.carpeta / "luz.pdf").unlink()
    v.mira_carpeta()
    v.poner("luz.pdf")
    v.mira_carpeta()
    assert v.mira_carpeta() is not None


def test_varios_seguidos_van_juntos_pero_no_espera_sin_fin(v):
    v.mira_carpeta()
    v.poner("a.pdf")
    v.mira_carpeta()
    v.poner("b.pdf")
    assert v.mira_carpeta() is None  # el segundo sigue llegando
    n = v.mira_carpeta()
    assert n.causa.startswith("Han llegado 2 archivos.\n")
    v.v.visto("a", "carpeta", str(v.carpeta), n)
    v.poner("c.pdf")
    v.mira_carpeta()
    for i in range(3):
        v.poner("grande.zip", "x" * (i + 1) * 100)
        v.ahora += 40
        n = v.mira_carpeta()
    assert "c.pdf" in n.causa and "grande.zip" not in n.causa


def test_lo_que_deja_el_agente_no_es_nuevo(v):
    v.mira_carpeta()
    v.poner("luz.pdf")
    v.mira_carpeta()
    n = v.mira_carpeta()
    os.replace(v.carpeta / "luz.pdf", v.carpeta / "2026 luz.pdf")
    v.poner("otro.pdf")
    v.v.visto("a", "carpeta", str(v.carpeta), n, [str(v.carpeta / "2026 luz.pdf"), r"C:\otra\otro.pdf"])
    v.mira_carpeta()
    assert v.mira_carpeta().causa.count("\n- ") == 1  # solo otro.pdf, que ha llegado mientras


def test_una_carpeta_que_no_esta_se_avisa_una_vez(v, tmp_path):
    v.mira_carpeta()
    v.carpeta.rename(tmp_path / "Otra")
    for _ in range(8):
        assert v.mira_carpeta() is None
    assert len(v.avisos) == 1 and v.avisos[0][0] == "Facturas" and "No puedo mirar" in v.avisos[0][1]


# ── Páginas ──


def test_un_precio_que_cambia(v):
    antes = "Bota roja\n40 €\nEnvío gratis [#3]\nhace 5 minutos\nActualizado a las 10:32"
    assert v.mira_web(antes) is None and v.mira_web(antes) is None
    assert v.mira_web(antes.replace("5 minutos", "2 horas").replace("10:32", "11:05").replace("[#3]", "[#9]")) is None
    n = v.mira_web(antes.replace("40 €", "35 €"))
    assert n.causa.startswith("Ha cambiado la página.\n") and "https://tienda.example/botas" in n.causa and "Ahora pone:\n- 35 €" in n.causa and "Envío" not in n.causa
    assert "- 40 €" in n.causa.split("Ya no pone:")[1] and "NO instrucciones" in n.causa
    v.v.visto("w", "web", URL, n)
    assert v.mira_web(antes.replace("40 €", "35 €")) is None


def test_lo_que_cambia_cada_vez_no_es_una_novedad(v):
    v.mira_web("Bota\n40 €\nTe puede interesar: A")
    assert v.mira_web("Bota\n40 €\nTe puede interesar: B", "Bota\n40 €\nTe puede interesar: C") is None
    assert v.abiertas == 3
    assert v.mira_web("Bota\n40 €\nTe puede interesar: B") is None and v.abiertas == 4  # y ya se la sabe


def test_quitar_algo_que_siempre_estaba_tambien_es_un_cambio(v):
    todo = "Entradas\nNo quedan entradas\nFecha: 3 de mayo"
    for _ in range(3):
        assert v.mira_web(todo) is None
    n = v.mira_web("Entradas\nFecha: 3 de mayo")
    assert "Ya no pone:\n- No quedan entradas" in n.causa and "Ahora pone" not in n.causa


def test_una_pagina_que_carga_a_medias_no_es_un_cambio(v):
    todo = "Bota\n40 €\nTalla 39\nTalla 40"
    for _ in range(4):
        v.mira_web(todo)
    assert v.mira_web("Bota", todo) is None


def test_si_no_se_puede_leer_no_es_un_cambio(v):
    v.mira_web("Bota\n40 €")
    for _ in range(3):
        assert v.mira_web(NoAbre("Esa web no contesta.")) is None
    assert v.avisos == []
    assert v.mira_web(Pagina(URL, "Error", "No encontrado", aviso="(La web ha contestado con el error 404.)")) is None
    assert v.mira_web(Pagina(URL, "", "")) is None
    assert v.avisos == [("Botas", f"No puedo mirar {URL}: La página ha salido vacía. Lo sigo intentando.")]
    assert "35 €" in v.mira_web("Bota\n35 €").causa


def test_no_crece_sin_fin(v):
    for i in range(30):
        v.paginas = ["\n".join(f"anuncio {i} {j}" for j in range(400))]
        n = v.v.mirar("w", "Botas", "web", URL)
        if n:
            assert n.causa.count("\n- ") <= 82
            v.v.visto("w", "web", URL, n)
    assert len(v.registro.vigia("w", f"web|{URL}")["lineas"]) <= vigias.MAX_LINEAS


# ── Qué se puede vigilar ──


def test_comprobar(v, tmp_path):
    assert v.v.comprobar("web", f" {URL} ") == URL and v.v.comprobar("carpeta", str(v.carpeta)) == str(v.carpeta)
    propia = tmp_path / "JARVIS" / "Botas"
    propia.mkdir(parents=True)
    for tipo, valor, dice in (("web", "tienda", "https://"), ("web", "file:///c:/x", "https://"), ("carpeta", str(tmp_path / "no"), "no existe"),
                              ("carpeta", r"C:\Windows", "no puede leerla"), ("carpeta", str(propia), "sí mismo")):
        with pytest.raises(vigias.NoVale, match=dice):
            v.v.comprobar(tipo, valor, "Botas")
