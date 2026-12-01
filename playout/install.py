import json

from edition.pairings import decode_table, encode_table, index_pairings_by_line
from playout.receipts import read_pair_actuals
from script.intake import transaction


def initialize_installations(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS installations (
            session_id TEXT PRIMARY KEY NOT NULL REFERENCES sessions (session_id),
            pairs TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS site_corrections (
            session_id TEXT NOT NULL REFERENCES sessions (session_id),
            correction_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            proposal TEXT NOT NULL,
            outcome TEXT NOT NULL,
            PRIMARY KEY (session_id, correction_id, group_id)
        )
    ''')


def install_release(db, release):
    db.execute('INSERT INTO installations (session_id, pairs) VALUES (?, ?)',
               (release.session_id, encode_table(release.pairs)))


def read_installed_table(db, session_id):
    row = db.execute('SELECT pairs FROM installations WHERE session_id = ?', (session_id,)).fetchone()
    if row is None:
        raise RuntimeError('open session lacks an installation')
    return decode_table(row[0])


def read_installed_pair(db, session_id, line_id):
    return index_pairings_by_line(read_installed_table(db, session_id)).get(line_id)


def save_installed_table(db, session_id, pairs):
    cursor = db.execute('UPDATE installations SET pairs = ? WHERE session_id = ?', (encode_table(pairs), session_id))
    if cursor.rowcount != 1:
        raise RuntimeError('cannot replace a missing installation')


def _read_outcome(db, keys, group):
    row = db.execute('''
        SELECT proposal, outcome FROM site_corrections
        WHERE session_id = ? AND correction_id = ? AND group_id = ?
    ''', keys).fetchone()
    if row is None:
        return None
    if json.loads(row[0]) != group.as_dict():
        raise RuntimeError('site correction group changed its proposal')
    return json.loads(row[1])


def lookup_site_outcome(db, session_id, correction_id, group):
    return _read_outcome(db, (session_id, correction_id, group.group_id), group)


def settle_group(db, session_id, correction_id, group):
    keys = (session_id, correction_id, group.group_id)
    with transaction(db):
        existing = _read_outcome(db, keys, group)
        if existing is not None:
            return existing
        installed = read_installed_table(db, session_id)
        if group.affected(installed) != group.before:
            raise RuntimeError('site correction conflicts with its starting table')
        started = any(read_pair_actuals(db, session_id, pair.pair_id) for pair in group.before)
        if started:
            outcome = group.outcome('kept')
        else:
            save_installed_table(db, session_id, group.replace(installed, group.after))
            outcome = group.outcome('applied')
        db.execute('''
            INSERT INTO site_corrections (session_id, correction_id, group_id, proposal, outcome)
            VALUES (?, ?, ?, ?, ?)
        ''', (*keys, json.dumps(group.as_dict()), json.dumps(outcome)))
        return outcome
