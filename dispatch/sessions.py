from dataclasses import dataclass

from playout.install import install_release
from script.intake import transaction
from script.sources import Fault


@dataclass(frozen=True)
class Session:
    session_id: str
    closed: bool


def initialize_sessions(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY NOT NULL,
            closed INTEGER NOT NULL CHECK (closed IN (0, 1))
        )
    ''')


def read_session(db, session_id):
    row = db.execute('SELECT closed FROM sessions WHERE session_id = ?', (session_id,)).fetchone()
    if row is None:
        raise Fault('session_not_open', 409)
    return Session(session_id, bool(row[0]))


def open_session(db, release):
    with transaction(db):
        created = db.execute('''
            INSERT INTO sessions (session_id, closed) VALUES (?, 0)
            ON CONFLICT (session_id) DO NOTHING
        ''', (release.session_id,)).rowcount
        if created:
            install_release(db, release)
        return require_open_session(db, release.session_id)


def require_open_session(db, session_id):
    session = read_session(db, session_id)
    if session.closed:
        raise Fault('session_closed', 409)
    return session


def seal_session(db, session_id):
    require_open_session(db, session_id)
    db.execute('UPDATE sessions SET closed = 1 WHERE session_id = ?', (session_id,))
