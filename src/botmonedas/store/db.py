"""Fábrica de engine/sesiones SQLAlchemy (Postgres en prod, SQLite en tests)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from botmonedas.store.models import Base


def make_engine(database_url: str) -> Engine:
    """Crea el engine con pool conservador para un homelab de un solo proceso."""
    if database_url.startswith("sqlite"):
        # SQLite (tests) usa su propio pool; solo necesita check_same_thread.
        return create_engine(
            database_url,
            connect_args={"check_same_thread": False},
            pool_pre_ping=True,
        )
    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
    )


def make_session_factory(database_url: str) -> sessionmaker[Session]:
    """sessionmaker estándar; en SQLite comparte el engine de :func:`make_engine`."""
    engine = make_engine(database_url)
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Sesión transaccional: commit al salir sin excepción, rollback si la hay."""
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db(factory: sessionmaker[Session]) -> None:
    """Crea tablas si no existen (dev/tests). En producción manda Alembic."""
    engine = factory.kw["bind"]
    Base.metadata.create_all(bind=engine)
