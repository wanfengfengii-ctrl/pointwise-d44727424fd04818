import json
from dataclasses import dataclass

from edition.pairings import PairChange, build_pairings, changed_groups, table_data, table_from_data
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
    parallel: bool = False
    received_seq: int = 0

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
            parallel INTEGER NOT NULL DEFAULT 0 CHECK (parallel IN (0, 1)),
            received_seq INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (session_id, correction_id)
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS open_corrections ON corrections (session_id, complete)')
    existing = {row[1] for row in db.execute('PRAGMA table_info(corrections)')}
    if 'parallel' not in existing:
        db.execute("ALTER TABLE corrections ADD COLUMN parallel INTEGER NOT NULL DEFAULT 0")
    if 'received_seq' not in existing:
        db.execute("ALTER TABLE corrections ADD COLUMN received_seq INTEGER NOT NULL DEFAULT 0")


def read_correction(db, session_id, correction_id):
    row = db.execute('''
        SELECT candidate, groups_json, confirmed, parallel, received_seq FROM corrections
        WHERE session_id = ? AND correction_id = ?
    ''', (session_id, correction_id)).fetchone()
    if row is None:
        return None
    groups = tuple(PairChange.from_dict(group) for group in json.loads(row[1]))
    return CorrectionRequest(session_id, correction_id, json.loads(row[0]), groups,
                             json.loads(row[2]), bool(row[3]), row[4])


def has_pending_correction(db, session_id):
    return db.execute('''
        SELECT 1 FROM corrections WHERE session_id = ? AND complete = 0 LIMIT 1
    ''', (session_id,)).fetchone() is not None


def _open_requests(db, session_id):
    rows = db.execute('''
        SELECT correction_id, groups_json, confirmed, received_seq FROM corrections
        WHERE session_id = ? AND complete = 0
    ''', (session_id,)).fetchall()
    requests = []
    for correction_id, groups_json, confirmed_json, received_seq in rows:
        groups = tuple(PairChange.from_dict(group) for group in json.loads(groups_json))
        confirmed = json.loads(confirmed_json)
        requests.append((correction_id,
                         tuple(group for group in groups if group.group_id not in confirmed),
                         confirmed, received_seq))
    return requests


def _is_blocked_by_overlap(db, session_id, correction_id, group, own_seq):
    for other_id, pending_groups, _, other_seq in _open_requests(db, session_id):
        if other_id == correction_id or other_seq >= own_seq:
            continue
        if any(set(group.lines).intersection(other.lines) for other in pending_groups):
            return True
    return False


def register_correction(db, session_id, correction_id, candidate, require_open, *, parallel=False):
    with transaction(db):
        existing = read_correction(db, session_id, correction_id)
        if existing is not None:
            if existing.candidate != candidate:
                raise Fault('correction_parameter_conflict', 409)
            return existing
        release = read_release(db, session_id)
        require_open()
        limit = 2 if parallel else 1
        open_requests = _open_requests(db, session_id)
        open_count = sum(1 for _, pending, _, _ in open_requests if pending)
        if open_count >= limit:
            raise Fault('correction_in_progress', 409)
        received_seq = 1 + max((seq for _, _, _, seq in open_requests), default=0)
        proposed = build_pairings(db, candidate, ('correction', session_id, correction_id), release.pairs)
        groups = changed_groups(release.pairs, proposed)
        db.execute('''
            INSERT INTO corrections (session_id, correction_id, candidate, groups_json,
                                     confirmed, complete, parallel, received_seq)
            VALUES (?, ?, ?, ?, '{}', ?, ?, ?)
        ''', (
            session_id, correction_id, json.dumps(candidate),
            json.dumps([group.as_dict() for group in groups]), int(not groups), int(parallel),
            received_seq,
        ))
        return CorrectionRequest(session_id, correction_id, candidate, groups, {}, parallel, received_seq)


def _valid_outcome(group, outcome):
    if not isinstance(outcome, dict) or outcome.get('group_id') != group.group_id:
        return False
    if outcome.get('lines') != list(group.lines):
        return False
    status = outcome.get('status')
    if status not in ('applied', 'kept', 'stale'):
        return False
    expected_pairs = table_data(group.after if status == 'applied' else group.before)
    return outcome.get('pairs') == expected_pairs


def _confirm(db, request, group, outcome):
    if not _valid_outcome(group, outcome):
        raise RuntimeError('site outcome does not match its proposal')
    with transaction(db):
        current = read_correction(db, request.session_id, request.correction_id)
        if group.group_id in current.confirmed:
            if current.confirmed[group.group_id] != outcome:
                raise RuntimeError('site outcome changed')
            return
        release = read_release(db, request.session_id)
        if outcome['status'] == 'applied':
            if group.affected(release.pairs) != group.before:
                raise RuntimeError('confirmed table diverged during correction')
            pairs = group.replace(release.pairs, table_from_data(outcome['pairs']))
            save_confirmed_table(db, request.session_id, pairs)
        results = {**current.confirmed, group.group_id: outcome}
        db.execute('''
            UPDATE corrections SET confirmed = ?, complete = ?
            WHERE session_id = ? AND correction_id = ?
        ''', (json.dumps(results), int(len(results) == len(current.groups)),
              request.session_id, request.correction_id))


def correct(db, session_id, correction_id, candidate, *, require_open, submit_group, lookup_group,
            parallel=False, policy='editorial_first'):
    request = register_correction(db, session_id, correction_id, candidate, require_open,
                                  parallel=parallel)
    for group in request.groups:
        if group.group_id in request.confirmed:
            continue
        if parallel and policy == 'editorial_first':
            with transaction(db):
                blocked = _is_blocked_by_overlap(db, session_id, correction_id, group,
                                                 request.received_seq)
            if blocked:
                continue
        outcome = lookup_group(group)
        if outcome is None:
            outcome = submit_group(group)
        if outcome is not None:
            _confirm(db, request, group, outcome)
    return read_correction(db, session_id, correction_id).as_dict()
