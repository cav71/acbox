# Keyring support:
#   PYTHON_KEYRING_BACKEND=acbox.keyring.Keyring
#   or
#   in ~/.config/python_keyring/keyringrc.cfg
#   [backend]
#   default-keyring = acbox.keyring.Keyring
#
# Git credentials:
#   git config --global credential.helper acbox
#
# Docker credential:
#   ~/.docker/config.json
#   credsStore = acbox
#
# Dump:
#   python -m acbox.keyring cat
import argparse
import copy
import json
import os
import sys
from pathlib import Path
from typing import TextIO, TypeAlias, TypedDict

from keyring.backend import KeyringBackend

from . import secrets
from .ureporting import indent


class PasswordEntry(TypedDict):
    password: str


Payload: TypeAlias = dict[str, dict[str, PasswordEntry | dict]]


class Keyring(KeyringBackend):
    priority = 5

    def __init__(self, keys: list[secrets.Key] | None = None, path: Path | str | None = None):
        path = path or os.getenv("ACBOX_SECRETS", "~/.ssh/secrets.db")
        self.path = secrets.SecretPath(path).expanduser()
        self.path.keys = keys or secrets.lookup()
        if len(self.path.keys) == 1:
            self.path.key = self.path.keys[0]

    def load(self) -> Payload:
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def save(self, data: Payload) -> None:
        self.path.write_text(json.dumps(data))

    def list_entries(self) -> list[tuple[str, str]]:
        result = []
        for service, data in self.load().items():
            for username in data:
                result.append((service, username))
        return result

    def get_password(self, service: str, username: str) -> str | None:
        data = self.load()
        return data.get(service, {}).get(username, {}).get("password")

    def set_password(self, service: str, username: str, password: str) -> None:
        data = self.load()
        data.setdefault(service, {})
        data[service].setdefault(username, {})
        data[service][username]["password"] = password
        self.save(data)

    def delete_password(self, service: str, username: str) -> None:
        data = self.load()
        if service in data and username in data[service]:
            del data[service][username]
        if not data[service]:
            del data[service]
        self.save(data)


def ktracelevel() -> int:
    txt = os.getenv("KTRACE", "")
    if txt.upper() == "TRUE":
        return 1
    if txt.isdigit():
        return int(txt)
    return 0


def anonymize1(data: dict) -> dict:
    data = copy.deepcopy(data)
    for s in {"Secret", "password"} & set(data):
        data[s] = "****"
    return data


def anonymize2(data: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [(u, "****" if ktracelevel() < 2 else p) for u, p in data]


def trace(msg: str, data: dict | list | None = None, pre: str = "   |") -> None:
    txt = f"\033[33m{msg}\033[0m"
    if data is not None:
        if ktracelevel() < 2 and isinstance(data, dict):
            data = anonymize1(data)
        dtxt = indent(json.dumps(data, indent=2), pre)
        txt += f"\n\033[33m{dtxt}\033[0m"
    if ktracelevel():
        print(txt, file=sys.stderr)


def parse_cli(allowed: set[str] | list[str]) -> str:
    if len(sys.argv) < 2:
        raise RuntimeError(f"required an argument as '{', '.join(allowed)}'")
    if sys.argv[1] not in allowed:
        raise RuntimeError(f"invalid argument '{sys.argv[1]}'")
    return sys.argv[1]


# test:
#   echo -e "protocol=https\nhost=github.com" | KTRACE=1 git-credential-acbox get
def git_credential_helper(ring: Keyring | None = None, buffer: TextIO | None = None, fp: TextIO = sys.stdout) -> None:
    mode = parse_cli({"get", "store", "erase"})
    lines = [line.strip() for line in (buffer or sys.stdin) if line.strip()]
    params = dict([l1.strip() for l1 in line.partition("=")[::2]] for line in lines)

    service = f"{params['protocol']}://{params['host']}"
    username = params.get("username", os.getenv("USER")) or ""
    password = params.get("password")

    trace(f"=> {mode=} {username=} {service=}", params)

    ring = ring or Keyring()
    trace(f"=> path={ring.path}")

    match mode:
        case "get":
            for name in [username, "__token__", "__gitlab_token__", "__git_token__"]:
                if password := ring.get_password(service, name):
                    params["username"] = name
                    params["password"] = password
                    break

        case "store":
            # sucesfully authenticated
            if username and password:
                trace(
                    "<= storing {service=} {username=}",
                    {
                        "service": service,
                        "username": username,
                        "password": password,
                    },
                )
                ring.set_password(service, username, password)
            return
        case "erase":
            # delete credentials if auth fails
            if username:
                trace("<= deleting {service=} {username=}")
                ring.delete_password(service, username)
            return

    trace("<= sending", params)
    for key, value in params.items():
        print(f"{key}={value}", file=fp)


# test:
#   echo -e "docker.io" | KTRACE=1 docker-credential-acbox get
def docker_credential_helper(
    ring: Keyring | None = None, buffer: TextIO | None = None, fp: TextIO = sys.stdout
) -> None:
    mode = parse_cli({"get", "start", "store"})
    payload = (buffer or sys.stdin).read().strip()

    trace(f"=> {mode=} {payload=}")

    ring = ring or Keyring()
    trace(f"=> path={ring.path}")

    data = ring.load()

    candidates = []
    for service in data:
        if service != payload:
            continue
        for username in data[service]:
            if password := ring.get_password(service, username):
                candidates.append((username, password))

    trace(f"=> found {len(candidates)} credentials", anonymize2(candidates))
    if len(candidates) > 1:
        raise RuntimeError(f"found too many items for {payload=}")

    result = None
    if mode == "get" and candidates:
        username, password = candidates[0]
        trace(f"=> {mode=} service={payload} {username=}")
        result = {"ServerURL": payload, "Username": username, "Secret": password}

        trace("<= sending", result)
        print(json.dumps(result), file=fp)
    elif mode == "store":
        pdata = json.loads(payload)
        trace("<= storing service={pdata['ServerURL']} username={pdata['Username']}", pdata)
        ring.set_password(pdata["ServerURL"], pdata["Username"], pdata["Secret"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["ls", "list", "cat"])
    parser.add_argument("path", type=Path)
    parser.add_argument("-i", "--identity", type=Path)
    args = parser.parse_args()

    keys = [secrets.lookup(args.identity)] if args.identity else None
    ring = Keyring(keys=keys)

    match args.mode:
        case "cat":
            print(f"> {ring.path}")
            print(json.dumps(ring.load(), indent=2))
        case "ls" | "list":
            result = []
            width = 0
            data = ring.load()
            for service in data:
                for username in data[service]:
                    result.append((service, username))
                    width = max(width, len(service))
            for index, (service, username) in enumerate(result):
                print(f"{index:>3}, {service:{width}} | {username}")


if __name__ == "__main__":
    main()
