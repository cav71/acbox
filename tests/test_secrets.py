import os
import re
import subprocess
from unittest.mock import patch

import paramiko
import pytest

from acbox import secrets

COMMENT = "test-key-for-debug"


def keycmp(left, right):
    ldict = left if isinstance(left, dict) else left.__dict__
    rdict = right if isinstance(right, dict) else right.__dict__
    if set(ldict) != set(rdict):
        return False
    for name in set(ldict) - {"key"}:
        if ldict[name] != rdict[name]:
            return False
    return True


@pytest.fixture(scope="function")
def roundtrip(resolver):

    def callme(lookup):
        path = resolver.lookup("tomlcat.example.toml")
        key1, key2 = lookup()

        assert not key1.is_encrypted(path)
        assert not key2.is_encrypted(path)

        # encrypt
        encrypted = secrets.encrypt(path.read_text(), key1)
        assert key1.is_encrypted(encrypted)
        assert encrypted != path.read_text()
        assert not key2.is_encrypted(path)

        # cannot decrypt with wrong key
        pytest.raises(secrets.InvalidKeyError, secrets.decrypt, encrypted, key2)

        # verify decrypted content
        found = secrets.decrypt(encrypted, key1)
        assert found == path.read_text()
        found = secrets.decrypt(encrypted, [key1, key2])
        assert found == path.read_text()

    yield callme


@pytest.fixture(scope="module")
def agent(tmp_path_factory, resolver):
    sockfile = str(tmp_path_factory.mktemp("run") / "fp.sock")
    server = subprocess.Popen(["ssh-agent", "-a", sockfile, "-D"], stdout=subprocess.DEVNULL)
    import time

    time.sleep(1)
    with patch.dict(os.environ, {"SSH_AUTH_SOCK": sockfile}):
        assert not paramiko.Agent().get_keys()
        subprocess.check_call(["ssh-add", str(resolver.lookup("secrets/key.mldsa44-ed25519"))])
        assert len(paramiko.Agent().get_keys()) == 1
        subprocess.check_call(["ssh-add", str(resolver.lookup("secrets/key"))])
        agent = paramiko.Agent()
        assert len(paramiko.Agent().get_keys()) == 2

        try:
            yield agent
        finally:
            server.kill()


def test_read_path_key(resolver):
    path = resolver.lookup("secrets/key.pub")
    key = secrets.read_key(path)
    assert key is None

    path = resolver.lookup("secrets/key")
    key = secrets.read_key(path)

    assert isinstance(key, secrets.Key)
    assert re.search(f"^>enc [a-fA-F0-9]+ {re.escape(str(path))}$", key.header())

    assert keycmp(
        {
            "digest": "57be857df29736df7143bf03e7e73bb1de3049917c90ea6103c1ad202df09fcf",
            "key": key.key,
            "path": path,
        },
        key,
    )

    # another key
    path = resolver.lookup("secrets/key.mldsa44-ed25519.pub")
    key = secrets.read_key(path)
    assert key is None

    path = resolver.lookup("secrets/key.mldsa44-ed25519")
    key = secrets.read_key(path)
    assert isinstance(key, secrets.Key)
    assert re.search(f"^>enc [a-fA-F0-9]+ {re.escape(str(path))}$", key.header())

    assert keycmp(
        {
            "digest": "d0f5f7a46508e7cab7fd76c7d82c564d3589295791fe1bbdbe6c1e83e1fc78a2",
            "key": key.key,
            "path": path,
        },
        key,
    )


def test_lookup_path_key(resolver):
    key = secrets.lookup(resolver.lookup("secrets/key.pub"))
    assert key is None

    key = secrets.lookup(resolver.lookup("secrets/key"))
    assert isinstance(key, secrets.Key)

    key2 = secrets.lookup(resolver.lookup("secrets/key.mldsa44-ed25519"))
    assert isinstance(key2, secrets.Key)

    with patch.dict(os.environ, {"ACBOX_SSH_PATH": str(resolver.lookup("secrets"))}):
        assert 2 == len(secrets.lookup())
        assert keycmp(key, secrets.lookup()[0])
        assert keycmp(key2, secrets.lookup()[1])


def test_encrypt_path_key(resolver, roundtrip):
    with patch.dict(os.environ, {"ACBOX_SSH_PATH": str(resolver.lookup("secrets"))}):
        roundtrip(secrets.lookup)


@pytest.mark.manual
def test_paramiko_lookup_agent_key(agent):
    # won't find this index in the stored keys
    assert None is secrets.lookup_agent(9999, agent)
    assert None is secrets.lookup_agent("xewde", agent)

    # lookup by comment...
    for comment in ["test-key-mldsa44", "test-key-ed25519"]:
        key = secrets.lookup_agent(comment, agent)
        assert key.agent_key.comment == comment
        assert re.search(f"^>enc-agent [a-fA-F0-9]+ {comment}$", key.header())


@pytest.mark.manual
def test_paramiko_roundtrip(agent, roundtrip):
    roundtrip(secrets.lookup_agent)


@pytest.mark.manual
def test_side_by_side(agent, resolver):
    data = resolver.load("tomlcat.example.toml", mode="text")

    with patch.dict(os.environ, {"ACBOX_SSH_PATH": str(resolver.lookup("secrets"))}):
        (key1, _) = secrets.lookup()
    (key2, _) = secrets.lookup_agent()

    encrypted1 = secrets.encrypt(data, key1)
    decrypted1 = secrets.decrypt(encrypted1, key1)

    encrypted2 = secrets.encrypt(data, key2)
    decrypted2 = secrets.decrypt(encrypted2, key2)

    assert encrypted1 != encrypted2
    assert decrypted1 == decrypted2

    pytest.raises(secrets.InvalidKeyError, secrets.decrypt, encrypted1, key2)
    pytest.raises(secrets.InvalidKeyError, secrets.decrypt, encrypted2, key1)


@pytest.mark.agent
def test_secretpath(resolver, agent, tmp_path):
    path = secrets.SecretPath("blah", key=11)
    assert path.key == 11

    path = resolver.lookup("tomlcat.example.toml")
    data = path.read_text()

    with patch.dict(os.environ, {"ACBOX_SSH_PATH": str(resolver.lookup("secrets"))}):
        (key1, _) = secrets.lookup()
        (key2, _) = secrets.lookup_agent()

        epath1 = tmp_path / "encrypted1.dat"
        secrets.SecretPath(epath1, key=key1).write_text(data)

        epath2 = tmp_path / "encrypted2.dat"
        secrets.SecretPath(epath2, key=key2).write_text(data)

        # reading with the wrong key
        pytest.raises(secrets.InvalidKeyError, secrets.SecretPath(epath1, key=key2).read_text)
        data1 = secrets.SecretPath(epath1, key=key1).read_text()
        assert data1 == data

        pytest.raises(secrets.InvalidKeyError, secrets.SecretPath(epath2, key=key1).read_text)
        data2 = secrets.SecretPath(epath2, key=key2).read_text()
        assert data2 == data

        # checking a slight different calling path
        spath = secrets.SecretPath(epath1)
        spath.key = key2
        pytest.raises(secrets.InvalidKeyError, spath.read_text)

        spath.key = key1
        data1 = spath.read_text()
        assert data1 == data
