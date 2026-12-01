from closeout.archive import read_archive_snapshot
from script.sources import Fault


def get_archive(db, archive_id):
    item = read_archive_snapshot(db, archive_id)
    if item is None:
        raise Fault('unknown_archive', 404)
    return item.as_dict()
