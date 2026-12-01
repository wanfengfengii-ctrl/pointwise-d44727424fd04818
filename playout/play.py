from dispatch.cues import read_cue
from playout.eligibility import check_play_eligibility
from playout.receipts import get_result, record_played, record_unplayed
from script.intake import transaction


def play_cue(db, session_id, cue_id):
    with transaction(db):
        cue = read_cue(db, session_id, cue_id)
        previous = get_result(db, session_id, cue_id)
        if previous is not None:
            return previous
        if cue.state != 'pending':
            raise RuntimeError('cue must be submitted before it reaches playout')
        eligibility = check_play_eligibility(db, cue)
        if eligibility.pair is None:
            return record_unplayed(db, cue, eligibility.reason)
        return record_played(db, cue, eligibility.pair).as_dict()
