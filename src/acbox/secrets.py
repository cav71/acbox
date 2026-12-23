from __future__ import annotations

import base64
import dataclasses as dc
import hashlib
import os
import sys
from abc import ABC, abstractmethod
from pathlib import Path, PosixPath, WindowsPath
from typing import ClassVar, overload

import paramiko
from cryptography.fernet import Fernet
from paramiko.agent import AgentKey

CHALLENGE = b"some-text-random-working-as-seed"


def file_digest(path: Path) -> str:
    h = hashlib.new("sha256")
    h.update(path.read_bytes())
    return h.hexdigest()


class SecretException(Exception):
    pass


class InvalidKeyError(SecretException):
    pass


class NoKeyError(InvalidKeyError):
    pass


class TooManyKeysError(InvalidKeyError):
    pass


@dc.dataclass
class Key(ABC):
    key: Fernet
    digest: str
    _tag: ClassVar[str] = ">enc-agent"

    @abstractmethod
    def header(self) -> str:
        return NotImplemented

    def match(self, header: str | bytes) -> bool:
        text = header.decode("utf-8") if isinstance(header, bytes) else header
        if not text.startswith(self._tag):
            return False
        digest = text[len(self._tag) + 1 :].partition(" ")[0]
        return digest == self.digest

    def is_encrypted(self, data: bytes | str | Path) -> str | None:
        content = (
            data.read_bytes() if isinstance(data, Path) else data.encode("utf-8") if isinstance(data, str) else data
        )
        header = content.partition(b"\n")[0].decode("utf-8")
        if header.count(" ") < 2:
            return None
        tag, _, rest = header.partition(" ")
        if tag != self._tag:
            return None
        return rest

    @abstractmethod
    def getkey(self, data: bytes) -> Key | None:
        return NotImplemented


@dc.dataclass
class ParamikoKey(Key):
    agent_key: AgentKey
    _tag: ClassVar[str] = ">enc-agent"

    def header(self) -> str:
        return f"{self._tag} {self.digest} {self.agent_key.comment}"

    def getkey(self, data: bytes) -> Key | None:
        if not (rest := self.is_encrypted(data)):
            return None

        digest, _, rest = rest.partition(" ")
        for key in paramiko.Agent().get_keys():
            if digest == hashlib.sha256(key.asbytes()).hexdigest():
                return paramiko_key_to_key(key)


@dc.dataclass
class PathKey(Key):
    path: Path | None
    _tag: ClassVar[str] = ">enc"

    def header(self) -> str:
        return f"{self._tag} {self.digest} {self.path}"

    def getkey(self, data: bytes) -> Key | None:
        if not (rest := self.is_encrypted(data)):
            return None

        digest, _, rest = rest.partition(" ")
        for key in lookup():
            if self.path and (found := read_key(self.path)) and (found.digest == digest):
                return key


def read_key(path: Path) -> PathKey | None:
    lines: list[str] | None = None
    for line in path.read_text().replace("\r", "").split("\n"):
        if line == "-----BEGIN OPENSSH PRIVATE KEY-----" and lines is None:
            lines = []
            continue
        if lines is not None:
            if line == "-----END OPENSSH PRIVATE KEY-----":
                result = "".join(line for line in lines if line.strip())
                if len(result) < 32 * 3:
                    raise RuntimeError("short key in path", path)
                key = base64.urlsafe_b64encode(hashlib.sha256(result.encode("utf-8")).digest())
                digest = file_digest(path)
                return PathKey(Fernet(key), digest, path)
            lines.append(line)
    return None


@overload
def lookup(path: Path | str) -> PathKey | None: ...


@overload
def lookup(path: None = None) -> list[PathKey]: ...


def lookup(path: Path | str | None = None) -> list[PathKey] | PathKey | None:
    if not path:
        kpath = Path(os.getenv("ACBOX_SSH_PATH", "~/.ssh")).expanduser().resolve()
        result = []
        for pub in kpath.glob("*.pub"):
            if key := read_key(pub.with_suffix("")):
                result.append(key)
        return result

    return read_key(Path(path))


def paramiko_key_to_key(agent_key: AgentKey) -> ParamikoKey:
    signature = agent_key.sign_ssh_data(CHALLENGE)
    derived_key = hashlib.sha256(signature).digest()
    fernet_key = Fernet(base64.urlsafe_b64encode(derived_key))
    digest = hashlib.sha256(agent_key.asbytes()).hexdigest()
    return ParamikoKey(fernet_key, digest, agent_key=agent_key)


@overload
def lookup_agent(comment_or_index: str | int) -> ParamikoKey | None: ...


@overload
def lookup_agent(comment_or_index: None = None) -> list[ParamikoKey]: ...


def lookup_agent(
    comment_or_index: str | int | None = None, agent: paramiko.Agent | None = None
) -> list[ParamikoKey] | ParamikoKey | None:
    keys = (agent or paramiko.Agent()).get_keys()

    if isinstance(comment_or_index, int):
        return keys[comment_or_index] if comment_or_index < len(keys) else None
    if isinstance(comment_or_index, str):
        found = [paramiko_key_to_key(item) for item in keys if item.comment == comment_or_index]
        if not found:
            return None
        elif len(found) > 1:
            raise InvalidKeyError(f"found {len(found)} keys with '{comment_or_index}'")
        else:
            return found[0]

    return [paramiko_key_to_key(key) for key in keys]


def encrypt(data: str, keys: Key | list[Key], path: Path | None = None) -> bytes:
    if not isinstance(keys, Key):
        n = len(keys)
        if n > 1:
            raise TooManyKeysError("too many keys", n, keys)
        elif n == 0:
            raise NoKeyError("cannot encrypt with no key")
        (key,) = keys
    else:
        key = keys

    cypher = key.key
    result = key.header().encode("utf-8")
    result += b"\n"
    result += cypher.encrypt(data.encode("utf-8"))
    if path:
        path.write_bytes(result)
    return result


def _decrypt(content: bytes, keys: Key | list[Key]) -> tuple[Key, str]:
    header, _, data = content.partition(b"\n")
    for key in [keys] if isinstance(keys, Key) else keys:
        if key.match(header):
            break
    else:
        raise InvalidKeyError("no encrypted or matching header")
    cypher = key.key
    return key, cypher.decrypt(data).decode("utf-8")


def decrypt(content: bytes, keys: Key | list[Key] | None) -> str:
    if not keys:
        return content.decode("utf-8")
    return _decrypt(content, keys)[1]


if sys.version_info < (3, 12):

    class SecretPathBase(Path):
        _flavour = WindowsPath._flavour if sys.platform == "win32" else PosixPath._flavour  # type: ignore[attr-defined]
else:

    class SecretPathBase(Path):
        pass


class SecretPath(SecretPathBase):
    def __new__(cls, *args, **kwargs):
        key: Fernet | None = kwargs.pop("key", None)
        keys: list[Fernet] = kwargs.pop("keys", [])
        instance = super().__new__(cls, *args)
        instance.key = key
        instance.keys = keys
        return instance

    def __init__(self, *args, **kwargs):
        self.key = kwargs.pop("key", None) or self.key
        self.keys = kwargs.pop("keys", None) or self.keys
        if sys.version_info < (3, 12):
            pass
        else:
            super().__init__(*args, **kwargs)

    @classmethod
    def _from_parts(cls, args, **kwargs):
        key = kwargs.pop("key", None)
        keys = kwargs.pop("keys", None)
        instance = super()._from_parts(args)
        instance.key = key
        instance.keys = keys
        return instance

    def _make_child_relpath(self, part):
        ret = super()._make_child_relpath(part)
        ret.key = self.key
        ret.keys = self.keys
        return ret

    def with_segments(self, *pathsegments):
        ret = super().with_segments(*pathsegments)
        ret.key = ret.key or self.key
        ret.keys = ret.keys or self.keys
        return ret

    def expanduser(self):
        ret = super().expanduser()
        ret.key = self.key
        ret.keys = self.keys
        return ret

    def resolve(self, *args, **kwargs):
        ret = super().resolve(*args, **kwargs)
        ret.key = self.key
        ret.keys = self.keys
        return ret

    def read_text(self, *args, **kwargs) -> str:
        if not self.key:
            key, content = _decrypt(super().read_bytes(*args, **kwargs), self.keys)
            self.key = key
            return content
        return decrypt(super().read_bytes(*args, **kwargs), self.key)

    def write_text(self, data: str, *args, **kwargs) -> int:
        if not self.key and self.keys:
            self.key = self.keys[0]
        if not self.key:
            raise NoKeyError(f"no key defined for '{self}'")
        encrypted = encrypt(data, self.key)
        return super().write_bytes(encrypted)


if __name__ == "__main__":

    def parse_cli(allowed: set[str] | list[str]) -> str:
        if len(sys.argv) < 2:
            raise RuntimeError(f"required an argument as '{', '.join(allowed)}'")
        if sys.argv[1] not in allowed:
            raise RuntimeError(f"invalid argument '{sys.argv[1]}'")
        return sys.argv[1]

    match parse_cli({"cat"}):
        case "cat":
            secrets = SecretPath(sys.argv[2], keys=lookup())
            print(secrets.read_text())
