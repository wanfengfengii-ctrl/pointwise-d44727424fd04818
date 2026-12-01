import argparse
import json
from contextlib import closing, contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

from closeout.archive import close_session, initialize_archives
from closeout.readback import get_archive
from dispatch.cues import (initialize_cues, issue_cue, mark_submitted, read_cue,
                           record_observed_outcome, validate_cue_parameters)
from dispatch.queues import seat_candidates
from dispatch.sessions import (initialize_sessions, open_session, read_session,
                               require_open_session, validate_policy)
from edition.corrections import correct, has_pending_correction, initialize_corrections
from edition.proofs import create_proof, initialize_proofs
from edition.releases import initialize_releases, publish_release, read_release
from playout.install import initialize_installations, lookup_site_outcome, settle_group
from playout.play import play_cue
from playout.receipts import get_result, initialize_receipts, read_actuals
from script.intake import connect, initialize_script, register_line, transaction, validate_language
from script.sources import Fault, require_string


def _allow_all(operation, phase, key):
    return True


@dataclass(frozen=True)
class Service:
    editorial: Path
    floor: Path
    allow: object

    @contextmanager
    def connections(self):
        with closing(connect(self.editorial)) as editor, closing(connect(self.floor)) as floor:
            yield editor, floor

    def handle(self, method, route, values):
        commands = {
            ('POST', '/lines'): _lines,
            ('POST', '/proof'): _proof,
            ('POST', '/release'): _release,
            ('GET', '/release'): _read_release,
            ('POST', '/open'): _open,
            ('POST', '/cue'): _cue,
            ('POST', '/play'): _play,
            ('GET', '/result'): _result,
            ('POST', '/correct'): _correct,
            ('GET', '/actuals'): _actuals,
            ('POST', '/close'): _close,
            ('GET', '/archive'): _archive,
        }
        command = commands.get((method, route))
        if command is None:
            raise Fault('unknown_route', 404)
        with self.connections() as (editor, floor):
            return command(self, editor, floor, values)


def initialize_service(data_dir, allow=None):
    directory = Path(data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    service = Service(directory / 'editorial.sqlite3', directory / 'floor.sqlite3', allow or _allow_all)
    with service.connections() as (editor, floor):
        with transaction(editor):
            initialize_script(editor)
            initialize_proofs(editor)
            initialize_releases(editor)
            initialize_corrections(editor)
        with transaction(floor):
            initialize_sessions(floor)
            initialize_installations(floor)
            initialize_cues(floor)
            initialize_receipts(floor)
            initialize_archives(floor)
    return service


def submit_play(floor, session_id, cue_id, line_id, language=None, allow=_allow_all):
    with transaction(floor):
        cue = read_cue(floor, session_id, cue_id)
        validate_cue_parameters(cue, line_id, language)
        if cue.observed is not None:
            return cue.observed
        mark_submitted(floor, cue)
    key = (session_id, cue_id)
    if allow('play', 'lookup', key):
        outcome = get_result(floor, *key)
        if outcome is not None:
            return record_observed_outcome(floor, cue, outcome)
    if allow('play', 'deliver', key):
        outcome = play_cue(floor, *key)
        if allow('play', 'reply', key):
            return record_observed_outcome(floor, cue, outcome)
    return dict(session_id=session_id, cue_id=cue_id, status='pending')


def resume_cue(floor, session_id, cue_id, allow=_allow_all):
    cue = read_cue(floor, session_id, cue_id)
    if cue.observed is not None:
        return cue.observed
    if cue.state == 'pending' and allow('play', 'lookup', (session_id, cue_id)):
        outcome = get_result(floor, session_id, cue_id)
        if outcome is not None:
            return record_observed_outcome(floor, cue, outcome)
    return cue.status()


def _id(values, field):
    return require_string(values.get(field), 'invalid_' + field)


def _lines(service, editor, floor, values):
    revision = register_line(editor, values.get('line_id'), values.get('language'),
                             values.get('text'), values.get('source'))
    return revision.as_dict()


def _proof(service, editor, floor, values):
    return create_proof(editor, _id(values, 'proof_id'), values.get('pairs')).as_dict()


def _release(service, editor, floor, values):
    return publish_release(editor, _id(values, 'session_id'), _id(values, 'proof_id')).as_dict()


def _read_release(service, editor, floor, values):
    return read_release(editor, _id(values, 'session_id')).as_dict()


def _open(service, editor, floor, values):
    session_id = _id(values, 'session_id')
    parallel = values.get('parallel_corrections', False)
    if not isinstance(parallel, bool):
        raise Fault('invalid_parallel_corrections')
    policy = validate_policy(values['correction_policy']) if 'correction_policy' in values else 'editorial_first'
    with transaction(editor):
        release = read_release(editor, session_id)
        session = open_session(floor, release, parallel=parallel, policy=policy if parallel else None)
        result = dict(session_id=session_id, status='open', seats=seat_candidates(floor, release))
        if session.parallel:
            result['correction_policy'] = session.policy
        return result


def _cue(service, editor, floor, values):
    language = validate_language(values.get('language'))
    with transaction(editor):
        release = read_release(editor, _id(values, 'session_id'))
        return issue_cue(floor, release, _id(values, 'cue_id'), language, _id(values, 'line_id')).as_dict()


def _play(service, editor, floor, values):
    language = validate_language(values['language']) if 'language' in values else None
    return submit_play(floor, _id(values, 'session_id'), _id(values, 'cue_id'),
                       _id(values, 'line_id'), language, service.allow)


def _result(service, editor, floor, values):
    return resume_cue(floor, _id(values, 'session_id'), _id(values, 'cue_id'), service.allow)


def _correct(service, editor, floor, values):
    session_id, correction_id = _id(values, 'session_id'), _id(values, 'correction_id')
    session = read_session(floor, session_id)
    parallel = session.parallel
    policy = session.policy or 'editorial_first'

    def lookup(group):
        key = (session_id, correction_id, group.group_id)
        if service.allow('correct', 'lookup', key):
            return lookup_site_outcome(floor, session_id, correction_id, group)
        return None

    def submit(group):
        key = (session_id, correction_id, group.group_id)
        if not service.allow('correct', 'deliver', key):
            return None
        outcome = settle_group(floor, session_id, correction_id, group, parallel=parallel)
        return outcome if service.allow('correct', 'reply', key) else None

    return correct(editor, session_id, correction_id, values.get('pairs'),
                   require_open=lambda: require_open_session(floor, session_id),
                   submit_group=submit, lookup_group=lookup,
                   parallel=parallel, policy=policy)


def _actuals(service, editor, floor, values):
    session_id = _id(values, 'session_id')
    read_session(floor, session_id)
    return {'session_id': session_id, 'actuals': [record.as_dict() for record in read_actuals(floor, session_id)]}


def _close(service, editor, floor, values):
    session_id = _id(values, 'session_id')
    # Opening, issuing, and registering corrections take the editorial lock first.
    with transaction(editor):
        if has_pending_correction(editor, session_id):
            raise Fault('correction_pending', 409)
        return close_session(editor, floor, session_id).as_dict()


def _archive(service, editor, floor, values):
    return get_archive(floor, _id(values, 'archive_id'))


def _read_http_values(handler, query):
    if handler.command == 'GET':
        fields = parse_qs(query, keep_blank_values=True)
        if any(len(values) != 1 for values in fields.values()):
            raise Fault('repeated_query_parameter')
        return {name: values[0] for name, values in fields.items()}
    try:
        size = int(handler.headers.get('Content-Length', '0'))
        if size <= 0:
            raise ValueError
        values = json.loads(handler.rfile.read(size))
    except (ValueError, RecursionError) as exc:
        raise Fault('invalid_json') from exc
    if not isinstance(values, dict):
        raise Fault('invalid_json_object')
    return values


def create_http_server(data_dir, port=0, *, allow=None):
    service = initialize_service(data_dir, allow)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def respond(self):
            try:
                target = urlsplit(self.path)
                values = _read_http_values(self, target.query)
                result = service.handle(self.command, target.path, values)
                status = 200
            except Fault as exc:
                status, result = exc.http_status, exc.as_dict()
            data = json.dumps(result, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = respond
        do_POST = respond

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


@contextmanager
def running_http(data_dir, *, allow=None):
    with create_http_server(data_dir, allow=allow) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


def request_json(base, method, route, values):
    body, headers = None, {}
    if method == 'GET' and values:
        route += '?' + urlencode(values)
    elif method == 'POST':
        body = json.dumps(values, ensure_ascii=False).encode('utf-8')
        headers = {'Content-Type': 'application/json'}
    request = Request(base + route, data=body, headers=headers, method=method)
    try:
        response = urlopen(request, timeout=10)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


def sample_inputs():
    path = Path(__file__).resolve().parents[1] / 'samples' / 'requests.json'
    return json.loads(path.read_text(encoding='utf-8'))


def _sample_expected():
    path = Path(__file__).resolve().parents[1] / 'samples' / 'expected.json'
    return json.loads(path.read_text(encoding='utf-8'))


def run_demo():
    inputs, expected = sample_inputs(), _sample_expected()
    with TemporaryDirectory(prefix='lecture-demo-') as directory, running_http(directory) as base:
        def send(method, route, **values):
            status, body = request_json(base, method, route, values)
            if status != 200:
                raise RuntimeError(f'demo {method} {route} returned {status}: {body}')
            return body

        for line in inputs['lines']:
            send('POST', '/lines', **line)
        send('POST', '/proof', proof_id='morning-proof', pairs=inputs['pairs'])
        release = send('POST', '/release', session_id='morning', proof_id='morning-proof')
        opened = send('POST', '/open', session_id='morning')
        receipts = []
        for ordinal, (line_id, language) in enumerate(inputs['delivery'], 1):
            params = dict(session_id='morning', cue_id=f'morning-{ordinal}', line_id=line_id, language=language)
            send('POST', '/cue', **params)
            played = send('POST', '/play', **params)
            result = send('GET', '/result', session_id='morning', cue_id=params['cue_id'])
            if played != result or played.get('status') != 'played':
                raise RuntimeError('demo did not retrieve the original airing receipt')
            receipts.append([played['sequence'], played['line']['line_id']])
        sealed = send('POST', '/close', session_id='morning')
        frozen = send('GET', '/archive', archive_id=sealed['archive_id'])
        if sealed != frozen:
            raise RuntimeError('demo archive readback changed')
        actual = {
            'official': [[pair['left']['line_id'], pair['right']['line_id'], pair['left']['source']['locator']]
                         for pair in release['pairs']],
            'seats': {lang: [candidate['line']['line_id'] for candidate in entries]
                      for lang, entries in opened['seats'].items()},
            'receipts': receipts,
            'archive': [[item['sequence'], item['line']['line_id'], item['pair']['left']['line_id'],
                         item['pair']['right']['line_id'], item['line']['source']['locator']]
                        for item in frozen['actuals']],
        }
        if actual != expected:
            raise RuntimeError(f'demo expected {expected!r}, received {actual!r}')
        print(json.dumps(actual, ensure_ascii=False))
        return actual


def main(argv=None):
    parser = argparse.ArgumentParser(description='青禾公益讲堂双语讲解服务')
    commands = parser.add_subparsers(dest='command', required=True)
    serve = commands.add_parser('serve')
    serve.add_argument('--data-dir', required=True, type=Path)
    serve.add_argument('--port', type=int, default=8765)
    commands.add_parser('demo')
    args = parser.parse_args(argv)
    if args.command == 'demo':
        run_demo()
        return 0
    if not 0 <= args.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    with create_http_server(args.data_dir, args.port) as server:
        print(json.dumps(dict(host='127.0.0.1', port=server.server_port)), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
