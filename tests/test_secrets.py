import re
from pathlib import Path
from unittest.mock import patch

import paramiko
import pytest
from cryptography.fernet import InvalidToken

from acbox import secrets
from acbox.run1 import runc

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

    def callme(key):
        path = resolver.lookup("tomlcat.example.toml")
        assert not key.is_encrypted(path)

        # encrypt
        encrypted = secrets.encrypt(path.read_text(), key)
        assert key.is_encrypted(encrypted)
        assert encrypted != path.read_text()

        # verify decrypted content
        found = secrets.decrypt(encrypted, key)
        assert found == path.read_text()

    yield callme


@pytest.fixture(scope="module")
def agent(tmp_path_factory):
    keydir = tmp_path_factory.mktemp("keys")
    keypath = keydir / "test-key"

    runc(["ssh-keygen", "-t", "ed25519", "-N", "", "-f", keypath, "-C", COMMENT], stdout="null")

    keys = paramiko.Agent().get_keys()
    assert all(key.comment != COMMENT for key in keys), f"there's a key='{COMMENT}' in the agent already"
    runc(["ssh-add", keypath], stderr="null")

    try:
        agent = paramiko.Agent()
        assert any(key.comment == COMMENT for key in agent.get_keys())
        yield agent
    finally:
        runc(["ssh-add", "-d", keypath], stderr="null")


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
            "digest": "0fb3f9bb57b2deec00f7783879ddaac0976de7304096c2aa74e876369c2bcad3",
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

    with patch.object(Path, "expanduser", return_value=resolver.lookup("secrets")):
        assert 1 == len(secrets.lookup())
        assert keycmp(key, secrets.lookup()[0])


def test_encrypt_path_key(resolver, roundtrip):
    key = secrets.lookup(resolver.lookup("secrets/key"))
    with patch.object(Path, "expanduser", return_value=resolver.lookup("secrets")):
        roundtrip(key)


@pytest.mark.manual
def test_paramiko_lookup_agent_key(agent):
    # won't find this index in the stored keys
    assert None is secrets.lookup_agent(9999, agent)

    # lookup by comment...
    (key,) = secrets.lookup_agent(COMMENT, agent)
    assert key.agent_key.comment == COMMENT
    assert re.search(f"^>enc-agent [a-fA-F0-9]+ {COMMENT}$", key.header())


@pytest.mark.manual
def test_paramiko_roundtrip(agent, roundtrip):
    (key,) = secrets.lookup_agent(COMMENT, agent)
    roundtrip(key)


@pytest.mark.manual
def test_side_by_side(agent, resolver):
    data = resolver.load("tomlcat.example.toml", mode="text")

    with patch.object(Path, "expanduser", return_value=resolver.lookup("secrets")):
        (key1,) = secrets.lookup()
    (key2,) = secrets.lookup_agent()

    encrypted1 = secrets.encrypt(data, key1)
    decrypted1 = secrets.decrypt(encrypted1, key1)

    encrypted2 = secrets.encrypt(data, key2)
    decrypted2 = secrets.decrypt(encrypted2, key2)

    assert encrypted1 != encrypted2
    assert decrypted1 == decrypted2

    pytest.raises(InvalidToken, secrets.decrypt, encrypted1, key2)
    pytest.raises(InvalidToken, secrets.decrypt, encrypted2, key1)


@pytest.mark.agent
def test_secretpath(resolver, agent, tmp_path):
    path = secrets.SecretPath("blah", key=11)
    assert path.key == 11

    path = resolver.lookup("tomlcat.example.toml")
    data = path.read_text()

    with patch.object(Path, "expanduser", return_value=resolver.lookup("secrets")):
        (key1,) = secrets.lookup()
        (key2,) = secrets.lookup_agent()

        epath1 = tmp_path / "encrypted1.dat"
        secrets.SecretPath(epath1, key=key1).write_text(data)

        epath2 = tmp_path / "encrypted2.dat"
        secrets.SecretPath(epath2, key=key2).write_text(data)

        # reading with the wrong key
        pytest.raises(InvalidToken, secrets.SecretPath(epath1, key=key2).read_text)
        data1 = secrets.SecretPath(epath1, key=key1).read_text()
        assert data1 == data

        pytest.raises(InvalidToken, secrets.SecretPath(epath2, key=key1).read_text)
        data2 = secrets.SecretPath(epath2, key=key2).read_text()
        assert data2 == data

        # checking a slight different calling path
        spath = secrets.SecretPath(epath1)
        spath.key = key2
        pytest.raises(InvalidToken, spath.read_text)

        spath.key = key1
        data1 = spath.read_text()
        assert data1 == data
