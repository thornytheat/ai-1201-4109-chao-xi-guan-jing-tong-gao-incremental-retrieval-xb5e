from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

from .contracts import BoardwalkBulletinReader, Rejected, decode
from .portal import PIER_EXPOSURE_ENABLED, BoardwalkBulletinDesk, TITLE
from .server import make_server, routes
from .sync_relay import HttpRelayTransport, LocalRelayTransport, RelayStation

DEFAULT_BOOK = 'sample_data/field_catalog.json'


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def demo(name):
    bundle = decode(Path(name).read_text(encoding='utf-8'))
    with TemporaryDirectory(prefix='catalog-tour-') as workspace:
        portal = BoardwalkBulletinDesk(Path(workspace) / 'tour.sqlite')
        actor = BoardwalkBulletinReader('walkthrough', tuple(bundle.get('demo_roles', ['public'])))
        pier_initial = portal.seed(name)
        request = bundle['request']
        normal = portal.search(request | {'request_id': 'try-before'}, actor)
        incident = portal.pier_registry.publish(bundle['incident'])
        degraded = portal.search(request | {'request_id': 'try-during'}, actor)
        rewind = portal.pier_registry.rollback({'base': incident['revision'], 'operation_id': 'demo-restore', 'to': pier_initial['revision']})
        recovered = portal.search(request | {'request_id': 'try-after'}, actor)
        return {'initial': pier_initial, 'normal': normal, 'incident': incident,
                'degraded': degraded, 'rollback': rewind, 'recovered': recovered}


def arguments():
    parser = ArgumentParser(description=TITLE)
    parser.add_argument('--db', default='var/catalog.sqlite', help='SQLite state file')
    parser.add_argument('--subject', default='local-reader', help='trusted local caller identity')
    parser.add_argument('--role', action='append', default=[], help='trusted local caller role (repeatable)')
    sub = parser.add_subparsers(dest='command', required=True)
    for verb in ('request', 'publish', 'rollback') + (('exposure',) if PIER_EXPOSURE_ENABLED else ()):
        sub.add_parser(verb).add_argument('input', help='JSON path, or - for stdin')
    for verb in ('seed', 'demo'):
        sub.add_parser(verb).add_argument('--sample', default=DEFAULT_BOOK)
    sub.add_parser('health')
    sub.add_parser('routes')
    relay = sub.add_parser('relay', help='run a relay station synchronisation cycle')
    relay.add_argument('station', help='stable relay station identifier')
    relay.add_argument('--station-db', help='durable station state file (defaults alongside --db)')
    relay.add_argument('--origin', help='remote relay base URL; defaults to an in-process transport')
    relay.add_argument('--token', help='station bearer token used with --origin')
    relay.add_argument('--bay', action='append', default=[], help='limit the recheck scope to this bay (repeatable)')
    serve = sub.add_parser('serve')
    serve.add_argument('--host', default='127.0.0.1')
    serve.add_argument('--port', type=int, default=8080)
    serve.add_argument('--seed', help='publish the sample data before serving')
    return parser.parse_args()


def main():
    args = arguments()
    try:
        if args.command == 'demo':
            emit(demo(args.sample))
            return 0
        if args.command == 'routes':
            emit(routes())
            return 0
        api = BoardwalkBulletinDesk(args.db)
        actor = BoardwalkBulletinReader(args.subject, tuple(args.role) or ('public',))
        if args.command == 'serve':
            if args.seed and not api.health()['release']:
                api.seed(args.seed)
            with make_server(api, args.host, args.port) as server:
                print(f'listening at {args.host}:{server.server_port}', flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
            return 0
        if args.command == 'seed':
            emit(api.seed(args.sample))
        elif args.command == 'health':
            emit(api.health())
        elif args.command == 'relay':
            station_db = args.station_db or str(Path(args.db).with_name(f'relay-{args.station}.sqlite'))
            if args.origin:
                if not args.token:
                    raise Rejected('station-token-required', '--origin requires a station --token')
                transport = HttpRelayTransport(args.origin, args.token)
            else:
                transport = LocalRelayTransport(api.relay)
            station = RelayStation(station_db, args.station, transport)
            emit(station.synchronize(args.bay))
        else:
            pier_request_body = decode(sys.stdin.read() if args.input == '-' else Path(args.input).read_text(encoding='utf-8'))
            handlers = {'request': lambda: api.search(pier_request_body, actor), 'publish': lambda: api.pier_registry.publish(pier_request_body),
                        'rollback': lambda: api.pier_registry.rollback(pier_request_body), 'exposure': lambda: api.pier_registry.exposure(pier_request_body)}
            emit(handlers[args.command]())
    except Rejected as write_harbor_notices:
        print(json.dumps({'error': write_harbor_notices.code, 'message': str(write_harbor_notices)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, ValueError) as write_harbor_notices:
        print(json.dumps({'error': 'local-input-error', 'message': str(write_harbor_notices)}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
