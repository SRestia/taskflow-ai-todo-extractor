import json

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings


class CredentialError(Exception):
    def __init__(self):
        super().__init__("Token encryption is unavailable. Check the server key configuration.")


def cipher():
    try:
        if not settings.SOURCE_TOKEN_ENCRYPTION_KEYS:
            raise ValueError()
        return MultiFernet([Fernet(key.encode("ascii")) for key in settings.SOURCE_TOKEN_ENCRYPTION_KEYS])
    except (ValueError, TypeError, UnicodeError):
        raise CredentialError() from None


def seal(data, *, connection):
    payload = {"connection_id": connection.id, "user_id": connection.user_id, "data": data}
    return cipher().encrypt(json.dumps(payload).encode()).decode()


def unseal(value, *, connection):
    try:
        payload = json.loads(cipher().decrypt(value.encode()))
        if payload["connection_id"] != connection.id or payload["user_id"] != connection.user_id:
            raise ValueError()
        return payload["data"]
    except (InvalidToken, ValueError, KeyError, TypeError, UnicodeError):
        raise CredentialError() from None
