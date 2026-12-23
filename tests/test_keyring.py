import io
import os
from unittest.mock import patch

import pytest

from acbox import keyring, secrets


@pytest.fixture(scope="function")
def ring(resolver, tmp_path):
    with patch.dict(
        os.environ, {"ACBOX_SSH_PATH": str(resolver.lookup("secrets")), "ACBOX_SECRETS": str(tmp_path / "secrets.db")}
    ):
        assert all(k.path.relative_to(resolver.lookup("secrets")) for k in secrets.lookup())

        ring = keyring.Keyring()
        assert ring.path.relative_to(tmp_path)

        assert ring.path.key is None
        assert len(ring.path.keys) == 2
        assert all(k.path.relative_to(resolver.lookup("secrets")) for k in ring.path.keys)
        yield ring


def test_keyring(ring):
    assert ring.load() == {}
    assert ring.path.key is None
    assert len(ring.path.keys) == 2

    keys = ring.path.keys
    ring.path.keys = None

    # two keys, we default to the first
    data = {"A": 1, "B": 2, "C": {"D": 3}}
    pytest.raises(secrets.NoKeyError, ring.save, data)

    ring.path.keys = keys
    ring.path.key = keys[0]
    ring.save(data)

    # change keys
    ring.path.key = ring.path.keys[1]
    pytest.raises(secrets.InvalidKeyError, ring.load)

    # auto set the key
    ring.path.key = None
    assert ring.load() == data
    assert ring.path.key == ring.path.keys[0]

    ring.path.unlink()
    ring.path.key = ring.path.keys[0]

    ring.set_password("A", "B", "C")
    ring.set_password("A", "X", "Y")
    assert ring.load() == {"A": {"B": {"password": "C"}, "X": {"password": "Y"}}}

    assert ring.get_password("A", "X") == "Y"
    assert ring.get_password("A", "B") == "C"

    ring.delete_password("A", "X")
    assert ring.get_password("A", "X") is None
    assert ring.get_password("A", "B") == "C"

    # cleanup the ring
    ring.delete_password("A", "B")
    assert ring.load() == {}


def test_git_credential_helper(ring):
    ring.path.key = ring.path.keys[0]
    ring.set_password("https://github.com", "B", "C")

    with patch("acbox.keyring.parse_cli", return_value="get"):
        buffer = io.StringIO("""
protocol=https
host=github.com
""")
        fp = io.StringIO()
        keyring.git_credential_helper(ring, buffer, fp)
        assert fp.getvalue() == "protocol=https\nhost=github.com\n"

        buffer = io.StringIO("""
protocol=https
host=github.com
username=B
""")
        fp = io.StringIO()
        keyring.git_credential_helper(ring, buffer, fp)
        assert fp.getvalue() == "protocol=https\nhost=github.com\nusername=B\npassword=C\n"

    with patch("acbox.keyring.parse_cli", return_value="store"):
        assert ring.load() == {"https://github.com": {"B": {"password": "C"}}}
        buffer = io.StringIO("""
protocol=https
host=github.com
username=C
password=X
""")
        keyring.git_credential_helper(ring, buffer, [])
        assert ring.load() == {"https://github.com": {"B": {"password": "C"}, "C": {"password": "X"}}}

    with patch("acbox.keyring.parse_cli", return_value="erase"):
        assert ring.load() == {"https://github.com": {"B": {"password": "C"}, "C": {"password": "X"}}}
        buffer = io.StringIO("""
protocol=https
host=github.com
username=C
password=X
""")
        keyring.git_credential_helper(ring, buffer, [])
        assert ring.load() == {"https://github.com": {"B": {"password": "C"}}}


def test_docker_credential_helper(ring):
    ring.path.key = ring.path.keys[0]

    with patch("acbox.keyring.parse_cli", return_value="get"):
        buffer = io.StringIO("docker.io")
        fp = io.StringIO()
        keyring.docker_credential_helper(ring, buffer, fp)
        assert fp.getvalue() == ""

        ring.set_password("docker.io", "A", "B")
        buffer = io.StringIO("docker.io")
        fp = io.StringIO()
        keyring.docker_credential_helper(ring, buffer, fp)
        assert fp.getvalue() == '{"ServerURL": "docker.io", "Username": "A", "Secret": "B"}\n'

        ring.set_password("docker.io", "C", "D")
        buffer = io.StringIO("docker.io")
        fp = io.StringIO()
        pytest.raises(RuntimeError, keyring.docker_credential_helper, ring, buffer, fp)

        ring.delete_password("docker.io", "A")
        ring.delete_password("docker.io", "C")
        assert ring.load() == {}

    with patch("acbox.keyring.parse_cli", return_value="store"):
        assert ring.load() == {}
        buffer = io.StringIO('{"ServerURL": "A", "Username": "B", "Secret": "C"}')
        fp = io.StringIO()
        keyring.docker_credential_helper(ring, buffer, fp)
        assert fp.getvalue() == ""
        assert ring.load() == {"A": {"B": {"password": "C"}}}
