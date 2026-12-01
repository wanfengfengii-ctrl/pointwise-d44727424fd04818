import json
from dataclasses import dataclass

from edition.pairings import PairChange, build_pairings, changed_groups, table_from_data
from edition.releases import read_release, save_confirmed_table
from script.intake import transaction
from script.sources import Fault


@dataclass(frozen=True)
class CorrectionRequest:
    session_id: str
    correction_id: str
    candidate: list
    groups: tuple[PairChange, ...]
    confirmed: dict

    def as_dict(self):
        results = [self.confirmed.get(group.group_id) or group.outcome('pending') for group in self.groups]
        status = 'confirmed' if len(self.confirmed) == len(self.groups) else 'pending'
        return dict(session_id=self.session_id, correction_id=self.correction_id, status=status, groups=results)


def initialize_corrections(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS corrections (
            session_id TEXT NOT NULL REFERENCES releases (session_id),
            correction_id TEXT NOT NULL,
            candidate TEXT NOT NULL,
            groups_json TEXT NOT NULL,
            confirmed TEXT NOT NULL,
            complete INTEGER NOT NULL CHECK (complete IN (0, 1)),
            PRIMARY KEY (session_id, correction_id)
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS open_corrections ON corrections (session_id, complete)')


def read_correction(db, session_id, correction_id):
    row = db.execute('''
        SELECT candidate, groups_json, confirmed FROM corrections
        WHERE session_id = ? AND correction_id = ?
    ''', (session_id, correction_id)).fetchone()
    if row is None:
        return None
    groups = tuple(PairChange.from_dict(group) for group in json.loads(row[1]))
    return CorrectionRequest(session_id, correction_id, json.loads(row[0]), groups, json.loads(row[2]))


def has_pending_correction(db, session_id):
    return db.execute('''
        SELECT 1 FROM corrections WHERE session_id = ? AND complete = 0 LIMIT 1
    ''', (session_id,)).fetchone() is not None


def register_correction(db, session_id, correction_id, candidate, require_open):
    with transaction(db):
        existing = read_correction(db, session_id, correction_id)
        if existing is not None:
            if existing.candidate != candidate:
                raise Fault('correction_parameter_conflict', 409)
            return existing
        release = read_release(db, session_id)
        require_open()
        if has_pending_correction(db, session_id):
            raise Fault('correction_in_progress', 409)
        proposed = build_pairings(db, candidate, ('correction', session_id, correction_id), release.pairs)
        groups = changed_groups(release.pairs, proposed)
        db.execute('''
            INSERT INTO corrections (session_id, correction_id, candidate, groups_json, confirmed, complete)
            VALUES (?, ?, ?, ?, '{}', ?)
        ''', (
            session_id, correction_id, json.dumps(candidate),
            json.dumps([group.as_dict() for group in groups]), int(not groups),
        ))
        return CorrectionRequest(session_id, correction_id, candidate, groups, {})


def _confirm(db, request, group, outcome):
    if outcome['status'] not in ('applied', 'kept') or outcome != group.outcome(outcome['status']):
        raise RuntimeError('site outcome does not match its proposal')
    with transaction(db):
        current = read_correction(db, request.session_id, request.correction_id)
        if group.group_id in current.confirmed:
            if current.confirmed[group.group_id] != outcome:
                raise RuntimeError('site outcome changed')
            return
        release = read_release(db, request.session_id)
        if group.affected(release.pairs) != group.before:
            raise RuntimeError('confirmed table diverged during correction')
        if outcome['status'] == 'applied':
            pairs = group.replace(release.pairs, table_from_data(outcome['pairs']))
            save_confirmed_table(db, request.session_id, pairs)
        results = {**current.confirmed, group.group_id: outcome}
        db.execute('''
            UPDATE corrections SET confirmed = ?, complete = ?
            WHERE session_id = ? AND correction_id = ?
        ''', (json.dumps(results), int(len(results) == len(current.groups)), request.session_id, request.correction_id))


def correct(db, session_id, correction_id, candidate, *, require_open, submit_group, lookup_group):
    request = register_correction(db, session_id, correction_id, candidate, require_open)
    for group in request.groups:
        if group.group_id in request.confirmed:
            continue
        outcome = lookup_group(group)
        if outcome is None:
            outcome = submit_group(group)
        if outcome is not None:
            _confirm(db, request, group, outcome)
    return read_correction(db, session_id, correction_id).as_dict()
