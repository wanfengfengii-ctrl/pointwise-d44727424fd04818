from dataclasses import dataclass

from playout.install import install_release
from script.intake import transaction
from script.sources import Fault


POLICIES = ('editorial_first', 'site_first')


@dataclass(frozen=True)
class Session:
    session_id: str
    closed: bool
    parallel: bool = False
    policy: str | None = None


def _columns(db, table):
    return {row[1] for row in db.execute(f'PRAGMA table_info({table})')}


def initialize_sessions(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY NOT NULL,
            closed INTEGER NOT NULL CHECK (closed IN (0, 1)),
            parallel INTEGER NOT NULL DEFAULT 0 CHECK (parallel IN (0, 1)),
            policy TEXT
        )
    ''')
    existing = _columns(db, 'sessions')
    if 'parallel' not in existing:
        db.execute("ALTER TABLE sessions ADD COLUMN parallel INTEGER NOT NULL DEFAULT 0")
    if 'policy' not in existing:
        db.execute("ALTER TABLE sessions ADD COLUMN policy TEXT")


def validate_policy(policy):
    if policy not in POLICIES:
        raise Fault('invalid_correction_policy')
    return policy


def read_session(db, session_id):
    row = db.execute('SELECT closed, parallel, policy FROM sessions WHERE session_id = ?',
                     (session_id,)).fetchone()
    if row is None:
        raise Fault('session_not_open', 409)
    return Session(session_id, bool(row[0]), bool(row[1]), row[2])


def open_session(db, release, *, parallel=False, policy=None):
    with transaction(db):
        created = db.execute('''
            INSERT INTO sessions (session_id, closed, parallel, policy)
            VALUES (?, 0, ?, ?)
            ON CONFLICT (session_id) DO NOTHING
        ''', (release.session_id, int(parallel), policy)).rowcount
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
