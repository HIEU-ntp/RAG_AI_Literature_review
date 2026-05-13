import os
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

from .settings import settings


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal = None


def _get_connection_string():
    """Get database connection string, using Cloud SQL Connector if on Cloud Run."""
    db_url = settings.database_url
    # Prefer explicit Cloud SQL instance connection name when provided
    instance_connection_name = os.environ.get("INSTANCE_CONNECTION_NAME") or os.environ.get("CLOUD_SQL_INSTANCE")
    if instance_connection_name:
        try:
            # Try both possible import locations for the Cloud SQL Python Connector
            import_path = None
            try:
                from cloud_sql_python_connector import Connector
                import_path = "cloud_sql_python_connector"
            except Exception:
                from google.cloud.sql.connector import Connector
                import_path = "google.cloud.sql.connector"
            print(f"Cloud SQL Connector import succeeded from: {import_path}")

            # Use environment variables first (they have priority), fallback to URL parsing
            db_user = os.environ.get("DB_USER") or "postgres"
            db_pass = os.environ.get("DB_PASSWORD") or ""
            db_name = os.environ.get("DB_NAME") or "research_rag"

            connector = Connector()

            def getconn():
                return connector.connect(
                    instance_connection_name,
                    "pg8000",
                    user=db_user,
                    password=db_pass,
                    db=db_name,
                )

            return create_engine(
                "postgresql+pg8000://",
                creator=getconn,
                pool_pre_ping=True,
            )
        except Exception as e:
            print(f"Cloud SQL Connector failed: {e}, falling back to DATABASE_URL")

    # Fall back to direct URL (for local dev or when env vars not set)
    return db_url


def _init_db():
    global _engine, _SessionLocal
    if _engine is None:
        conn = _get_connection_string()

        # If _get_connection_string returned an Engine, use it directly
        if isinstance(conn, Engine):
            _engine = conn
        else:
            db_url = conn
            if isinstance(db_url, str) and db_url.startswith("sqlite"):
                _engine = create_engine(
                    db_url,
                    connect_args={"check_same_thread": False},
                    poolclass=StaticPool,
                )
            else:
                _engine = create_engine(db_url, pool_pre_ping=True)
        
        _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
    return _engine, _SessionLocal


def get_engine():
    engine, _ = _init_db()
    return engine


def get_db():
    _, SessionLocal = _init_db()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# For backwards compatibility during startup
engine = None


def init_engine():
    global engine
    engine, _ = _init_db()


def reset_db_engine() -> None:
    global _engine, _SessionLocal, engine
    if _engine is not None:
        try:
            _engine.dispose()
        except Exception:
            pass
    _engine = None
    _SessionLocal = None
    engine = None


def get_session_factory():
    _, SessionLocal = _init_db()
    return SessionLocal
