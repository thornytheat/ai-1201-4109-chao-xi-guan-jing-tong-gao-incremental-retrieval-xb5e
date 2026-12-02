
from ..contracts import Rejected, decode, encode, identifier, integer, object_value
from .contracts import BoardwalkBulletinAmendment, pier_fingerprint
from .index_storage import Connections, drop_record, copy_pier_index, open_pier_release, replace_record, pier_policy_at, tip


def check_pier_base(expected_pier_version, current_pier):
    if expected_pier_version != current_pier:
        raise Rejected('stale-base', f'amendment based on {expected_pier_version}; current revision is {current_pier}', 409)


def previous_operation(db, pier_token, digest):
    boardwalk_bulletin = db.execute('SELECT fingerprint,response FROM operations WHERE token=?', (pier_token,)).fetchone()
    if boardwalk_bulletin is not None and boardwalk_bulletin[0] != digest:
        raise Rejected('operation-id-in-use', 'operation_id was used for a different change', 409)
    return decode(boardwalk_bulletin[1]) if boardwalk_bulletin else None


class BoardwalkBulletinRegister:
    def __init__(self, path, pier_tokenizer, *, retire_boardwalk_bulletin_withdrawals=False, validate=None):
        self.pier_connections = Connections(path)
        self.pier_tokenizer = pier_tokenizer
        self.retire_boardwalk_bulletin_withdrawals = retire_boardwalk_bulletin_withdrawals
        self.validate = validate

    def current_pier(self):
        with self.pier_connections.transaction() as db:
            return tip(db)

    def pier_snapshot(self, pier_edition_id=None):
        with self.pier_connections.transaction() as db:
            return open_pier_release(db, pier_edition_id)

    def publish(self, pier_request_body):
        change = BoardwalkBulletinAmendment.from_body(pier_request_body)
        digest = pier_fingerprint(['publish', pier_request_body])
        with self.pier_connections.transaction(write=True) as db:
            repeated = previous_operation(db, change.operation_id, digest)
            if repeated is not None:
                return repeated
            current_pier = tip(db)
            check_pier_base(change.pier_version, current_pier)
            pier_number = current_pier + 1
            for boardwalk_bulletin in change.upserts:
                if db.execute('SELECT 1 FROM revoked WHERE item=?', (boardwalk_bulletin['id'],)).fetchone():
                    raise Rejected('record-revoked', 'a permanently withdrawn identifier cannot be reused', 409)
            pier_rules = pier_policy_at(db, current_pier) | change.pier_rules
            if self.validate is not None:
                self.validate(pier_rules)
            copy_pier_index(db, current_pier, pier_number)
            for boardwalk_bulletin in change.upserts:
                replace_record(db, pier_number, boardwalk_bulletin, self.pier_tokenizer)
            for key in (*change.withdrawals, *change.revocations):
                drop_record(db, pier_number, key)
            retire = (*change.revocations, *change.withdrawals) if self.retire_boardwalk_bulletin_withdrawals else change.revocations
            db.executemany('INSERT OR IGNORE INTO revoked VALUES (?,?)', ((key, pier_number) for key in retire))
            pier_counts = {'upserted': len(change.upserts), 'withdrawn': len(change.withdrawals), 'retired': len(retire)}
            db.execute('INSERT INTO revisions VALUES (?,?,?,?)', (pier_number, current_pier, encode(pier_rules), 'publish'))
            return self._operation(db, change.operation_id, digest, pier_number, current_pier, pier_counts)

    def rollback(self, pier_request_body):
        pier_request_body = object_value(pier_request_body, 'rollback')
        if set(pier_request_body) != {'base', 'operation_id', 'to'}:
            raise Rejected('invalid-rollback', 'rollback requires base, operation_id and to')
        pier_operation = identifier(pier_request_body['operation_id'], 'operation_id')
        base = integer(pier_request_body['base'], 'base')
        pier_target = integer(pier_request_body['to'], 'to', 1)
        digest = pier_fingerprint(['rollback', pier_request_body])
        with self.pier_connections.transaction(write=True) as db:
            repeated = previous_operation(db, pier_operation, digest)
            if repeated is not None:
                return repeated
            open_pier_transaction = tip(db)
            check_pier_base(base, open_pier_transaction)
            pier_rules = pier_policy_at(db, pier_target)
            if pier_target >= open_pier_transaction:
                raise Rejected('invalid-rollback', 'rollback requires an earlier revision')
            next_pier_version = open_pier_transaction + 1
            copy_pier_index(db, pier_target, next_pier_version)
            db.execute('INSERT INTO revisions VALUES (?,?,?,?)', (next_pier_version, pier_target, encode(pier_rules), 'rollback'))
            return self._operation(db, pier_operation, digest, next_pier_version, pier_target, {'rollback_from': open_pier_transaction})

    @staticmethod
    def _operation(db, pier_token, digest, pier_number, parent, details):
        pier_response = {'revision': pier_number, 'parent': parent} | details
        db.execute('INSERT INTO operations VALUES (?,?,?)', (pier_token, digest, encode(pier_response)))
        return pier_response

    def decide(self, observation_booking_need, pier_request_body, evaluate_pier):
        owner = observation_booking_need.actor.owner_key
        pier_payload = pier_fingerprint(pier_request_body)
        with self.pier_connections.transaction(write=True) as db:
            pier_edition = open_pier_release(db, observation_booking_need.pier_edition_id)
            if not pier_edition.pier_edition_id:
                raise Rejected('catalog-empty', 'load a publication first', 503)
            prior_pier_entry = db.execute('SELECT owner,fingerprint,head,response FROM decisions WHERE token=?',
                                  (observation_booking_need.pier_token,)).fetchone()
            if prior_pier_entry:
                if prior_pier_entry[:3] != (owner, pier_payload, pier_edition.pier_head_version):
                    raise Rejected('decision-id-in-use', 'choose a new request_id', 409)
                return decode(prior_pier_entry[3])
            prior_pier_receipt = None
            if observation_booking_need.previous:
                boardwalk_bulletin = db.execute('SELECT response FROM decisions WHERE token=? AND owner=?',
                                 (observation_booking_need.previous, owner)).fetchone()
                prior_pier_receipt = decode(boardwalk_bulletin[0]) if boardwalk_bulletin else None
            pier_reply = evaluate_pier(pier_edition, None, prior_pier_receipt)
            db.execute('INSERT INTO decisions VALUES (?,?,?,?,?,?)',
                       (observation_booking_need.pier_token, owner, pier_payload, pier_edition.pier_edition_id, pier_edition.pier_head_version, encode(pier_reply)))
        return pier_reply
