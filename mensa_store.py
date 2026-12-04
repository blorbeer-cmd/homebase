"""Local settings for the Windows account. Passwords live in Credential Manager."""
import json
import os
from pathlib import Path
import tempfile
import win32cred
import pywintypes


ROOT = Path(os.environ["LOCALAPPDATA"]) / "Familienmensa"
SETTINGS = ROOT / "konten.json"
SLOTS = ("1", "2")


def settings():
    if SETTINGS.exists():
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    return {key: {"name": f"Kind {key}", "project": "", "facility": "", "user": "",
                  "calendar": ""} for key in SLOTS}


def save(data):
    ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=ROOT,
                                     delete=False) as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(handle.name, SETTINGS)


def target(account):
    return "Familienmensa/mensahaus.de/" + "/".join(
        account[key].strip().casefold() for key in ("project", "facility", "user"))


def password(account):
    try:
        return win32cred.CredRead(target(account), win32cred.CRED_TYPE_GENERIC)["CredentialBlob"].decode("utf-16-le")
    except pywintypes.error as exc:
        if exc.winerror == 1168:
            return ""
        raise


def remember(account, secret):
    win32cred.CredWrite({"Type": win32cred.CRED_TYPE_GENERIC, "TargetName": target(account),
                         "UserName": account["user"], "CredentialBlob": secret,
                         "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE})


def ready(account):
    return all(account.get(k) for k in ("project", "facility", "user")) and bool(password(account))
