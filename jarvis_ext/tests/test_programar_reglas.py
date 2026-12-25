"""Programar: qué puede tocar el agente y qué contraseñas no salen hacia los modelos."""

from __future__ import annotations

import json
import subprocess
import sys
import time

import pytest

from jarvis_ext import blindaje
from jarvis_ext.config import raiz
from jarvis_ext.permisos import RutaNoValida, Veredicto, describir
from jarvis_ext.programar import motor, reglas, salida
from jarvis_ext.programar.trabajo import Trabajo


@pytest.fixture(autouse=True)
def nombres_de_secretos():
    blindaje.instalar([])


@pytest.fixture
def proyecto(tmp_path):
    p = (tmp_path / "tienda").resolve()
    (p / ".git" / "hooks").mkdir(parents=True)
    (p / "src").mkdir()
    (p / "src" / "app.js").write_text("hola", "utf-8")
    (p / ".env").write_text("STRIPE_KEY=clave-de-pago-123\nNOMBRE=tienda\n", "utf-8")
    fuera = tmp_path / "otra"
    fuera.mkdir()
    (fuera / "x.txt").write_text("ajeno", "utf-8")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(p / "enlace"), str(fuera)], capture_output=True, check=True)
    return p


def que(proyecto, herramienta, **args):
    return reglas.decidir(proyecto, herramienta, args).veredicto


@pytest.mark.parametrize("ruta", ["src/app.js", "src\\nuevo\\b.ts", "./index.html", "src/../index.html", ".env.example", ".gitignore",
                                  ".github/workflows/web.yml"])
def test_dentro_del_proyecto_se_escribe(proyecto, ruta):
    assert que(proyecto, "write", path=ruta) is Veredicto.PERMITIR
    assert que(proyecto, "edit", path=str(proyecto / ruta)) is Veredicto.PERMITIR


@pytest.mark.parametrize("ruta", [
    "../otra/x.txt", "enlace/x.txt", "ENLACE/nuevo.txt", "src/../enlace/x.txt", "C:\\Windows\\x.txt", "/c/Users/x", "C:x.txt", "\\\\pc\\c\\x",
    ".git/hooks/pre-commit", ".GIT/config", "GIT~1/hooks/pre-commit", ".git./config", ".git /config", ".husky/a", "sub/.vscode/tasks.json",
    ".claude/settings.json", ".opencode/x.json", ".env", ".ENV", ".env::$DATA", ".env ", ".env.", ".env.local", "claves.txt", "nul", "src/con.js",
    "", None, 7, "a\0b"])
def test_lo_que_no_se_escribe(proyecto, ruta):
    assert que(proyecto, "write", path=ruta) is Veredicto.DENEGAR


@pytest.mark.parametrize("args, bien", [
    ({"path": "src/app.js"}, True), ({"path": "."}, True), ({}, True), ({"path": ".git/HEAD"}, True), ({"path": ".env.example"}, True),
    ({"path": ".env"}, False), ({"path": ".ENV"}, False), ({"path": "enlace/x.txt"}, False), ({"path": "enlace"}, False), ({"path": ".."}, False)])
@pytest.mark.parametrize("herramienta", ["read", "grep", "glob"])
def test_leer(proyecto, herramienta, args, bien):
    assert (que(proyecto, herramienta, **args) is Veredicto.PERMITIR) is bien


@pytest.mark.parametrize("orden", [
    "npm install", "npm run build && npm test", "python app.py", "node --check a.js", "git status", "git commit -m 'x'", "rm -rf dist",
    "npm install firebase", "mkdir -p src/a", "rm src/a.js", "npx vite build", "node s.js & sleep 1; curl localhost:3000; kill $!",
    "node s.js & P=$!; kill -9 $P", "kill %1", "npm run skill", "node killer.js 1234"])
def test_las_ordenes_se_preguntan(proyecto, orden):
    d = reglas.decidir(proyecto, "shell", {"command": orden})
    assert d.veredicto is Veredicto.CONFIRMAR, d.motivo


@pytest.mark.parametrize("orden", [
    "git push", "git push --force origin main", "git -C . push", "npm publish", "npx vercel --prod", "vercel", "npx -y surge", "firebase deploy",
    "gh repo create x --public", "git reset --hard HEAD~3", "git clean -fdx", "git config --global user.name x", "rm -rf /", "rm -rf /*",
    "rm -rf /c", "rm -rf /c/*", "rm -rf /c/Users/Usuario", "rm -rf ~", "rm -rf $HOME", "rm -rf ../otra", "mv ../otra/x .", "rm -rf src/../../otra",
    "ssh yo@servidor", "taskkill /IM node.exe /F", "taskkill //PID 24672 //F", "cmd /c taskkill /f /im python.exe", "npx kill-port 3000", "pkill node",
    "powershell -Command \"Stop-Process -Name node\"", "powershell -c \"Get-Process node | kill\"", "kill 24672", "kill -9 24672", "sleep 1 && kill -W 5",
    "netstat -ano | grep 3000 | awk '{print $5}' | xargs kill -9", "wmic process where name='node.exe' delete", "jarvisx aprobar 12", "curl -X POST http://127.0.0.1:8000/v1/approvals/1/approve", "format c:", "", "   "])
def test_ordenes_que_ni_se_preguntan(proyecto, orden):
    assert que(proyecto, "shell", command=orden) is Veredicto.DENEGAR


def test_una_orden_no_se_ejecuta_fuera_del_proyecto(proyecto):
    assert que(proyecto, "shell", command="npm install", workdir="src") is Veredicto.CONFIRMAR
    assert que(proyecto, "shell", command="npm install", workdir="../otra") is Veredicto.DENEGAR
    assert que(proyecto, "shell", command="npm install", workdir="enlace") is Veredicto.DENEGAR


def test_internet_se_pregunta_y_lo_desconocido_no_pasa(proyecto):
    assert que(proyecto, "webfetch", url="https://developer.mozilla.org/es/") is Veredicto.CONFIRMAR
    assert que(proyecto, "webfetch", url="file:///C:/Windows/win.ini") is Veredicto.DENEGAR
    for herramienta in ("opencode_worktree_remove", "execute", "subagent", "patch", ""):
        assert que(proyecto, herramienta, path="src/app.js", directory=".") is Veredicto.DENEGAR


def test_la_ruta_real_es_la_del_archivo(proyecto):
    assert reglas.ruta_real(proyecto, "SRC/App.js") == proyecto / "src" / "app.js"
    with pytest.raises(RutaNoValida, match="fuera"):
        reglas.ruta_real(proyecto, "enlace/x.txt")


# ── Contraseñas ──────────────────────────────────────────────────────────────


def test_valores_de_un_archivo_de_claves():
    env = ("# comentario=no\nexport API_TOKEN='abc def-ghi' # nota\nDB_PASSWORD=tiendas\nNOMBRE=tienda\nPUERTO=3000\nDEBUG=true\nPIN=1234\n"
           "WEB=http://localhost:3000\nID=a1b2c3d4e5f6\nTITULO=Mi tienda de discos 2026\n")
    assert salida.valores(env) == {"abc def-ghi", "tiendas", "a1b2c3d4e5f6"}
    assert salida.valores(json.dumps({"client_secret": "shhh-shhh", "nombre": "tienda", "lista": [{"token": "tttttt"}]})) == {"shhh-shhh", "tttttt"}
    assert salida.valores("hunter2-hunter2\nbanco: 99-secretos-99\n") == {"hunter2-hunter2", "99-secretos-99"}


def test_nada_de_lo_que_sale_lleva_las_claves(proyecto):
    (proyecto / "claves.txt").write_text('con "comillas" y ñ 12345678901234567890\n', "utf-8")
    t = salida.Tapador(proyecto)
    cuerpo = {"model": "x", "stream": True, "n": 3, "messages": [
        {"role": "system", "content": "Trabajas en la tienda"},
        {"role": "assistant", "tool_calls": [{"function": {"arguments": json.dumps({"content": "const k = 'clave-de-pago-123'"})}}]},
        {"role": "tool", "content": [{"type": "text", "text": "STRIPE_KEY=clave-de-pago-123"}]}]}
    limpio = t.limpiar(cuerpo)
    assert "clave-de-pago" not in json.dumps(limpio) and json.dumps(limpio).count(salida.TAPADO) == 2
    assert limpio["messages"][0]["content"] == "Trabajas en la tienda" and limpio["stream"] is True and limpio["n"] == 3
    assert cuerpo["messages"][2]["content"][0]["text"].endswith("123")  # el original no se toca


def test_una_busqueda_no_ensena_los_archivos_de_claves(proyecto):
    texto = (f"Found 3 matches\n{proyecto}\\.env:\n  Line 1: OTRA=corta\n  Line 2: x\n\n{proyecto}\\src\\app.js:\n  Line 1: hola\n")
    limpio = salida.Tapador(proyecto).limpiar(texto)
    assert "OTRA" not in limpio and "Line 2: [oculto]" in limpio and "Line 1: hola" in limpio and ".env:" in limpio


@pytest.mark.parametrize("clave", [
    "sk-proj-abcdefghijklmnopqrstuvwx", "AKIAABCDEFGHIJKLMNOP", "ghp_abcdefghijklmnopqrstuvwxyz0123456789", "AIzaSyA1234567890abcdefghijklmnopqrstu",
    "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----", "xoxb-123456789012-abcdef"])
def test_claves_con_forma_conocida(proyecto, clave):
    assert salida.Tapador(proyecto).limpiar(f"antes {clave} después") == f"antes {salida.TAPADO} después"


def test_no_estropea_codigo_normal(proyecto):
    codigo = ('<input type="password" name="password" placeholder="Contraseña">\nconst password = "demo1234";\nfetch("https://api.example.com/v1")\n'
              'mongodb://localhost:27017/tienda\nskills-de-la-tienda-en-linea-para-todos')
    t = salida.Tapador(proyecto)
    assert t.limpiar(codigo) == codigo
    assert t.limpiar("postgres://pepe:muysecreta@db.example.com/x") == f"postgres://pepe:{salida.TAPADO}@db.example.com/x"


def test_ve_un_archivo_de_claves_nuevo(proyecto):
    t = salida.Tapador(proyecto, descanso=0)
    assert t.limpiar("TOKEN: nuevo-token-9") == "TOKEN: nuevo-token-9"
    (proyecto / "src" / ".env.local").write_text("TOKEN=nuevo-token-9", "utf-8")
    assert t.limpiar("TOKEN: nuevo-token-9") == f"TOKEN: {salida.TAPADO}"


def test_la_busqueda_de_claves_tiene_un_plazo(tmp_path):
    for i in range(60):
        (tmp_path / f"d{i}").mkdir()
    (tmp_path / ".env").write_text("A=1", "utf-8")
    assert salida.buscar_secretos(tmp_path, plazo_s=0) == []
    assert salida.buscar_secretos(tmp_path) == [tmp_path / ".env"]
    (tmp_path / "node_modules" / "x").mkdir(parents=True)
    (tmp_path / "node_modules" / "x" / ".env").write_text("A=1", "utf-8")
    assert len(salida.buscar_secretos(tmp_path)) == 1


# ── Procesos ─────────────────────────────────────────────────────────────────


def test_el_permiso_dice_en_que_carpeta(proyecto):
    for donde, sale in ((None, ""), ("", ""), (".", ""), ("src", "src"), ("src/../src", "src"), (str(proyecto / "src"), "src"), (str(proyecto), "")):
        assert reglas.subcarpeta(proyecto, donde) == sale
    assert describir("programar_orden", {"proyecto": "tienda", "carpeta": "src", "orden": "npm test"}) == "en «tienda/src», ejecutar: npm test"
    assert describir("programar_orden", {"proyecto": "tienda", "carpeta": "", "orden": "npm test"}) == "en «tienda», ejecutar: npm test"


def test_el_instalador_baja_la_version_que_se_usa():
    texto = (raiz() / "scripts" / "instalar.ps1").read_text("utf-8-sig")
    assert f"$OPENCODE = '{motor.VERSION}'" in texto


def test_sus_programas_no_ven_claves_y_las_tildes_llegan_bien(monkeypatch):
    monkeypatch.setenv("OTRA_API_KEY", "clave-de-otro-programa")
    sale = subprocess.run([sys.executable, "-c", "import os; print('añadir', 'OTRA_API_KEY' in os.environ)"],
                          env=motor.entorno_limpio(), capture_output=True, check=True).stdout
    assert sale.decode("utf-8").split() == ["añadir", "False"]


def test_al_cerrar_el_trabajo_se_cierran_los_hijos_y_los_nietos():
    import psutil

    t = Trabajo()
    p = t.lanzar(["cmd", "/c", "ping -n 60 127.0.0.1"], stdout=subprocess.DEVNULL)
    limite = time.monotonic() + 10
    while time.monotonic() < limite:
        nietos = psutil.Process(p.pid).children(recursive=True)
        if any("ping" in x.name().lower() for x in nietos):
            break
        time.sleep(0.05)
    else:
        pytest.fail("ping no ha arrancado")
    assert psutil.Process(p.pid).nice() == psutil.BELOW_NORMAL_PRIORITY_CLASS
    t.cerrar()
    t.cerrar()  # otra vez no hace nada
    psutil.wait_procs(nietos, timeout=5)
    assert p.wait(5) == 1 and not any(x.is_running() for x in nietos)
