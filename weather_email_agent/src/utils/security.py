from __future__ import annotations

import keyring

SERVICE_NAME = "weather-email-agent"


def save_gmail_password(email: str, password: str) -> None:
    keyring.set_password(SERVICE_NAME, email, password)


def get_gmail_password(email: str) -> str | None:
    return keyring.get_password(SERVICE_NAME, email)


def delete_gmail_password(email: str) -> None:
    try:
        keyring.delete_password(SERVICE_NAME, email)
    except keyring.errors.PasswordDeleteError:
        pass


def redact_secrets(text: str, *secrets: str) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return text