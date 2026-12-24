"""Falsche Werte in `.env`: der Dienst nimmt den Standard, statt nicht zu starten."""

import os

import pytest

from app import config


@pytest.fixture(autouse=True)
def _noch_nichts_gemeldet(monkeypatch):
    """Jeder Test beginnt wie ein frisch gestarteter Dienst."""
    monkeypatch.setattr(config, "_gemeldet", set(), raising=False)


@pytest.mark.parametrize("wert", ["gpt", "opus[1m]", "opus sonnet"])
def test_unbekanntes_modell_faellt_auf_den_standard_zurueck(monkeypatch, caplog, wert):
    monkeypatch.setenv("CLAUDE_DEFAULT_MODEL", wert)
    assert config.settings().default_model == "opus"
    assert "CLAUDE_DEFAULT_MODEL" in caplog.text  # sonst sucht man den Tippfehler lange


def test_unbekannter_effort_faellt_auf_den_standard_zurueck(monkeypatch, caplog):
    monkeypatch.setenv("CLAUDE_DEFAULT_EFFORT", "extra-hoch")
    assert config.settings().default_effort == "xhigh"
    assert "CLAUDE_DEFAULT_EFFORT" in caplog.text


def test_gross_und_leerzeichen_sind_egal(monkeypatch):
    monkeypatch.setenv("CLAUDE_DEFAULT_MODEL", " Sonnet ")
    monkeypatch.setenv("CLAUDE_DEFAULT_ULTRACODE", " JA ")
    s = config.settings()
    assert (s.default_model, s.default_ultracode) == ("sonnet", True)


@pytest.mark.parametrize("wert", ["viele", "0", "-3", "nan"])
def test_unbrauchbare_zahlen_fallen_auf_den_standard_zurueck(monkeypatch, wert):
    monkeypatch.setenv("CLAUDE_MAX_SESSIONS", wert)
    monkeypatch.setenv("CLAUDE_IDLE_HOURS", wert)
    s = config.settings()
    assert (s.max_sessions, s.idle_hours) == (5, 24)


@pytest.mark.parametrize("wert", ["viele", "inf", "1e999", "0.5", "0", "-3", "nan"])
def test_unbrauchbare_session_zahl_nimmt_den_standard_und_warnt_einmal(monkeypatch, caplog, wert):
    monkeypatch.setenv("CLAUDE_MAX_SESSIONS", wert)
    # settings() laeuft bei jeder Anfrage, die Warnung soll das Log nicht fluten.
    assert [config.settings().max_sessions for _ in range(3)] == [5, 5, 5]
    warnungen = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnungen) == 1
    assert f"CLAUDE_MAX_SESSIONS={wert!r}" in warnungen[0]


@pytest.mark.parametrize(("wert", "erwartet"), [("1", 1), ("8", 8), (" 3 ", 3), ("", 5)])
def test_brauchbare_session_zahl_gilt_ohne_warnung(monkeypatch, caplog, wert, erwartet):
    monkeypatch.setenv("CLAUDE_MAX_SESSIONS", wert)
    assert config.settings().max_sessions == erwartet
    assert not caplog.records


def test_neuer_falscher_wert_wird_wieder_gemeldet(monkeypatch, caplog):
    for wert in ("0", "-3"):
        monkeypatch.setenv("CLAUDE_MAX_SESSIONS", wert)
        config.settings()
    assert len(caplog.records) == 2


def test_env_datei_ergaenzt_nur_was_fehlt(monkeypatch, tmp_path):
    """Kommentare und kaputte Zeilen stoeren nicht, gesetzte Variablen gewinnen."""
    datei = tmp_path / ".env"
    datei.write_text("# CB_TEST_ALT=x\n\nohne Gleichheitszeichen\nCB_TEST_NEU = a=b \nCB_TEST_DA=datei\n", encoding="utf-8")
    monkeypatch.setenv("CB_TEST_NEU", "")  # merkt sich den Ausgangszustand fuer das Aufraeumen
    monkeypatch.delenv("CB_TEST_NEU")
    monkeypatch.setenv("CB_TEST_DA", "umgebung")
    vorher = set(os.environ)
    config.load_env(datei)
    assert set(os.environ) - vorher == {"CB_TEST_NEU"}
    assert (os.environ["CB_TEST_NEU"], os.environ["CB_TEST_DA"]) == ("a=b", "umgebung")


def test_fehlende_env_datei_ist_kein_fehler(tmp_path):
    config.load_env(tmp_path / "gibt-es-nicht")
