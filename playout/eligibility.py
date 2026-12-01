from dataclasses import dataclass

from dispatch.sessions import require_open_session
from edition.pairings import Pairing
from playout.install import read_installed_pair
from playout.receipts import read_pair_actuals


@dataclass(frozen=True)
class PlayEligibility:
    pair: Pairing | None
    reason: str | None = None


def check_play_eligibility(db, cue):
    require_open_session(db, cue.session_id)
    installed = read_installed_pair(db, cue.session_id, cue.line_id)
    if installed is None or installed.pair_id != cue.pair.pair_id:
        return PlayEligibility(None, 'stale_pair')
    actuals = read_pair_actuals(db, cue.session_id, installed.pair_id)
    if any(record.line.language == cue.language for record in actuals):
        return PlayEligibility(None, 'already_played')
    return PlayEligibility(installed)
