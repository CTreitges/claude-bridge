"""Das Token kommt nur als Hash in die Datei, der Rest der .env bleibt."""

import hashlib
import os
import stat
import sys

import pytest

from app import config, token_setup

TOKEN = "altes-token-geheim-und-lang-genug-0123456789"
DIGEST = hashlib.sha256(TOKEN.encode()).hexdigest()


@pytest.fixture
def dotenv(tmp_path):
    return tmp_path / ".env"


def test_convert_ersetzt_nur_das_token(dotenv, capsys):
    dotenv.write_text(f"# Kopf\nCLAUDE_IDLE_HOURS=7\nBRIDGE_TOKEN={TOKEN}\nCLAUDE_BIN=/x\n", encoding="utf-8")
    assert token_setup.main(["--convert", "--env", str(dotenv)]) == 0
    assert dotenv.read_text(encoding="utf-8") == f"# Kopf\nCLAUDE_IDLE_HOURS=7\nBRIDGE_TOKEN_SHA256={DIGEST}\nCLAUDE_BIN=/x\n"
    assert TOKEN not in capsys.readouterr().out
    assert [p.name for p in dotenv.parent.iterdir()] == [".env"]
    if os.name == "posix":
        assert stat.S_IMODE(dotenv.stat().st_mode) == 0o600


def test_nach_convert_gilt_das_token_der_app_weiter(dotenv, monkeypatch):
    dotenv.write_text(f"BRIDGE_TOKEN={TOKEN}\n", encoding="utf-8")
    token_setup.main(["--convert", "--env", str(dotenv)])
    monkeypatch.delenv("BRIDGE_TOKEN")
    monkeypatch.delenv("BRIDGE_TOKEN_SHA256")
    monkeypatch.setattr(os, "environ", dict(os.environ))
    config.load_env(dotenv)
    assert "BRIDGE_TOKEN" not in os.environ
    assert config.settings().accepts(TOKEN)
    assert not config.settings().accepts(TOKEN + "x")


def test_convert_ist_wiederholbar_und_raeumt_klartext_neben_dem_hash_weg(dotenv):
    dotenv.write_text(f"BRIDGE_TOKEN=ein-ueberholtes-token-das-nicht-mehr-gilt-1\nBRIDGE_TOKEN_SHA256={DIGEST}\n", encoding="utf-8")
    for _ in range(2):
        token_setup.main(["--convert", "--env", str(dotenv)])
        assert dotenv.read_text(encoding="utf-8") == f"BRIDGE_TOKEN_SHA256={DIGEST}\n"


@pytest.mark.parametrize(
    "inhalt",
    [
        "",
        "BRIDGE_TOKEN=\n",
        "BRIDGE_TOKEN=kurz\n",
        f"BRIDGE_TOKEN={TOKEN}\nBRIDGE_TOKEN_SHA256=abc\n",
        f'BRIDGE_TOKEN="{TOKEN}"\n',
        f"BRIDGE_TOKEN={TOKEN}\nBRIDGE_TOKEN={TOKEN}x\n",
        "BRIDGE_TOKEN=hier-ein-langes-zufaelliges-token\n",
        f"BRIDGE_TOKEN={TOKEN}\nBRIDGE_TOKEN=\n",
        f"BRIDGE_TOKEN_SHA256={DIGEST}\nBRIDGE_TOKEN_SHA256=\nBRIDGE_TOKEN={TOKEN}\n",
    ],
)
def test_convert_laesst_unklares_unveraendert(dotenv, inhalt):
    dotenv.write_text(inhalt, encoding="utf-8")
    with pytest.raises(SystemExit) as fehler:
        token_setup.main(["--convert", "--env", str(dotenv)])
    assert "--new" in str(fehler.value) and TOKEN not in str(fehler.value)
    assert dotenv.read_text(encoding="utf-8") == inhalt


@pytest.mark.skipif(os.name != "posix", reason="Symlinks brauchen unter Windows Sonderrechte")
def test_convert_folgt_einem_symlink(dotenv, tmp_path):
    ziel = tmp_path / "ablage" / "bridge.env"
    ziel.parent.mkdir()
    ziel.write_text(f"BRIDGE_TOKEN={TOKEN}\n", encoding="utf-8")
    dotenv.symlink_to(ziel)
    token_setup.main(["--convert", "--env", str(dotenv)])
    assert dotenv.is_symlink()
    assert ziel.read_text(encoding="utf-8") == f"BRIDGE_TOKEN_SHA256={DIGEST}\n"


def test_convert_weist_auf_ein_auskommentiertes_token_hin(dotenv, capsys):
    vorlage = "# Ein altes BRIDGE_TOKEN=<Klartext> gilt weiter\n"
    dotenv.write_text(f"{vorlage}#BRIDGE_TOKEN=frueheres-token\nBRIDGE_TOKEN={TOKEN}\n", encoding="utf-8")
    token_setup.main(["--convert", "--env", str(dotenv)])
    aus = capsys.readouterr().out
    assert "Kommentarzeile" in aus and "frueheres-token" not in aus
    dotenv.write_text(f"{vorlage}#BRIDGE_TOKEN=\nBRIDGE_TOKEN={TOKEN}\n", encoding="utf-8")
    token_setup.main(["--convert", "--env", str(dotenv)])
    assert "Kommentarzeile" not in capsys.readouterr().out


def test_new_zeigt_das_token_einmal_und_speichert_nur_den_hash(dotenv, monkeypatch, capsys):
    dotenv.write_text("BRIDGE_TOKEN_SHA256=\nCLAUDE_BIN=/x\n", encoding="utf-8")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    token_setup.main(["--new", "--env", str(dotenv)])
    token = next(z.strip() for z in capsys.readouterr().out.splitlines() if z.startswith("  "))
    assert len(token) >= config.MIN_TOKEN_LEN
    text = dotenv.read_text(encoding="utf-8")
    assert token not in text
    assert text == f"BRIDGE_TOKEN_SHA256={hashlib.sha256(token.encode()).hexdigest()}\nCLAUDE_BIN=/x\n"


def test_new_gibt_ausserhalb_eines_terminals_nichts_aus(dotenv, monkeypatch, capsys):
    dotenv.write_text("BRIDGE_TOKEN_SHA256=\n", encoding="utf-8")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False, raising=False)
    with pytest.raises(SystemExit):
        token_setup.main(["--new", "--env", str(dotenv)])
    assert dotenv.read_text(encoding="utf-8") == "BRIDGE_TOKEN_SHA256=\n"
    assert capsys.readouterr().out == ""
