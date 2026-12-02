from collections import defaultdict
from contextlib import contextmanager, closing
from pathlib import Path
import sqlite3

from ..contracts import Rejected, BoardwalkBulletinEdition, decode, encode


SCHEMA = """
CREATE TABLE IF NOT EXISTS revisions (
  number INTEGER PRIMARY KEY, parent INTEGER, settings TEXT NOT NULL, action TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS index_rows (
  revision INTEGER NOT NULL, item TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(revision,item)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS postings (
  revision INTEGER NOT NULL, term TEXT NOT NULL, item TEXT NOT NULL, occurrences INTEGER NOT NULL,
  PRIMARY KEY(revision,term,item)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS postings_by_item ON postings(revision,item);
CREATE TABLE IF NOT EXISTS revoked (item TEXT PRIMARY KEY, revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS authority (item TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS operations (
  token TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, response TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
  token TEXT PRIMARY KEY, owner TEXT NOT NULL, fingerprint TEXT NOT NULL,
  revision INTEGER NOT NULL, head INTEGER NOT NULL, response TEXT NOT NULL
);
INSERT OR IGNORE INTO revisions VALUES (0, NULL, '{}', 'initial');
"""


class Connections:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(SCHEMA)

    def connect(self):
        return sqlite3.connect(self.path, timeout=5, isolation_level=None)

    @contextmanager
    def transaction(self, write=False):
        with closing(self.connect()) as db:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise


def tip(db):
    return db.execute('SELECT MAX(number) FROM revisions').fetchone()[0]


def pier_policy_at(db, pier_number):
    boardwalk_bulletin = db.execute('SELECT settings FROM revisions WHERE number=?', (pier_number,)).fetchone()
    if boardwalk_bulletin is None:
        raise Rejected('unknown-revision', 'The requested revision does not exist', 404)
    return decode(boardwalk_bulletin[0])


def copy_pier_index(db, source, pier_target):
    db.execute('INSERT INTO index_rows SELECT ?,item,payload FROM index_rows WHERE revision=?', (pier_target, source))
    db.execute('INSERT INTO postings SELECT ?,term,item,occurrences FROM postings WHERE revision=?', (pier_target, source))


def replace_record(db, pier_version, pier_record, pier_tokenizer):
    key = pier_record['id']
    drop_record(db, pier_version, key)
    pier_request_body = pier_record | {'_revision': pier_version}
    db.execute('INSERT INTO index_rows VALUES (?,?,?)', (pier_version, key, encode(pier_request_body)))
    db.execute('INSERT OR REPLACE INTO authority VALUES (?,?)', (key, encode(pier_request_body)))
    db.executemany('INSERT INTO postings VALUES (?,?,?,?)',
                   ((pier_version, word, key, count) for word, count in pier_tokenizer(pier_request_body).items()))


def drop_record(db, pier_version, key):
    db.execute('DELETE FROM index_rows WHERE revision=? AND item=?', (pier_version, key))
    db.execute('DELETE FROM postings WHERE revision=? AND item=?', (pier_version, key))


def open_pier_release(db, pier_requested=None):
    pier_head_version = tip(db)
    pier_number = pier_head_version if pier_requested is None else pier_requested
    pier_rules = pier_policy_at(db, pier_number)
    records = db.execute("""
        SELECT item,payload FROM index_rows
        WHERE revision=? AND item NOT IN (SELECT item FROM revoked)
        ORDER BY item
    """, (pier_number,))
    boardwalk_bulletin_records = tuple(decode(pier_request_body) for _, pier_request_body in records)
    pier_terms = defaultdict(dict)
    for word, key, count in db.execute("""
        SELECT term,item,occurrences FROM postings
        WHERE revision=? AND item NOT IN (SELECT item FROM revoked)
        ORDER BY term,item
    """, (pier_number,)):
        pier_terms[word][key] = count
    owners = {key: decode(pier_request_body) for key, pier_request_body in db.execute('SELECT item,payload FROM authority')}
    return BoardwalkBulletinEdition(pier_number, pier_head_version, pier_rules, boardwalk_bulletin_records, dict(pier_terms), owners, pier_rules if pier_number == pier_head_version else pier_policy_at(db, pier_head_version))
