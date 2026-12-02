from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from os import getenv
from secrets import compare_digest
from threading import BoundedSemaphore
from urllib.parse import urlsplit

from .contracts import BoardwalkBulletinReader, Rejected, RelayStationCredential, decode, encode, identifier, words
from .portal import PIER_LOOKUP
from .sync_relay import ACK_PATH, FETCH_PATH, READBACK_PATH

PIER_PUBLISH = '/api/releases'
PIER_REVERT = '/api/rollbacks'
RELAY_POSTS = (FETCH_PATH, ACK_PATH, READBACK_PATH)


class Credentials:
    def __init__(self, operator, readers, stations=()):
        self.operator = operator
        self.readers = readers
        self.stations = tuple(stations)

    @classmethod
    def from_environment(cls):
        admin = getenv('SERVICE_ADMIN_KEY', '')
        configured = decode(getenv('SERVICE_ACCOUNTS') or '{}')
        if not isinstance(configured, dict) or not admin.isascii():
            raise ValueError('invalid service credentials')
        accounts = []
        for key, details in configured.items():
            if len(key) == 0 or not key.isascii() or key == admin or not isinstance(details, dict):
                raise ValueError('malformed reader configuration')
            roles = words(details.get('roles', []), 'roles')
            accounts.append((key, BoardwalkBulletinReader(identifier(details.get('subject'), 'subject'), roles)))
        station_tokens = decode(getenv('SERVICE_STATION_KEYS') or '{}')
        if not isinstance(station_tokens, dict):
            raise ValueError('malformed station configuration')
        stations = []
        for key, station in station_tokens.items():
            if len(key) == 0 or not key.isascii() or key == admin or not isinstance(station, str) or not station.strip():
                raise ValueError('malformed station configuration')
            stations.append((key, identifier(station, 'station')))
        return cls(admin, tuple(accounts), tuple(stations))

    def authenticate(self, message):
        values = message.get_all('Authorization', [])
        if len(values) == 0:
            return BoardwalkBulletinReader()
        parts = values[0].split()
        if len(values) == 1 and len(parts) == 2 and parts[0].lower() == 'bearer' and parts[1].isascii():
            if self.operator and compare_digest(parts[1], self.operator):
                return BoardwalkBulletinReader(subject='release-desk', administrator=True)
            compatible = (reader for configured, reader in self.readers if compare_digest(configured, parts[1]))
            first = next(compatible, None)
            if first is not None:
                return first
            station_match = (station for configured, station in self.stations if compare_digest(configured, parts[1]))
            bound_station = next(station_match, None)
            if bound_station is not None:
                return RelayStationCredential(bound_station)
        raise Rejected('invalid-token', 'Unknown reader or operator key', 401)


def routes():
    return dict(GET=['/healthz', '/routes'], POST=[PIER_LOOKUP, PIER_PUBLISH, PIER_REVERT, *RELAY_POSTS])


def pier_payload(request):
    if request.headers.get('Transfer-Encoding') or request.headers.get_all('Content-Length', []) == []:
        raise Rejected('body-length-required', 'Byte length is required', 411)
    lengths = request.headers.get_all('Content-Length')
    if len(lengths) > 1:
        raise Rejected('body-length-required', 'Duplicate length headers are unsupported', 411)
    if not lengths[0].isascii() or not lengths[0].isdecimal():
        raise Rejected('invalid-body-length', 'Non-numeric request length', 400)
    limit = int(lengths[0])
    if limit == 0 or limit > (2 << 20):
        raise Rejected('body-too-large', 'Unsupported request length', 413)
    if request.headers.get_content_type() != 'application/json':
        raise Rejected('json-required', 'JSON content type expected', 415)
    block = request.rfile.read(limit)
    if len(block) < limit:
        raise Rejected('incomplete-body', 'Data ended before the declared length', 400)
    try:
        return decode(block.decode('utf-8'))
    except Rejected:
        raise
    except (ValueError, RecursionError) as exc:
        raise Rejected('invalid-json', 'Could not decode this JSON document', 400) from exc


def make_server(portal, host='127.0.0.1', port=0, credentials=None):
    authority = credentials or Credentials.from_environment()
    capacity = BoundedSemaphore(32)
    mutations = {PIER_PUBLISH: portal.pier_registry.publish, PIER_REVERT: portal.pier_registry.rollback}
    relay_calls = {
        FETCH_PATH: portal.relay.fetch,
        ACK_PATH: portal.relay.acknowledge,
        READBACK_PATH: portal.relay.readback,
    }

    class Request(BaseHTTPRequestHandler):
        def _finish(self, pier_number, document):
            pier_response = encode(document).encode('utf-8')
            self.send_response(pier_number)
            self.send_header('Cache-Control', 'private, no-store')
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(pier_response)))
            self.end_headers()
            self.wfile.write(pier_response)

        def _request(self):
            if not capacity.acquire(blocking=False):
                self._finish(503, dict(error='request-limit', message='Please retry shortly'))
                return
            try:
                path = urlsplit(self.path).path
                if path not in routes().get(self.command, []):
                    raise Rejected('unknown-route', 'The resource is unavailable', 404)
                owner = authority.authenticate(self.headers)
                if self.command == 'POST':
                    if path in mutations and not owner.administrator:
                        raise Rejected('operator-required', 'Publication changes require operator access', 403)
                    if path in RELAY_POSTS and not isinstance(owner, RelayStationCredential):
                        raise Rejected('station-required', 'Relay synchronisation requires a station token', 403)
                    values = pier_payload(self)
                    if path == PIER_LOOKUP:
                        pier_result = portal.search(values, owner)
                    elif path in relay_calls:
                        pier_result = relay_calls[path](values)
                    else:
                        pier_result = mutations[path](values)
                else:
                    pier_result = portal.health() if path == '/healthz' else dict(routes=routes())
                self._finish(200, pier_result)
            except Rejected as complaint:
                self._finish(complaint.status, dict(error=complaint.code, message=str(complaint)))
            except TimeoutError:
                self._finish(408, dict(error='request-timeout', message='The HTTP request timed out'))
            finally:
                capacity.release()

        do_GET = _request
        do_POST = _request

        def setup(self):
            self.request.settimeout(10)
            super().setup()

    return ThreadingHTTPServer((host, port), Request)
