import os, tempfile
from pathlib import Path
_TMPDIR = tempfile.mkdtemp(prefix='smtest_')
os.environ['DATABASE_URL'] = f'sqlite+aiosqlite:///{Path(_TMPDIR)/"test.db"}'
os.environ['STOCKOS_RATE_LIMIT_DEFAULT_PER_MINUTE'] = '100000'
os.environ['STOCKOS_RATE_LIMIT_AUTH_PER_MINUTE'] = '100000'
from app.core.config import reset_settings
reset_settings()
from app.db.session import SessionFactory, engine


import pytest


@pytest.fixture(autouse=True)
def isolate_paper_broker_database(tmp_path, monkeypatch):
    """Give each test a clean paper account store; restart tests share it explicitly."""
    import app.brokers.paper.broker as paper_broker

    monkeypatch.setattr(
        paper_broker, "PAPER_BROKER_DB_PATH", tmp_path / "paper-broker-test.sqlite"
    )
    paper_broker._init_db()
