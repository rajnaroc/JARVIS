"""Programar: enseñar la web de un proyecto y probarla en un navegador invisible."""

from __future__ import annotations

import http.server
import json
import subprocess
import threading

import httpx
import pytest

from jarvis_ext import blindaje
from jarvis_ext.programar import encargos, vista

TIENDA = """<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Tienda de té</title>
<link rel="stylesheet" href="estilo.css"><h1>Té</h1><label>Buscar <input id="buscar"></label><button id="mas">Añadir</button><p id="n">0</p>
<ul id="lista"></ul><select id="orden"><option value="a">A<option value="b">B</select><p id="tecla"></p><script type="module" src="app.js"></script></html>"""
APP = """const $ = (x) => document.getElementById(x); let n = Number(localStorage.getItem('n')); $('n').textContent = n;
$('mas').onclick = () => { $('n').textContent = ++n; localStorage.setItem('n', n); };
$('buscar').oninput = (e) => { $('lista').innerHTML = '<li>' + e.target.value + '</li>'; };
$('orden').onchange = (e) => { $('lista').innerHTML = '<li>orden ' + e.target.value + '</li>'; };
addEventListener('keydown', (e) => { $('tecla').textContent = 'tecla ' + e.key; });"""


@pytest.fixture(autouse=True)
def nombres_de_secretos():
    blindaje.instalar([])


@pytest.fixture
def web(tmp_path):
    p = (tmp_path / "te").resolve()
    p.mkdir()
    for nombre, texto in {"index.html": TIENDA, "app.js": APP, "estilo.css": "h1 { color: green }", ".env": "A=secreto-123", "claves.txt": "x"}.items():
        (p / nombre).write_text(texto, "utf-8")
    return p


@pytest.fixture
def escaparates():
    e = vista.Escaparates()
    yield e
    e.cerrar()


def test_se_ve_la_web_pero_no_lo_privado(web, escaparates):
    fuera = web.parent / "fuera"
    fuera.mkdir()
    (fuera / "x.html").write_text("ajeno", "utf-8")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(web / "enlace"), str(fuera)], capture_output=True, check=True)
    (web / "sub").mkdir()
    base = escaparates.direccion(web)
    r = httpx.get(base)
    assert r.status_code == 200 and "Tienda de té" in r.text and r.headers["content-type"] == "text/html; charset=utf-8"
    assert httpx.get(base + "app.js?v=2").headers["content-type"].startswith("text/javascript")
    # Una página no puede hablar con los programas de este PC, que van por http:
    assert "connect-src 'self' https:" in r.headers["content-security-policy"] and "no-store" in r.headers["cache-control"]
    for ruta in (".env", ".ENV", "%2eenv", ".env::$DATA", "claves.txt", "enlace/x.html", "../fuera/x.html", "..%2ffuera%2fx.html", "sub/", "nada.html"):
        assert httpx.get(base + ruta).status_code == 404, ruta
    assert httpx.get(base, headers={"Host": "malo.example"}).status_code == 403
    assert escaparates.direccion(web) == base  # el mismo


def test_la_web_conserva_su_puerto_y_no_pisa_a_otro(web, escaparates):
    base = escaparates.direccion(web)
    otros = vista.Escaparates()
    try:
        assert otros.direccion(web) != base  # el puerto está cogido: usa otro
    finally:
        otros.cerrar()
    escaparates.cerrar()
    assert escaparates.direccion(web) == base


def test_que_pagina_se_abre(tmp_path, escaparates):
    p = tmp_path.resolve()
    assert vista.portada(p) is None
    with pytest.raises(vista.SinWeb, match="index.html"):
        escaparates.direccion(p)
    (p / "juego.html").write_text("x", "utf-8")
    assert vista.portada(p) == p / "juego.html"
    (p / "public").mkdir()
    (p / "public" / "index.html").write_text("x", "utf-8")
    assert vista.portada(p) == p / "public" / "index.html"
    (p / "index.html").write_text("<script src=/src/main.jsx>", "utf-8")
    assert vista.portada(p) == p / "index.html"
    (p / "package.json").write_text(json.dumps({"scripts": {"build": "vite build"}}), "utf-8")
    assert vista.portada(p) is None  # hay que compilarla
    (p / "dist" / "assets").mkdir(parents=True)
    (p / "dist" / "index.html").write_text("compilada", "utf-8")
    (p / "dist" / "assets" / "a.js").write_text("1", "utf-8")
    base = escaparates.direccion(p)
    assert httpx.get(base).text == "compilada" and httpx.get(base + "assets/a.js").text == "1"
    with pytest.raises(vista.SinWeb, match="No existe"):
        escaparates.direccion(p, "otra.html")
    with pytest.raises(vista.SinWeb, match="fuera"):
        escaparates.direccion(p, "../x.html")


def test_los_puertos_de_jarvis_se_le_dicen_al_modelo():
    for puerto in vista.PUERTOS_AJENOS:
        assert str(puerto) in encargos.SISTEMA_HACE
        with pytest.raises(vista.SinWeb, match="es de JARVIS"):
            vista.puerto_local(f"http://localhost:{puerto}/")


@pytest.mark.parametrize("url", ["https://example.com", "http://example.com", "http://192.168.1.1/", "http://127.0.0.1:8000/v1/approvals", "file:///C:/x",
                                 "http://localhost:11434", "http://127.0.0.1:31415/v1", "http://127.0.0.1:99999/"])
def test_solo_se_prueban_paginas_del_proyecto(url):
    with pytest.raises(vista.SinWeb, match="del proyecto|es de JARVIS"):
        vista.probar(url)


def test_una_web_que_funciona(web, escaparates):
    r = vista.probar(escaparates.direccion(web), [
        {"accion": "clic", "donde": "#mas"}, {"accion": "clic", "donde": "Añadir"}, {"accion": "ver", "donde": "#n"},
        {"accion": "escribe", "donde": "#buscar", "texto": "verde «ñ»"}, {"accion": "tecla", "texto": "ArrowLeft"}, {"accion": "espera", "texto": "50"}])
    assert r.bien, r.texto
    assert "«Tienda de té»" in r.texto and "JavaScript: ninguno" in r.texto and "cargar: ninguno" in r.texto and "cabe bien" in r.texto
    assert "3. ver «#n»: «2»" in r.texto and "verde «ñ»" in r.texto.split("Texto que se ve")[1] and "tecla ArrowLeft" in r.texto
    assert r.captura[8:12] == b"WEBP" and len(r.captura) > 1000
    r = vista.probar(escaparates.direccion(web), [{"accion": "clic", "donde": "#mas"}, {"accion": "recargar"}, {"accion": "ver", "donde": "#n"}])
    assert r.bien and "2. recarga: hecho" in r.texto and "3. ver «#n»: «1»" in r.texto, r.texto  # lo guardado sigue ahí
    (web / "index.html").write_text("<title>x</title><p>Sin adaptar al móvil", "utf-8")
    r = vista.probar(escaparates.direccion(web))
    assert not r.bien and "se vería diminuta" in r.texto


def test_una_web_con_fallos_y_sin_salida(web, escaparates):
    """Lo que está mal se dice, y la página no llega ni a Internet ni a los programas de este PC."""
    llegan = []

    class Ajeno(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            llegan.append(self.path)
            self.send_response(200)
            self.end_headers()

        log_message = lambda *a: None  # noqa: E731

    ajeno = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Ajeno)
    threading.Thread(target=ajeno.serve_forever, daemon=True).start()
    try:
        (web / "index.html").write_text(f"""<!doctype html><title>Mal</title><meta name="viewport" content="width=device-width"><script src="https://cdn.example.com/x.js"></script><img src="falta.png">
            <img src="http://127.0.0.1:{ajeno.server_address[1]}/espia"><div class="ancha" style="width:900px">Hola</div><button id="b" disabled>No</button>
            <script>alert('hola'); console.error('ay'); noExiste();</script>""", "utf-8")
        r = vista.probar(escaparates.direccion(web), [{"accion": "clic", "donde": "#nada"}, {"accion": "clic", "donde": "#b"}, {"accion": "baila", "donde": "#b"}])
    finally:
        ajeno.shutdown()
    assert not r.bien and not llegan
    for trozo in ("noExiste is not defined", "console.error: ay", "cdn.example.com/x.js (está en Internet", "falta.png (error 404)", "div.ancha", "alert: «hola»",
                  "NO SE ENCUENTRA", "DESACTIVADO", "baila: acción desconocida"):
        assert trozo in r.texto, (trozo, r.texto)


def test_servidor_parado_y_bucle_sin_fin(web, escaparates, monkeypatch):
    with pytest.raises(vista.SinWeb, match="en marcha su servidor"):
        vista.probar("http://localhost:5999/")
    monkeypatch.setattr(vista, "MAX_S", 4.0)
    (web / "index.html").write_text("<p>x</p><script>while (true) {}</script>", "utf-8")
    with pytest.raises(vista.SinWeb, match="bucle"):
        vista.probar(escaparates.direccion(web))
