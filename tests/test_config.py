from pathlib import Path

import pytest

from companion.config import ConfigError, build_config, load_config

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", ["nord2-01.toml", "nord2-02.toml", "docker.toml"])
def test_shipped_configs_are_valid(name):
    config = load_config(ROOT / "config" / name, env={})
    assert config.node.id
    assert config.base_dir == ROOT


def test_defaults_without_file_content():
    config = build_config({}, env={})
    assert config.node.role == "server"
    assert config.server.port == 8765
    assert config.worker.capabilities == ("worker_agent",)


def test_env_overrides_file_values():
    config = build_config(
        {"worker": {"server_host": "10.0.0.1"}},
        env={
            "COMPANION_SERVER_HOST": "192.168.2.50",
            "COMPANION_SERVER_PORT": "9000",
            "COMPANION_ROLE": "worker",
        },
    )
    assert config.worker.server_host == "192.168.2.50"
    assert config.server.port == 9000
    assert config.node.role == "worker"


@pytest.mark.parametrize(
    "raw",
    [
        {"node": {"role": "boss"}},
        {"node": {"id": ""}},
        {"server": {"port": 70000}},
        {"server": {"port": "abc"}},
        {"server": {"heartbeat_timeout": 0}},
        {"worker": {"reconnect_min_delay": 10, "reconnect_max_delay": 1}},
        {"worker": {"capabilities": "a, b", "unknown_key": 1}},
        {"logging": {"level": "LOUD"}},
        {"logging": {"max_bytes": 0}},
        {"logging": {"backup_count": 0}},
        {"logging": {"to_file": False, "stdout": False}},
        {"mystery": {}},
    ],
)
def test_invalid_values_are_rejected(raw):
    with pytest.raises(ConfigError):
        build_config(raw, env={})


def test_capabilities_from_comma_list():
    config = build_config({"worker": {"capabilities": "a, b,"}}, env={})
    assert config.worker.capabilities == ("a", "b")


def test_missing_file_gives_clear_error(tmp_path):
    with pytest.raises(ConfigError, match="nicht gefunden"):
        load_config(tmp_path / "nope.toml", env={})


def test_broken_toml(tmp_path):
    path = tmp_path / "config" / "x.toml"
    path.parent.mkdir()
    path.write_text("[node\n")
    with pytest.raises(ConfigError, match="TOML"):
        load_config(path, env={})


def test_relative_paths_resolve_against_project_dir(tmp_path):
    path = tmp_path / "config" / "x.toml"
    path.parent.mkdir()
    path.write_text('[logging]\ndir = "logs"\n')
    config = load_config(path, env={})
    assert config.resolve("logs") == tmp_path / "logs"
    home = load_config(path, env={"COMPANION_HOME": "/srv/companion"})
    assert home.resolve("logs") == Path("/srv/companion/logs")


def test_logging_rotation_and_stdout_settings():
    config = build_config(
        {"logging": {"max_bytes": 2048, "backup_count": 3}},
        env={"COMPANION_LOG_STDOUT": "false"},
    )
    assert config.logging.max_bytes == 2048
    assert config.logging.backup_count == 3
    assert config.logging.stdout is False
    assert build_config({}, env={}).logging.stdout is True
