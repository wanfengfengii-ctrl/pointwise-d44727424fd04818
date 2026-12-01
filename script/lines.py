from dataclasses import dataclass


@dataclass(frozen=True)
class Line:
    line_id: str
    revision: int


def initialize_lines(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS lines (
            line_id TEXT PRIMARY KEY NOT NULL,
            revision INTEGER NOT NULL CHECK (revision > 0)
        )
    ''')


def read_line(db, line_id):
    row = db.execute('''
        SELECT line_id, revision FROM lines WHERE line_id = ?
    ''', (line_id,)).fetchone()
    return Line(*row) if row is not None else None


def save_line_head(db, line):
    db.execute('''
        INSERT INTO lines (line_id, revision) VALUES (?, ?)
        ON CONFLICT (line_id) DO UPDATE SET revision = excluded.revision
    ''', (line.line_id, line.revision))
