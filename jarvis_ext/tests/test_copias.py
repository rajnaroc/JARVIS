"""Copias de seguridad e inicio con Windows."""

from __future__ import annotations

import datetime as dt
import sqlite3
import subprocess
import zipfile
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis_ext import app, config, copias, inicio


def escribir(db: Path, valor: str) -> None:
    with closing(sqlite3.connect(db)) as c:
        c.execute("CREATE TABLE IF NOT EXISTS t (x TEXT)")
        c.execute("DELETE FROM t")
        c.execute("INSERT INTO t VALUES (?)", (valor,))
        c.commit()


def leer(db: Path) -> str:
    with closing(sqlite3.connect(db)) as c:
        return c.execute("SELECT x FROM t").fetchone()[0]


@pytest.fixture
def casa(tmp_path, monkeypatch) -> Path:
    """Datos de JARVIS y un repositorio de código de mentira."""
    repo, datos = tmp_path / "repo", tmp_path / "datos"
    (repo / "config").mkdir(parents=True)
    (repo / "config" / "jarvis.toml").write_text("# mi config", encoding="utf8")
    for orden in (["init", "-q"], ["add", "-A"], ["-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "uno"]):
        subprocess.run(["git", "-C", str(repo), *orden], check=True, capture_output=True)
    monkeypatch.setenv("JARVIS_HOME", str(repo))
    (datos / copias.CHATS).mkdir(parents=True)
    (datos / copias.CHATS / "000003.log").write_bytes(b"conversaciones")
    (datos / copias.CHATS / "LOCK").write_bytes(b"")
    (datos / "SOUL.md").write_text("Soy JARVIS", encoding="utf8")
    (datos / "conexiones.json").write_text("mis medios", encoding="utf8")
    for db in ("memory.db", "agents.db", "recordatorios.db", "dispositivos.db", "push.db", "approvals.db", "programar.db"):
        escribir(datos / db, "bueno")
    return datos


def test_copia_y_restaura(casa, tmp_path) -> None:
    destino = tmp_path / "copias"
    copia = copias.crear(destino, origen=casa)
    escribir(casa / "memory.db", "malo")
    escribir(casa / "dispositivos.db", "actual")
    escribir(casa / "push.db", "actual")
    escribir(casa / "programar.db", "actual")
    escribir(casa / "nueva.db", "sobra")
    (casa / "conexiones.json").write_text("otros", encoding="utf8")
    (casa / copias.CHATS / "000003.log").write_bytes(b"otra cosa")
    (casa / copias.CHATS / "000009.ldb").write_bytes(b"resto")
    previa = copias.restaurar(copia, destino, destino=casa)
    assert leer(casa / "memory.db") == "bueno"
    assert (casa / "conexiones.json").read_text(encoding="utf8") == "mis medios"  # si no, volvería lo leído sin saber de dónde
    # Una copia no devuelve el acceso a un móvil revocado, ni los avisos a uno que los había apagado.
    assert leer(casa / "dispositivos.db") == leer(casa / "push.db") == "actual"
    assert leer(casa / "programar.db") == "actual"  # va con lo que OpenCode guarda aparte
    assert (casa / copias.CHATS / "000003.log").read_bytes() == b"conversaciones"
    assert not (casa / copias.CHATS / "000009.ldb").exists() and not (casa / "nueva.db").exists()
    copias.restaurar(previa, destino, destino=casa)  # y se puede deshacer
    assert leer(casa / "memory.db") == "malo" and leer(casa / "nueva.db") == "sobra"


def test_restaura_en_un_ordenador_nuevo(casa, tmp_path) -> None:
    copia = copias.crear(tmp_path / "copias", origen=casa)
    assert copias.restaurar(copia, tmp_path / "copias", destino=tmp_path / "nuevo") is None
    assert leer(tmp_path / "nuevo" / "memory.db") == "bueno"


def test_lleva_el_codigo_y_no_los_accesos(casa, tmp_path) -> None:
    copia = copias.crear(tmp_path / "copias", origen=casa)
    dentro = copias.comprobar(copia)
    assert "config/jarvis.toml" in dentro and "jarvis.bundle" in dentro
    assert not [x for x in dentro if "dispositivos" in x or "push" in x or "approvals" in x or "programar" in x or x.endswith("LOCK")]
    assert any("recordatorios.db" in x for x in dentro)
    with zipfile.ZipFile(copia) as z:
        z.extract("jarvis.bundle", tmp_path)
    subprocess.run(["git", "clone", "-q", str(tmp_path / "jarvis.bundle"), str(tmp_path / "clon")], check=True, capture_output=True)
    assert (tmp_path / "clon" / "config" / "jarvis.toml").read_text(encoding="utf8") == "# mi config"


def test_copia_con_la_base_en_uso(casa, tmp_path) -> None:
    """Lo último escrito puede estar solo en el -wal."""
    with closing(sqlite3.connect(casa / "memory.db")) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("UPDATE t SET x='reciente'")
        c.commit()
        copia = copias.crear(tmp_path / "copias", origen=casa)
    copias.restaurar(copia, tmp_path / "copias", destino=tmp_path / "nuevo")
    assert leer(tmp_path / "nuevo" / "memory.db") == "reciente"


def test_copia_danada_no_toca_nada(casa, tmp_path) -> None:
    mala = tmp_path / "jarvis-20260101-000000.zip"
    mala.write_bytes(copias.crear(tmp_path / "copias", origen=casa).read_bytes()[:-400])
    for hacer in (lambda: copias.comprobar(mala), lambda: copias.restaurar(mala, tmp_path, destino=casa)):
        with pytest.raises(copias.ErrorCopia):
            hacer()
    assert leer(casa / "memory.db") == "bueno"


def test_zip_que_se_sale_de_su_carpeta(casa, tmp_path) -> None:
    malo = tmp_path / "malo.zip"
    with zipfile.ZipFile(malo, "w") as z:
        z.writestr("../../fuera.txt", "x")
    with pytest.raises(copias.ErrorCopia):
        copias.restaurar(malo, tmp_path, destino=casa)


def test_guarda_solo_las_ultimas(casa, tmp_path) -> None:
    destino = tmp_path / "copias"
    destino.mkdir()
    for dia in range(1, 6):
        (destino / f"jarvis-202601{dia:02}-000000.zip").write_bytes(b"")
    (destino / "antes-de-restaurar-20260101-000000.zip").write_bytes(b"")
    (destino / "mis-fotos.zip").write_bytes(b"")
    nueva = copias.crear(destino, conservar=3, origen=casa)
    assert [p.name for p in copias.listar(destino)] == ["jarvis-20260104-000000.zip", "jarvis-20260105-000000.zip", nueva.name]
    assert len(list(destino.iterdir())) == 5  # lo demás no se toca, ni queda nada a medias


def test_cuando_toca(tmp_path) -> None:
    assert copias.toca(tmp_path, 24)
    (tmp_path / f"jarvis-{dt.datetime.now() - dt.timedelta(hours=25):%Y%m%d-%H%M%S}.zip").write_bytes(b"")
    assert copias.toca(tmp_path, 24)
    (tmp_path / f"jarvis-{dt.datetime.now() - dt.timedelta(hours=2):%Y%m%d-%H%M%S}.zip").write_bytes(b"")
    assert not copias.toca(tmp_path, 24)


def test_si_falla_avisa_y_sigue(casa, monkeypatch, caplog, tmp_path) -> None:
    monkeypatch.setattr(copias, "crear", lambda *a, **k: (_ for _ in ()).throw(OSError("disco lleno")))
    with caplog.at_level("WARNING", logger="jarvis_ext.copias"):
        copias.si_toca(config.CopiasConfig(carpeta=str(tmp_path / "x")))
    assert "disco lleno" in caplog.text


def test_no_restaura_con_jarvis_abierto(casa, monkeypatch) -> None:
    monkeypatch.setattr(app, "estado_servidor", lambda: "jarvis")
    assert "en marcha" in copias.en_uso(casa)
    monkeypatch.setattr(app, "estado_servidor", lambda: "parado")
    assert copias.en_uso(casa) is None
    with open(casa / "ventana" / "lockfile", "w"):
        assert "abierta" in copias.en_uso(casa)
    assert copias.en_uso(casa) is None


def test_restaurar_pide_un_si(casa, monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setattr(copias, "datos", lambda: casa)
    monkeypatch.setattr(app, "estado_servidor", lambda: "parado")
    cfg = config.CopiasConfig(carpeta=str(tmp_path / "copias"))
    copias.main(cfg, [])
    escribir(casa / "memory.db", "malo")
    monkeypatch.setattr("builtins.input", lambda _: "no")
    copias.main(cfg, ["restaurar"])
    assert leer(casa / "memory.db") == "malo"
    monkeypatch.setattr("builtins.input", lambda _: "SI")
    copias.main(cfg, ["restaurar"])
    assert leer(casa / "memory.db") == "bueno"


# --- inicio con Windows ------------------------------------------------------

def test_inicio_no_arranca_dos_veces(monkeypatch) -> None:
    monkeypatch.setattr(app, "estado_servidor", lambda: "jarvis")
    monkeypatch.setattr(app, "arrancar_servidor", lambda: pytest.fail("ya había uno"))
    inicio.servir()


def test_parar_solo_lo_nuestro(monkeypatch) -> None:
    import psutil

    parados = []
    monkeypatch.setattr(app, "estado_servidor", lambda: "jarvis")
    monkeypatch.setattr(inicio, "_proceso_servidor", lambda: 4242)
    monkeypatch.setattr(psutil, "wait_procs", lambda *a, **k: None)
    monkeypatch.setattr(psutil, "Process", lambda pid: SimpleNamespace(
        cmdline=lambda: ["otro.exe"], terminate=lambda: parados.append(pid)))
    with pytest.raises(inicio.ErrorInicio):
        inicio.parar()
    assert not parados
    monkeypatch.setattr(psutil, "Process", lambda pid: SimpleNamespace(
        cmdline=lambda: ["python.exe", "-m", "jarvis_ext.cli", "serve"], terminate=lambda: parados.append(pid)))
    assert inicio.parar() == "JARVIS parado" and parados == [4242]
    monkeypatch.setattr(app, "estado_servidor", lambda: "otro")
    assert "no está" in inicio.parar()


def test_config_de_copias(tmp_path) -> None:
    f = tmp_path / "jarvis.toml"
    f.write_text("[copias]\nconservar = 0\n", encoding="utf8")
    with pytest.raises(ValueError, match="copias"):
        config.cargar(f)
