from dataclasses import asdict, dataclass

from script.sources import SourceRef, read_source, save_source


@dataclass(frozen=True)
class LineRevision:
    line_id: str
    revision: int
    language: str
    text: str
    source: SourceRef

    def as_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, value):
        return cls(
            value['line_id'], value['revision'], value['language'],
            value['text'], SourceRef(**value['source']),
        )


def initialize_revisions(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS revisions (
            line_id TEXT NOT NULL REFERENCES lines (line_id),
            revision INTEGER NOT NULL CHECK (revision > 0),
            language TEXT NOT NULL CHECK (language IN ('zh', 'en')),
            text TEXT NOT NULL,
            source_id INTEGER NOT NULL REFERENCES sources (source_id),
            PRIMARY KEY (line_id, revision)
        )
    ''')


def append_revision(db, revision):
    source_id = save_source(db, revision.source)
    db.execute('''
        INSERT INTO revisions (line_id, revision, language, text, source_id)
        VALUES (?, ?, ?, ?, ?)
    ''', (revision.line_id, revision.revision, revision.language, revision.text, source_id))


def read_revision(db, line_id, revision):
    row = db.execute('''
        SELECT language, text, source_id FROM revisions
        WHERE line_id = ? AND revision = ?
    ''', (line_id, revision)).fetchone()
    if row is None:
        return None
    language, text, source_id = row
    return LineRevision(line_id, revision, language, text, read_source(db, source_id))
