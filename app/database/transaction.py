"""Transaction / Unit-of-Work coordination for multi-repository workflows."""

from contextlib import contextmanager
from collections.abc import Generator

from sqlalchemy.orm import Session


class UnitOfWork:
    """Explicit transaction boundary coordinating commits and rollbacks across repositories."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._committed = False

    def __enter__(self) -> "UnitOfWork":
        return self

    def flush(self) -> None:
        self.db.flush()

    def commit(self) -> None:
        self.db.commit()
        self._committed = True

    def rollback(self) -> None:
        self.db.rollback()

    def __exit__(self, exc_type, _exc_val, _exc_tb) -> None:
        if exc_type is not None:
            self.db.rollback()


@contextmanager
def transactional(db: Session) -> Generator[Session, None, None]:
    """Context manager guaranteeing atomic commit on success or rollback on error."""
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
