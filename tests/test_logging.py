"""Tests für Logging-Einrichtung und die Ausgabe von run-forever.sh."""

import logging
import logging.handlers
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from companion import cli
from companion.core.logging_setup import setup_logging

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _restore_root_logger():
    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    yield
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    for handler in saved_handlers:
        root.addHandler(handler)
    root.setLevel(saved_level)


def _stream_handlers():
    return [h for h in logging.getLogger().handlers if type(h) is logging.StreamHandler]


def test_stdout_off_logs_only_to_file(tmp_path, capsys):
    log_file = setup_logging("n1", log_dir=tmp_path, stdout=False)
    assert _stream_handlers() == []
    logging.getLogger("x").info("nur in die Datei")
    out, err = capsys.readouterr()
    assert out == err == ""
    assert "nur in die Datei" in log_file.read_text()


def test_stdout_on_also_logs_to_console(tmp_path, capsys):
    setup_logging("n1", log_dir=tmp_path, stdout=True)
    logging.getLogger("x").info("auf die Konsole")
    assert "auf die Konsole" in capsys.readouterr().out


def test_log_file_rotates(tmp_path):
    log_file = setup_logging(
        "n1", log_dir=tmp_path, max_bytes=200, backup_count=2, stdout=False
    )
    for i in range(50):
        logging.getLogger("x").info("Zeile %d mit etwas Text", i)
    files = sorted(p.name for p in tmp_path.iterdir())
    assert files == [log_file.name, f"{log_file.name}.1", f"{log_file.name}.2"]
    assert all(p.stat().st_size <= 300 for p in tmp_path.iterdir())


def test_cli_passes_logging_config(tmp_path, monkeypatch, capsys):
    config = tmp_path / "config" / "local.toml"
    config.parent.mkdir()
    config.write_text(
        '[node]\nid = "t1"\n[logging]\nstdout = false\n'
        "max_bytes = 4096\nbackup_count = 2\n"
    )

    async def fake_server(cfg, console=False):
        logging.getLogger("companion.test").info("Server läuft")

    import companion.nodes

    monkeypatch.setattr(companion.nodes, "run_server", fake_server)
    monkeypatch.delenv("COMPANION_LOG_STDOUT", raising=False)

    assert cli.main(["--config", str(config), "run"]) == 0
    assert capsys.readouterr().out == ""
    handler = next(
        h
        for h in logging.getLogger().handlers
        if isinstance(h, logging.handlers.RotatingFileHandler)
    )
    assert (handler.maxBytes, handler.backupCount) == (4096, 2)
    assert "Server läuft" in (tmp_path / "logs" / "companion-t1.log").read_text()


def _supervisor_copy(tmp_path, start_script: str) -> Path:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copy(ROOT / "scripts" / "run-forever.sh", scripts)
    start = scripts / "start.sh"
    start.write_text(start_script)
    start.chmod(0o755)
    return scripts / "run-forever.sh"


@pytest.mark.skipif(shutil.which("sh") is None, reason="keine POSIX-Shell")
def test_run_forever_reports_crash_restart_and_config_error(tmp_path):
    # Erster Lauf stürzt ab (Code 1), zweiter meldet Konfigurationsfehler (2).
    script = _supervisor_copy(
        tmp_path,
        "#!/bin/sh\n"
        'F="$(dirname "$0")/../count"\n'
        'if [ -f "$F" ]; then exit 2; fi\n'
        'touch "$F"; exit 1\n',
    )
    result = subprocess.run(
        ["sh", str(script)],
        capture_output=True,
        text=True,
        timeout=20,
        env={**os.environ, "COMPANION_RESTART_PAUSE": "0"},
    )
    lines = result.stdout.splitlines()
    assert result.stderr == ""
    assert any("gestartet (Neustartpause 0s)" in line for line in lines)
    assert any("Companion gestartet" in line for line in lines)
    assert any("unerwartet beendet (Code 1)" in line for line in lines)
    assert any("neu gestartet" in line and "Start Nr. 2" in line for line in lines)
    assert any("Konfigurationsfehler (Code 2)" in line for line in lines)
    assert lines[-1].endswith("beendet")
    assert not (tmp_path / "runtime" / "companion.pid").exists()
    assert not (tmp_path / "logs" / "supervisor.log").exists()
