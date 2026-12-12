"""Tests der Kommandozeile (companion.cli)."""

import socket

from companion import cli


def test_server_reports_port_in_use(tmp_path, capsys):
    busy = socket.socket()
    busy.bind(("127.0.0.1", 0))
    busy.listen()
    port = busy.getsockname()[1]
    config = tmp_path / "config" / "x.toml"
    config.parent.mkdir()
    config.write_text(
        f'[node]\nid = "t"\nrole = "server"\n'
        f'[server]\nhost = "127.0.0.1"\nport = {port}\n'
        "[logging]\nto_file = false\n"
    )
    try:
        code = cli.main(["--config", str(config), "server"])
    finally:
        busy.close()
    out = capsys.readouterr().out
    assert code == 1
    assert "schon belegt" in out
    assert "scripts/stop.sh" in out
    assert "Traceback" not in out
