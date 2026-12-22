# enable with: PYTHON_KEYRING_BACKEND=acbox.keyring.Keyring
# git config --global credential.helper acbox
import json
import os
import sys
from typing import TypeAlias, TypedDict

from keyring.backend import KeyringBackend

from . import secrets
from .ureporting import indent


class PasswordEntry(TypedDict):
    password: str


Payload: TypeAlias = dict[str, dict[str, PasswordEntry | dict]]


class Keyring(KeyringBackend):
    priority = 5

    def __init__(self, keys: list[secrets.Key] | None = None):
        self.path = secrets.SecretPath("~/.ssh/secrets.db").expanduser()
        self.path.keys = keys or secrets.lookup()
        if len(self.path.keys) == 1:
            self.path.key = self.path.keys[0]

    def load(self) -> Payload:
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def save(self, data: Payload) -> None:
        self.path.write_text(json.dumps(data))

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
        self.save(data)


def trace(msg: str, data: dict | None = None, pre: str = "   |") -> None:
    if os.getenv("KTRACE", "").upper() not in {"1", "TRUE"}:
        return
    txt = f"\033[33m{msg}\033[0m"
    if data is not None:
        dtxt = indent(json.dumps(data, indent=2), pre)
        txt += f"\n\033[33m{dtxt}\033[0m"
    print(txt, file=sys.stderr)


def parse_cli(allowed: set[str] | list[str]) -> str:
    if len(sys.argv) < 2:
        raise RuntimeError(f"required an argument as '{', '.join(allowed)}'")
    if sys.argv[1] not in allowed:
        raise RuntimeError(f"invalid argument '{sys.argv[1]}'")
    return sys.argv[1]


# test:
#   echo -e "protocol=https\nhost=github.com" | KTRACE=1 git-credential-acbox get
def git_credential_helper():
    mode = parse_cli({"get", "store", "erase"})
    params = dict([l1.strip() for l1 in line.split("=")] for line in sys.stdin if line.strip())
    trace(f"=> {mode=}", params)

    username = params.get("usernane", os.getenv("USER"))
    service = f"{params['protocol']}://{params['host']}"
    ring = Keyring()

    match mode:
        case "get":
            password = None
            for name in [username, "__gitlab_token__", "__git_token__"]:
                if password := ring.get_password(service, name):
                    username = name
                    break
            trace(f"keyring: {service} | {username} | {password and '****'}")

        case "store":
            # sucesfully authenticated
            # password = params.get("password")
            pass
        case "erase":
            # delete credentials if auth fails
            pass


# test:
#   echo -e "docker.io" | KTRACE=1 docker-credential-acbox get
def docker_credential_helper():
    mode = parse_cli({"get", "start"})
    payload = sys.stdin.read().strip()

    trace(f"=> {mode=} {payload=}")

    ring = Keyring()
    data = ring.load()

    candidates = []
    for service in data:
        if service != payload:
            continue
        for username in data[service]:
            if password := ring.get_password(service, username):
                candidates.append((username, password))
    trace(f"=> found {len(candidates)} credentials", candidates)

    result = None
    if mode == "get" and candidates:
        username, password = candidates[0]
        result = {"ServerURL": payload, "Username": username, "Secret": password}
    elif mode == "store":
        pdata = json.loads(payload)
        ring.set_password(pdata["ServerURL"], pdata["Username"], pdata["Secret"])

    if result is not None:
        trace("<= returning", result)
        print(json.dump(result))

    sys.exit(0)


if __name__ == "__main__":
    ring = Keyring()
    match parse_cli({"ls", "list", "cat"}):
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
