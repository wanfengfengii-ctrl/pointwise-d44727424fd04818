from dataclasses import dataclass


class Fault(Exception):
    def __init__(self, code, http_status=400):
        super().__init__(code)
        self.code = code
        self.http_status = http_status

    def as_dict(self):
        status = 'unknown' if self.code == 'unknown_cue' else 'error'
        return {'status': status, 'error': self.code}


def require_string(value, error):
    if not isinstance(value, str) or not value.strip():
        raise Fault(error)
    # SQLite and the HTTP response use UTF-8. Reject unpaired surrogates.
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as exc:
        raise Fault(error) from exc
    return value


@dataclass(frozen=True)
class SourceRef:
    document: str
    locator: str


def initialize_sources(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS sources (
            source_id INTEGER PRIMARY KEY,
            document TEXT NOT NULL,
            locator TEXT NOT NULL,
            UNIQUE (document, locator)
        )
    ''')


def validate_source(value):
    if not isinstance(value, dict):
        raise Fault('invalid_source')
    return SourceRef(
        require_string(value.get('document'), 'invalid_source'),
        require_string(value.get('locator'), 'invalid_source'),
    )


def save_source(db, source):
    params = (source.document, source.locator)
    db.execute('''
        INSERT INTO sources (document, locator) VALUES (?, ?)
        ON CONFLICT (document, locator) DO NOTHING
    ''', params)
    return db.execute('''
        SELECT source_id FROM sources WHERE document = ? AND locator = ?
    ''', params).fetchone()[0]


def read_source(db, source_id):
    row = db.execute('''
        SELECT document, locator FROM sources WHERE source_id = ?
    ''', (source_id,)).fetchone()
    if row is None:
        raise RuntimeError('revision source is missing')
    return SourceRef(*row)
