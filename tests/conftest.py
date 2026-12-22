"""Shared by the Live TV add-on's tests (tnlive_*.py), which came from Tunerkit."""
import time
from pathlib import Path

import pytest

TK_FIX = Path(__file__).parent / "tnlive_fixtures"


@pytest.fixture()
def data(tmp_path, monkeypatch):
    from tnlive import config, db
    monkeypatch.setattr(config, "DATA", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "tuner.db")
    db.init()
    return tmp_path


@pytest.fixture()
def guide_file(tmp_path):
    now = int(time.time())
    hour = now - now % 3600

    def t(e):
        return time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(e))

    text = (TK_FIX / "guide.xml").read_text()
    text = text.replace("START1", t(hour)).replace("STOP1", t(hour + 3600))
    text = text.replace("START2", t(hour + 3600)).replace("STOP2", t(hour + 7200))
    p = tmp_path / "guide.xml"
    p.write_text(text)
    return p
