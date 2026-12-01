import json
from dataclasses import dataclass

from closeout.assembly import assemble_archive
from closeout.eligibility import check_close_eligibility
from dispatch.sessions import seal_session
from script.intake import transaction


@dataclass(frozen=True)
class ArchiveItem:
    archive_id: str
    session_id: str
    actuals: list

    def as_dict(self):
        return dict(archive_id=self.archive_id, session_id=self.session_id, actuals=self.actuals)


def initialize_archives(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS archives (
            archive_id TEXT PRIMARY KEY NOT NULL,
            session_id TEXT NOT NULL UNIQUE REFERENCES sessions (session_id),
            actuals TEXT NOT NULL
        )
    ''')


def close_session(editor, floor, session_id):
    with transaction(floor):
        existing = read_archive_snapshot(floor, session_id)
        if existing is not None:
            return existing
        check_close_eligibility(floor, session_id)
        item = ArchiveItem(session_id, session_id, assemble_archive(editor, floor, session_id))
        floor.execute('''
            INSERT INTO archives (archive_id, session_id, actuals) VALUES (?, ?, ?)
        ''', (item.archive_id, item.session_id, json.dumps(item.actuals, ensure_ascii=False)))
        seal_session(floor, session_id)
        return item


def read_archive_snapshot(db, archive_id):
    row = db.execute('SELECT session_id, actuals FROM archives WHERE archive_id = ?', (archive_id,)).fetchone()
    if row is None:
        return None
    return ArchiveItem(archive_id, row[0], json.loads(row[1]))
