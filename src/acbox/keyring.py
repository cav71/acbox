# enable with: PYTHON_KEYRING_BACKEND=acbox.keyring.Keyring
# git config --global credential.helper acbox
import json
from typing import TypeAlias, TypedDict

from keyring.backend import KeyringBackend

from . import secrets


class PasswordEntry(TypedDict):
    password: str


Payload: TypeAlias = dict[str, dict[str, PasswordEntry | dict]]


class Keyring(KeyringBackend):
    priority = 5

    def __init__(self):
        self.path = secrets.SecretPath("~/.ssh/secrets.db").expanduser()
        self.path.key = secrets.lookup()

    def load(self) -> Payload:
        return json.loads(self.path.read_text())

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
