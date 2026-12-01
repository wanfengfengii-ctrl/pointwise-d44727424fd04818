import sqlite3
from contextlib import contextmanager

from script.lines import Line, initialize_lines, read_line, save_line_head
from script.revisions import LineRevision, append_revision, initialize_revisions, read_revision
from script.sources import Fault, initialize_sources, require_string, validate_source


LANGUAGES = ('zh', 'en')


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.execute('PRAGMA foreign_keys = ON')
    return db


@contextmanager
def transaction(db):
    db.execute('BEGIN IMMEDIATE')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize_script(db):
    initialize_sources(db)
    initialize_lines(db)
    initialize_revisions(db)


def validate_language(language):
    if language not in LANGUAGES:
        raise Fault('invalid_language')
    return language


def register_line(db, line_id, language, text, source):
    line_id = require_string(line_id, 'invalid_line_id')
    language = validate_language(language)
    text = require_string(text, 'invalid_text')
    source = validate_source(source)
    with transaction(db):
        current = read_line(db, line_id)
        number = current.revision + 1 if current else 1
        revision = LineRevision(line_id, number, language, text, source)
        save_line_head(db, Line(line_id, number))
        append_revision(db, revision)
    return revision


def resolve_line(db, line_id):
    head = read_line(db, line_id)
    if head is None:
        raise Fault('unknown_line', 404)
    revision = read_revision(db, head.line_id, head.revision)
    if revision is None:
        raise RuntimeError('line head references a missing revision')
    return revision
