import json
from dataclasses import dataclass

from dispatch.queues import find_seat_line
from dispatch.sessions import require_open_session
from edition.pairings import Pairing
from script.intake import transaction
from script.sources import Fault


@dataclass(frozen=True)
class Cue:
    cue_id: str
    session_id: str
    language: str
    line_id: str
    pair: Pairing
    state: str
    observed: dict | None

    def as_dict(self):
        return dict(cue_id=self.cue_id, session_id=self.session_id, language=self.language,
                    line_id=self.line_id, pair=self.pair.as_dict())

    def status(self):
        return dict(cue_id=self.cue_id, session_id=self.session_id, status=self.state)


def initialize_cues(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS cues (
            cue_id TEXT PRIMARY KEY NOT NULL,
            session_id TEXT NOT NULL REFERENCES sessions (session_id),
            language TEXT NOT NULL,
            line_id TEXT NOT NULL,
            pair TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('issued', 'pending', 'played', 'unplayed')),
            observed TEXT
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS cue_states ON cues (session_id, state)')


def read_cue(db, session_id, cue_id, *, required=True):
    row = db.execute('''
        SELECT session_id, language, line_id, pair, state, observed FROM cues WHERE cue_id = ?
    ''', (cue_id,)).fetchone()
    if row is None:
        if required:
            raise Fault('unknown_cue', 404)
        return None
    if row[0] != session_id:
        raise Fault('cue_session_conflict', 409)
    observed = json.loads(row[5]) if row[5] is not None else None
    return Cue(cue_id, *row[:3], Pairing.from_dict(json.loads(row[3])), row[4], observed)


def validate_cue_parameters(cue, line_id, language):
    if cue.line_id != line_id or (language is not None and cue.language != language):
        raise Fault('cue_parameter_conflict', 409)


def issue_cue(db, release, cue_id, language, line_id):
    session_id = release.session_id
    with transaction(db):
        existing = read_cue(db, session_id, cue_id, required=False)
        if existing is not None:
            validate_cue_parameters(existing, line_id, language)
            return existing
        require_open_session(db, session_id)
        pair = find_seat_line(db, release, language, line_id)
        db.execute('''
            INSERT INTO cues (cue_id, session_id, language, line_id, pair, state)
            VALUES (?, ?, ?, ?, ?, 'issued')
        ''', (cue_id, session_id, language, line_id, json.dumps(pair.as_dict())))
        return Cue(cue_id, session_id, language, line_id, pair, 'issued', None)


def mark_submitted(db, cue):
    require_open_session(db, cue.session_id)
    db.execute("UPDATE cues SET state = 'pending' WHERE cue_id = ? AND state = 'issued'", (cue.cue_id,))


def record_observed_outcome(db, cue, outcome):
    with transaction(db):
        current = read_cue(db, cue.session_id, cue.cue_id)
        if current.observed is not None:
            if current.observed != outcome:
                raise RuntimeError('observed cue result changed')
            return current.observed
        if current.state != 'pending' or outcome['status'] not in ('played', 'unplayed'):
            raise RuntimeError('cannot observe this cue result')
        db.execute('''
            UPDATE cues SET state = ?, observed = ? WHERE cue_id = ?
        ''', (outcome['status'], json.dumps(outcome), cue.cue_id))
        return outcome


def unresolved_cues(db, session_id):
    rows = db.execute('''
        SELECT cue_id FROM cues WHERE session_id = ? AND state = 'pending' ORDER BY cue_id
    ''', (session_id,))
    return [row[0] for row in rows]
