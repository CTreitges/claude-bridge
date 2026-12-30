"""Größengrenze im Dienst, Lock mit Prüfsummen, Start-Meldung ohne das Modell.

Jeder Test ist ohne die zugehörige Änderung rot. Es startet nie eine echte Claude-Session.
"""

import json
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, main, sessions
from conftest import TOKEN

REPO = Path(__file__).resolve().parent.parent
KOPF = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}


@pytest.fixture
def client(monkeypatch):
    main.store._seen.clear()
    main.limiter._hits.clear()
    main.auth_failures._fails.clear()
    monkeypatch.setattr(
        sessions, "start", lambda s, text, o: sessions.Started("cb-1234", "1234", sessions.title_for(text))
    )
    return TestClient(main.app, raise_server_exceptions=False)


# --- Größengrenze -------------------------------------------------------------------------

def koerper(groesse):
    """Gültiger Auftrag mit genau [groesse] Bytes; das Füllfeld kennt der Dienst nicht."""
    leer = json.dumps({"transcript": "Prüfe die Logs", "request_id": "r1", "fuellung": ""}).encode()
    return leer[:-2] + b"x" * (groesse - len(leer)) + leer[-2:]


@pytest.mark.parametrize("in_stuecken", [False, True], ids=["mit-laenge", "ohne-laenge"])
def test_zu_grosse_anfrage_413(client, in_stuecken):
    """In Stücken fehlt Content-Length: gezählt wird, was wirklich ankommt."""
    zu_gross = koerper(256 * 1024 + 1)
    inhalt = (zu_gross[i:i + 60_000] for i in range(0, len(zu_gross), 60_000)) if in_stuecken else zu_gross
    assert client.post("/v1/task", content=inhalt, headers=KOPF).status_code == 413
    antwort = client.post("/v1/task", content=koerper(256 * 1024), headers=KOPF)
    assert antwort.status_code == 202 and "duplicate" not in antwort.json()


def test_laengstes_transkript_passt_unter_die_grenze(client):
    inhalt = json.dumps({"transcript": "\U0001f600" * config.MAX_TRANSCRIPT_CHARS, "request_id": "r1"})
    assert len(inhalt) < config.MAX_BODY_BYTES
    assert client.post("/v1/task", content=inhalt, headers=KOPF).status_code == 202


# --- Start-Meldung ------------------------------------------------------------------------

def melder(monkeypatch, code):
    monkeypatch.setenv("CLAUDE_START_NOTIFY", f'"{sys.executable}" -c "{code}"')


def test_start_wird_ohne_das_modell_gemeldet(client, monkeypatch, tmp_path):
    """Der Titel kommt aus dem Diktat: nur über stdin, nie als Argument oder durch eine Shell."""
    ziel = tmp_path / "meldung.json"
    monkeypatch.setenv("MELDUNG_ZIEL", str(ziel))
    melder(monkeypatch, "import json,os,sys; json.dump([sys.stdin.buffer.read().decode(), sys.argv, "
                        "[k for k in ('BRIDGE_TOKEN', 'CLAUDE_START_NOTIFY') if k in os.environ]], open(os.environ['MELDUNG_ZIEL'], 'w'))")
    text = "Schick keinen Push; $(touch /tmp/x) – räum auf"
    antwort = client.post("/v1/task", json={"transcript": text, "request_id": "r1"}, headers=KOPF)
    assert antwort.status_code == 202
    gelesen, argv, vererbt = json.loads(ziel.read_text())
    assert gelesen == f"Claude Bridge: Session gestartet – {sessions.title_for(text)}\ncb-1234\n"
    assert argv == ["-c"] and vererbt == []


def test_wiederholung_und_fehlstart_melden_nichts(client, monkeypatch):
    gemeldet = []
    monkeypatch.setattr(sessions, "notify_start", lambda s, gestartet: gemeldet.append(gestartet.tmux_name))
    for _ in range(2):
        client.post("/v1/task", json={"transcript": "x", "request_id": "r1"}, headers=KOPF)
    assert gemeldet == ["cb-1234"]

    def scheitert(*_):
        raise sessions.SessionError("tmux fehlt")

    monkeypatch.setattr(sessions, "start", scheitert)
    client.post("/v1/task", json={"transcript": "x", "request_id": "r2"}, headers=KOPF)
    assert gemeldet == ["cb-1234"]


@pytest.mark.parametrize("befehl, grund", [
    ("/gibt/es/nicht --key geheim123", "FileNotFoundError"),
    ('"offen geheim123', "ValueError"),
    (f'"{sys.executable}" -c "import sys; sys.exit(7)" geheim123', "Exit 7"),
    (f'"{sys.executable}" -c "import time; time.sleep(9)" geheim123', "TimeoutExpired"),
], ids=["fehlt", "kaputt", "exit", "haengt"])
def test_gescheiterte_meldung_steht_nur_im_protokoll(client, monkeypatch, caplog, befehl, grund):
    monkeypatch.setattr(config, "NOTIFY_TIMEOUT_S", 0.5, raising=False)
    monkeypatch.setenv("CLAUDE_START_NOTIFY", befehl)
    antwort = client.post("/v1/task", json={"transcript": "x", "request_id": "r1"}, headers=KOPF)
    assert antwort.status_code == 202
    assert grund in caplog.text and "cb-1234" in caplog.text
    assert "geheim123" not in caplog.text


# --- Lock ---------------------------------------------------------------------------------

def pakete(datei):
    """{Paket: (Version, Anzahl Prüfsummen)} aus einer Lock-Datei."""
    text = (REPO / datei).read_text(encoding="utf-8").replace("\\\n", " ")
    zeilen = [z for z in text.splitlines() if z.strip() and not z.lstrip().startswith("#")]
    treffer = [(re.match(r"([a-z0-9-]+)==(\S+)", z), z.count("--hash=sha256:")) for z in zeilen]
    assert all(m for m, _ in treffer), "jede Zeile nennt eine genaue Version"
    return {m.group(1): (m.group(2), n) for m, n in treffer}


def test_lock_hat_pruefsummen_und_passt_zu_den_vorgaben():
    lock, dev = pakete("requirements.lock"), pakete("requirements-dev.txt")
    assert all(n > 0 for _, n in [*lock.values(), *dev.values()])
    for zeile in (REPO / "requirements.txt").read_text(encoding="utf-8").split():
        name, _, version = zeile.partition("==")
        assert lock[name.partition("[")[0]][0] == version
    assert lock.items() <= dev.items(), "getestet wird mit denselben Paketen, die im Betrieb laufen"


def test_installiert_wird_nur_mit_pruefsummen():
    for datei in ("install.sh", "README.md", ".github/workflows/test.yml"):
        zeilen = [z for z in (REPO / datei).read_text(encoding="utf-8").splitlines() if "pip install -" in z]
        assert zeilen and all("--require-hashes --only-binary :all:" in z for z in zeilen), datei
