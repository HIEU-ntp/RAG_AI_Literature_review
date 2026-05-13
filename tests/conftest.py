import os
import sys
import tempfile
import types


def _ensure_firebase_admin_stub() -> None:
    if "firebase_admin" in sys.modules:
        return
    m = types.ModuleType("firebase_admin")
    m._apps = {"default": object()}

    auth = types.ModuleType("firebase_admin.auth")

    class _FbErr(Exception):
        pass

    auth.ExpiredIdTokenError = _FbErr
    auth.InvalidIdTokenError = _FbErr
    auth.UserNotFoundError = _FbErr

    def _verify_id_token(_token: str):
        raise auth.InvalidIdTokenError("test stub")

    auth.verify_id_token = _verify_id_token
    auth.get_user = lambda _uid: None

    credentials = types.ModuleType("firebase_admin.credentials")
    credentials.Certificate = lambda *_a, **_k: object()
    credentials.ApplicationDefault = lambda *_a, **_k: object()

    sys.modules["firebase_admin"] = m
    sys.modules["firebase_admin.auth"] = auth
    sys.modules["firebase_admin.credentials"] = credentials


_ensure_firebase_admin_stub()

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    db_fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(db_fd)
    abs_path = os.path.abspath(db_path).replace("\\", "/")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{abs_path}")

    import research_rag.settings as sm

    sm.get_settings.cache_clear()
    sm.settings = sm.get_settings()

    import research_rag.auth as auth_mod
    import research_rag.db as dbm
    import research_rag.deps as deps_mod

    dbm.settings = sm.settings
    deps_mod.settings = sm.settings
    auth_mod.settings = sm.settings

    dbm.reset_db_engine()

    from research_rag.db import Base, get_engine

    Base.metadata.create_all(bind=get_engine())

    from research_rag.api import app
    import research_rag.api as api_mod

    api_mod.settings = sm.settings

    with TestClient(app) as test_client:
        yield test_client

    try:
        os.remove(db_path)
    except OSError:
        pass
