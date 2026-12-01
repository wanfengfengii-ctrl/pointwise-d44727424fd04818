from playout.receipts import read_actuals
from script.revisions import read_revision


def assemble_archive(editor, floor, session_id):
    details = []
    records = sorted(read_actuals(floor, session_id), key=lambda record: record.sequence)
    for record in records:
        pair = record.pair.as_dict()
        for name, frozen in (('left', record.pair.left), ('right', record.pair.right)):
            revision = read_revision(editor, frozen.line_id, frozen.revision)
            if revision != frozen:
                raise RuntimeError('airing references an unavailable frozen revision')
            pair[name] = revision.as_dict()
        detail = record.as_dict()
        detail['pair'] = pair
        detail['line'] = pair['left' if record.line.language == 'zh' else 'right']
        details.append(detail)
    return details
