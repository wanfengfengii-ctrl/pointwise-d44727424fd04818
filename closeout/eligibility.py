from dispatch.cues import unresolved_cues
from dispatch.sessions import require_open_session
from script.sources import Fault


def check_close_eligibility(db, session_id):
    require_open_session(db, session_id)
    if unresolved_cues(db, session_id):
        raise Fault('airing_pending', 409)
