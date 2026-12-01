import json
from dataclasses import dataclass

from edition.pairings import Pairing
from script.revisions import LineRevision


@dataclass(frozen=True)
class AiringRecord:
    session_id: str
    cue_id: str
    sequence: int
    pair: Pairing
    line: LineRevision

    def as_dict(self):
        return dict(session_id=self.session_id, cue_id=self.cue_id, sequence=self.sequence,
                    pair=self.pair.as_dict(), line=self.line.as_dict())


@dataclass(frozen=True)
class FirstReceipt:
    record: AiringRecord

    def as_dict(self):
        return {**self.record.as_dict(), 'status': 'played', 'receipt_id': self.record.cue_id}


def initialize_receipts(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS airings (
            session_id TEXT NOT NULL REFERENCES sessions (session_id),
            sequence INTEGER NOT NULL CHECK (sequence > 0),
            cue_id TEXT NOT NULL UNIQUE REFERENCES cues (cue_id),
            pair_id TEXT NOT NULL,
            pair TEXT NOT NULL,
            line_id TEXT NOT NULL,
            language TEXT NOT NULL,
            PRIMARY KEY (session_id, sequence),
            UNIQUE (session_id, pair_id, language)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS cue_outcomes (
            cue_id TEXT PRIMARY KEY NOT NULL REFERENCES cues (cue_id),
            session_id TEXT NOT NULL REFERENCES sessions (session_id),
            outcome TEXT NOT NULL
        )
    ''')


def _remember_result(db, cue, outcome):
    db.execute('''
        INSERT INTO cue_outcomes (cue_id, session_id, outcome) VALUES (?, ?, ?)
    ''', (cue.cue_id, cue.session_id, json.dumps(outcome)))


def record_played(db, cue, pair):
    sequence = db.execute('''
        SELECT COALESCE(MAX(sequence), 0) + 1 FROM airings WHERE session_id = ?
    ''', (cue.session_id,)).fetchone()[0]
    line = pair.line(cue.line_id)
    db.execute('''
        INSERT INTO airings (session_id, sequence, cue_id, pair_id, pair, line_id, language)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (cue.session_id, sequence, cue.cue_id, pair.pair_id, json.dumps(pair.as_dict()), line.line_id, line.language))
    receipt = FirstReceipt(AiringRecord(cue.session_id, cue.cue_id, sequence, pair, line))
    _remember_result(db, cue, receipt.as_dict())
    return receipt


def record_unplayed(db, cue, reason):
    outcome = dict(status='unplayed', session_id=cue.session_id, cue_id=cue.cue_id, reason=reason)
    _remember_result(db, cue, outcome)
    return outcome


def get_result(db, session_id, cue_id):
    row = db.execute('''
        SELECT outcome FROM cue_outcomes WHERE cue_id = ? AND session_id = ?
    ''', (cue_id, session_id)).fetchone()
    return json.loads(row[0]) if row is not None else None


def _records(session_id, rows):
    records = []
    for sequence, cue_id, data, line_id in rows:
        pair = Pairing.from_dict(json.loads(data))
        records.append(AiringRecord(session_id, cue_id, sequence, pair, pair.line(line_id)))
    return records


def read_pair_actuals(db, session_id, pair_id):
    rows = db.execute('''
        SELECT sequence, cue_id, pair, line_id FROM airings
        WHERE session_id = ? AND pair_id = ? ORDER BY sequence
    ''', (session_id, pair_id))
    return _records(session_id, rows)


def read_actuals(db, session_id):
    rows = db.execute('''
        SELECT sequence, cue_id, pair, line_id FROM airings WHERE session_id = ? ORDER BY sequence
    ''', (session_id,))
    return _records(session_id, rows)
