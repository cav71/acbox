import io
import json
import sys
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet
from keyring.backend import KeyringBackend

from acbox import keyring, secrets


def make_key() -> secrets.PathKey:
    return secrets.PathKey(Fernet(Fernet.generate_key()), "test-digest", None)


@pytest.fixture
def make_ring(tmp_path):
    """factory of Keyring instances storing into an encrypted file under tmp_path"""
    key = make_key()

    def factory(name: str = "secrets.db") -> keyring.Keyring:
        with patch.object(secrets, "lookup", return_value=[key]):
            ring = keyring.Keyring()
        ring.path = secrets.SecretPath(tmp_path / name, key=key)
        return ring

    return factory


def test_init_uses_lookup_key():
    key = make_key()
    with patch.object(secrets, "lookup", return_value=[key]) as mlookup:
        ring = keyring.Keyring()
    mlookup.assert_called_once_with()
    assert ring.path.name == "secrets.db"
    assert ring.path.key is key


def test_keyring_backend_interface():
    assert issubclass(keyring.Keyring, KeyringBackend)
    assert keyring.Keyring.priority == 5
    for method in ("get_password", "set_password", "delete_password"):
        assert callable(getattr(keyring.Keyring, method))


def test_load_empty_when_file_missing(make_ring):
    ring = make_ring()
    assert not ring.path.exists()
    assert ring.load() == {}
    assert ring.get_password("https://github.com", "antonio") is None


def test_set_and_get_password(make_ring):
    ring = make_ring()
    ring.set_password("https://github.com", "antonio", "s3cret")
    assert ring.get_password("https://github.com", "antonio") == "s3cret"

    # stored encrypted on disk, not as plain json
    raw = ring.path.read_bytes()
    assert raw.startswith(b">enc ")
    assert b"s3cret" not in raw
    with pytest.raises(json.JSONDecodeError):
        json.loads(raw)

    # a fresh instance on the same file reads it back
    other = make_ring()
    assert other.get_password("https://github.com", "antonio") == "s3cret"


def test_set_password_keeps_existing_entries(make_ring):
    ring = make_ring()
    ring.set_password("https://github.com", "a", "pw-a")
    ring.set_password("https://gitlab.com", "b", "pw-b")
    ring.set_password("https://github.com", "c", "pw-c")

    # overwrite one entry
    ring.set_password("https://github.com", "a", "pw-a2")

    assert ring.load() == {
        "https://github.com": {"a": {"password": "pw-a2"}, "c": {"password": "pw-c"}},
        "https://gitlab.com": {"b": {"password": "pw-b"}},
    }
    assert ring.get_password("https://github.com", "a") == "pw-a2"
    assert ring.get_password("https://github.com", "c") == "pw-c"
    assert ring.get_password("https://gitlab.com", "b") == "pw-b"
    assert ring.get_password("https://gitlab.com", "a") is None


def test_delete_password(make_ring):
    ring = make_ring()
    ring.set_password("https://github.com", "a", "pw-a")
    ring.set_password("https://github.com", "b", "pw-b")

    ring.delete_password("https://github.com", "a")
    assert ring.get_password("https://github.com", "a") is None
    assert ring.get_password("https://github.com", "b") == "pw-b"

    # deleting unknown or already-deleted entries is a no-op
    ring.delete_password("https://github.com", "a")
    ring.delete_password("https://unknown.io", "x")
    assert ring.load() == {"https://github.com": {"b": {"password": "pw-b"}}}


def test_save_load_roundtrip(make_ring):
    ring = make_ring()
    payload: keyring.Payload = {"svc": {"user": {"password": "pw"}}, "other": {}}
    ring.save(payload)
    assert ring.path.exists()
    assert ring.load() == payload


def test_parse_cli_ok(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["prog", "get"])
    assert keyring.parse_cli({"get", "store", "erase"}) == "get"


def test_parse_cli_missing_argument(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["prog"])
    with pytest.raises(RuntimeError, match="required an argument"):
        keyring.parse_cli({"get"})


def test_parse_cli_invalid_argument(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["prog", "bogus"])
    with pytest.raises(RuntimeError, match="invalid argument 'bogus'"):
        keyring.parse_cli({"get"})


def test_trace_disabled_by_default(monkeypatch, capsys):
    monkeypatch.delenv("KTRACE", raising=False)
    keyring.trace("hello", {"a": 1})
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("value", ["1", "TRUE", "true"])
def test_trace_enabled(monkeypatch, capsys, value):
    monkeypatch.setenv("KTRACE", value)
    keyring.trace("hello", {"a": 1})
    err = capsys.readouterr().err
    assert "\033[33m" in err
    assert "hello" in err
    assert "   |{" in err
    assert '   |  "a": 1' in err


@pytest.mark.parametrize("value", ["0", "yes", ""])
def test_trace_disabled_values(monkeypatch, capsys, value):
    monkeypatch.setenv("KTRACE", value)
    keyring.trace("hello")
    assert capsys.readouterr().err == ""


def test_git_credential_helper_get(make_ring, monkeypatch, capsys):
    ring = make_ring()
    ring.set_password("https://github.com", "__git_token__", "tok123")

    monkeypatch.setattr(sys, "argv", ["git-credential-acbox", "get"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("protocol=https\nhost=github.com\n"))
    monkeypatch.setenv("KTRACE", "1")

    with patch.object(keyring, "Keyring", lambda: ring):
        keyring.git_credential_helper()

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "https://github.com" in captured.err
    assert "__git_token__" in captured.err
    assert "****" in captured.err


@pytest.mark.parametrize("mode", ["store", "erase"])
def test_git_credential_helper_noop_modes(make_ring, monkeypatch, mode):
    ring = make_ring()
    monkeypatch.setattr(sys, "argv", ["git-credential-acbox", mode])
    monkeypatch.setattr(sys, "stdin", io.StringIO("protocol=https\nhost=github.com\npassword=x\n"))

    with patch.object(keyring, "Keyring", lambda: ring):
        keyring.git_credential_helper()

    assert ring.load() == {}


def test_docker_credential_helper_get_no_match(make_ring, monkeypatch, capsys):
    ring = make_ring()
    ring.set_password("quay.io", "user", "pw")

    monkeypatch.setattr(sys, "argv", ["docker-credential-acbox", "get"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("docker.io\n"))

    with patch.object(keyring, "Keyring", lambda: ring), pytest.raises(SystemExit) as excinfo:
        keyring.docker_credential_helper()

    assert excinfo.value.code == 0
    assert capsys.readouterr().out == ""
