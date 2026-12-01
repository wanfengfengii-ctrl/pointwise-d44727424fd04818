import json
from dataclasses import dataclass

from script.intake import resolve_line
from script.revisions import LineRevision
from script.sources import Fault, require_string


@dataclass(frozen=True)
class Pairing:
    pair_id: str
    left: LineRevision
    right: LineRevision

    @property
    def members(self):
        return (self.left.line_id, self.right.line_id)

    def line(self, line_id):
        if line_id == self.left.line_id:
            return self.left
        if line_id == self.right.line_id:
            return self.right
        raise ValueError('line is outside the pair')

    def as_dict(self):
        return {'pair_id': self.pair_id, 'left': self.left.as_dict(), 'right': self.right.as_dict()}

    @classmethod
    def from_dict(cls, value):
        return cls(
            value['pair_id'], LineRevision.from_dict(value['left']),
            LineRevision.from_dict(value['right']),
        )


def sorted_table(pairs):
    return tuple(sorted(pairs, key=lambda pair: pair.members))


def table_data(pairs):
    return [pair.as_dict() for pair in pairs]


def table_from_data(values):
    return tuple(Pairing.from_dict(value) for value in values)


def encode_table(pairs):
    return json.dumps(table_data(pairs), ensure_ascii=False)


def decode_table(value):
    return table_from_data(json.loads(value))


def build_pairings(db, candidate, origin, previous=()):
    if not isinstance(candidate, list):
        raise Fault('invalid_pairs')
    by_members = {frozenset(pair.members): pair for pair in previous}
    used = set()
    built = []
    for ordinal, entry in enumerate(candidate):
        if not isinstance(entry, list) or len(entry) != 2:
            raise Fault('invalid_pair')
        first, second = (require_string(value, 'invalid_line_id') for value in entry)
        members = frozenset((first, second))
        if len(members) != 2 or used.intersection(members):
            raise Fault('reused_line')
        used.update(members)
        pair = by_members.get(members)
        if pair is None:
            left, right = resolve_line(db, first), resolve_line(db, second)
            if left.language == right.language:
                raise Fault('same_language_pair')
            if left.language == 'en':
                left, right = right, left
            pair_id = json.dumps([*origin, ordinal], separators=(',', ':'))
            pair = Pairing(pair_id, left, right)
        built.append(pair)
    return sorted_table(built)


def index_pairings_by_line(pairs):
    return {line_id: pair for pair in pairs for line_id in pair.members}


@dataclass(frozen=True)
class PairChange:
    lines: tuple[str, ...]
    before: tuple[Pairing, ...]
    after: tuple[Pairing, ...]

    @property
    def group_id(self):
        return self.lines[0]

    def as_dict(self):
        return {'lines': list(self.lines), 'before': table_data(self.before), 'after': table_data(self.after)}

    @classmethod
    def from_dict(cls, value):
        return cls(tuple(value['lines']), table_from_data(value['before']), table_from_data(value['after']))

    def outcome(self, status, basis=None):
        pairs = self.after if status == 'applied' else self.before
        result = dict(group_id=self.group_id, lines=list(self.lines), status=status,
                      pairs=table_data(pairs))
        if basis is not None:
            result['basis'] = basis
        return result

    def affected(self, table):
        members = set(self.lines)
        return tuple(pair for pair in table if members.intersection(pair.members))

    def replace(self, table, pairs):
        remaining = set(self.affected(table))
        return sorted_table([*(pair for pair in table if pair not in remaining), *pairs])


def changed_groups(before, after):
    unchanged = {pair.pair_id for pair in before} & {pair.pair_id for pair in after}
    old = index_pairings_by_line(pair for pair in before if pair.pair_id not in unchanged)
    new = index_pairings_by_line(pair for pair in after if pair.pair_id not in unchanged)
    unseen = old.keys() | new.keys()
    groups = []
    while unseen:
        stack = [min(unseen)]
        members, outgoing, incoming = set(), set(), set()
        while stack:
            line_id = stack.pop()
            if line_id in members:
                continue
            members.add(line_id)
            for index, pairs in ((old, outgoing), (new, incoming)):
                pair = index.get(line_id)
                if pair is not None and pair not in pairs:
                    pairs.add(pair)
                    stack.extend(pair.members)
        unseen.difference_update(members)
        groups.append(PairChange(tuple(sorted(members)), sorted_table(outgoing), sorted_table(incoming)))
    return tuple(groups)
