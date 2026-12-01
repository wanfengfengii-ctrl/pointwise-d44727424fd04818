import json
from dataclasses import dataclass

from edition.pairings import Pairing, build_pairings, decode_table, encode_table, table_data
from script.intake import transaction
from script.sources import Fault


@dataclass(frozen=True)
class Proof:
    proof_id: str
    pairs: tuple[Pairing, ...]

    def as_dict(self):
        return {'proof_id': self.proof_id, 'pairs': table_data(self.pairs)}


def initialize_proofs(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS proofs (
            proof_id TEXT PRIMARY KEY NOT NULL,
            candidate TEXT NOT NULL,
            pairs TEXT NOT NULL
        )
    ''')


def create_proof(db, proof_id, candidate):
    with transaction(db):
        row = db.execute('''
            SELECT candidate, pairs FROM proofs WHERE proof_id = ?
        ''', (proof_id,)).fetchone()
        if row is not None:
            if json.loads(row[0]) != candidate:
                raise Fault('proof_parameter_conflict', 409)
            return Proof(proof_id, decode_table(row[1]))
        pairs = build_pairings(db, candidate, ('proof', proof_id))
        db.execute('''
            INSERT INTO proofs (proof_id, candidate, pairs) VALUES (?, ?, ?)
        ''', (proof_id, json.dumps(candidate), encode_table(pairs)))
        return Proof(proof_id, pairs)


def read_proof(db, proof_id):
    row = db.execute('SELECT pairs FROM proofs WHERE proof_id = ?', (proof_id,)).fetchone()
    if row is None:
        raise Fault('unknown_proof', 404)
    return Proof(proof_id, decode_table(row[0]))
