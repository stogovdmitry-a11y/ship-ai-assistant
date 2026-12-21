"""Store the API credential in Windows Credential Manager, outside the project."""

from __future__ import annotations

TARGET = "X4 Copilot/OpenAI API"
ERROR_NOT_FOUND = 1168


class CredentialStoreError(RuntimeError):
    pass


def load_key(*, target: str = TARGET) -> str | None:
    try:
        import win32cred
        data = win32cred.CredRead(target, win32cred.CRED_TYPE_GENERIC, 0)
        blob = data["CredentialBlob"]
        # pywin32 CredWrite accepts a Unicode string and stores its UTF-16LE bytes.
        return (blob.decode("utf-16-le") if isinstance(blob, bytes) else str(blob)).rstrip("\x00")
    except Exception as exc:
        if getattr(exc, "winerror", None) == ERROR_NOT_FOUND:
            return None
        raise CredentialStoreError("Could not read Windows Credential Manager.") from None


def save_key(key: str, *, target: str = TARGET) -> None:
    try:
        import win32cred
        win32cred.CredWrite({
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": target,
            "UserName": "OpenAI API",
            "CredentialBlob": key,
            "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
            "Comment": "X4 Copilot local OpenAI API credential",
        }, 0)
    except Exception:
        raise CredentialStoreError("Could not save Windows Credential Manager entry.") from None


def delete_key(*, target: str = TARGET) -> bool:
    try:
        import win32cred
        win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC, 0)
        return True
    except Exception as exc:
        if getattr(exc, "winerror", None) == ERROR_NOT_FOUND:
            return False
        raise CredentialStoreError("Could not delete Windows Credential Manager entry.") from None
