from edition.pairings import index_pairings_by_line
from playout.receipts import read_actuals, read_pair_actuals
from script.intake import LANGUAGES, validate_language
from script.sources import Fault


def seat_candidates(db, release):
    aired = {(record.pair.pair_id, record.line.line_id) for record in read_actuals(db, release.session_id)}
    seats = {language: [] for language in LANGUAGES}
    for pair in release.pairs:
        for line in (pair.left, pair.right):
            if (pair.pair_id, line.line_id) not in aired:
                seats[line.language].append({'pair_id': pair.pair_id, 'line': line.as_dict()})
    for candidates in seats.values():
        candidates.sort(key=lambda candidate: candidate['line']['line_id'])
    return seats


def find_seat_line(db, release, language, line_id):
    validate_language(language)
    pair = index_pairings_by_line(release.pairs).get(line_id)
    if pair is None:
        raise Fault('line_not_in_release', 404)
    if pair.line(line_id).language != language:
        raise Fault('wrong_seat')
    if any(record.line.line_id == line_id for record in read_pair_actuals(db, release.session_id, pair.pair_id)):
        raise Fault('line_already_played', 409)
    return pair
