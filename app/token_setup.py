"""Traegt das Token der App in `.env` ein, ohne es dort lesbar abzulegen.

    python3 -m app.token_setup --new       neues Token, einmal anzeigen
    python3 -m app.token_setup --convert   vorhandenes BRIDGE_TOKEN umstellen (ohne Ausgabe)

In `.env` steht danach nur der SHA-256-Wert. Das Token selbst kennt dann nur noch die App.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import sys
from pathlib import Path

from . import config

_ZEILE = re.compile(r"^\s*(BRIDGE_TOKEN|BRIDGE_TOKEN_SHA256)\s*=(.*)$")
#: Anfuehrungszeichen und Leerraum liest systemd anders als die Bridge; dann ist nicht sicher,
#: welches Token wirklich gilt.
_EINDEUTIG = re.compile(r"[A-Za-z0-9._~+/=-]+")


def replace_token(text: str, digest: str) -> str:
    """`.env` mit genau einem Token-Eintrag, dem Hash. Alle anderen Zeilen bleiben."""
    neu, gesetzt = [], False
    for line in text.splitlines():
        if not _ZEILE.match(line):
            neu.append(line)
        elif not gesetzt:
            neu.append(f"BRIDGE_TOKEN_SHA256={digest}")
            gesetzt = True
    if not gesetzt:
        neu.append(f"BRIDGE_TOKEN_SHA256={digest}")
    return "\n".join(neu) + "\n"


def _values(text: str, name: str) -> list[str]:
    treffer = (_ZEILE.match(line) for line in text.splitlines())
    return [m.group(2).strip() for m in treffer if m and m.group(1) == name and m.group(2).strip()]


def digest_to_keep(text: str) -> str:
    """Der Hash, der nach dem Umstellen gelten muss, damit die App ihr Token behaelt."""
    vorhanden = _values(text, "BRIDGE_TOKEN_SHA256")
    if vorhanden:  # gilt schon jetzt vor einem BRIDGE_TOKEN
        if not re.fullmatch(r"[0-9a-fA-F]{64}", vorhanden[-1]):
            raise SystemExit("BRIDGE_TOKEN_SHA256 ist kein SHA-256-Wert. Bitte --new nehmen.")
        return vorhanden[-1]
    tokens = set(_values(text, "BRIDGE_TOKEN"))
    if not tokens:
        raise SystemExit("Kein BRIDGE_TOKEN in der Datei. Ein neues Token macht --new.")
    token = tokens.pop()
    if tokens or not _EINDEUTIG.fullmatch(token) or not config.usable(token):
        raise SystemExit("BRIDGE_TOKEN ist nicht eindeutig, zu kurz oder ein Platzhalter. Bitte --new nehmen.")
    return config.token_digest(token)


def write_private(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".neu")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m app.token_setup")
    wahl = parser.add_mutually_exclusive_group(required=True)
    wahl.add_argument("--new", action="store_true", help="neues Token erzeugen und einmal anzeigen")
    wahl.add_argument("--convert", action="store_true", help="BRIDGE_TOKEN durch seinen SHA-256-Wert ersetzen")
    parser.add_argument("--env", type=Path, default=config.BASE_DIR / ".env", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if not args.env.is_file():
        raise SystemExit(f"{args.env} fehlt — zuerst install.sh ausfuehren.")
    text = args.env.read_text(encoding="utf-8")

    if args.new:
        # Nur an einem echten Terminal: in einer Pipe oder einer Claude-Session bliebe das Token
        # in einem Protokoll stehen.
        if not sys.stdout.isatty():
            raise SystemExit("Das neue Token wird nur an einem Terminal angezeigt. Bitte dort aufrufen.")
        token = secrets.token_urlsafe(32)
        write_private(args.env, replace_token(text, config.token_digest(token)))
        print("Neues Token, jetzt in der App eintragen (es wird nicht noch einmal angezeigt):\n")
        print(f"  {token}\n")
    else:
        write_private(args.env, replace_token(text, digest_to_keep(text)))
        print("In .env steht jetzt nur noch der SHA-256-Wert. Das Token in der App bleibt gleich.")
    print("Danach: systemctl --user restart claude-bridge")
    return 0


if __name__ == "__main__":
    sys.exit(main())
