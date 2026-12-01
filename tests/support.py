import json
import subprocess
import sys
import unittest
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Thread

from dispatch.queries import request_json, running_http, sample_inputs


class ExchangeGate:
    def __init__(self):
        self.held = set()

    def __call__(self, operation, phase, key):
        return (operation, phase, *key) not in self.held

    def hold(self, operation, phases, *key):
        self.held.update((operation, phase, *key) for phase in phases)

    def release(self, operation, phases, *key):
        for phase in phases:
            self.held.discard((operation, phase, *key))


def endpoints(pairs):
    return [[pair['left']['line_id'], pair['right']['line_id']] for pair in pairs]


def actual_order(actuals):
    return [[item['sequence'], item['line']['line_id']] for item in actuals]


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    print('POINTWISE_SCENARIO ' + json.dumps(dict(
        case_id=case_id, input=inputs, expected=expected, actual=actual,
        downstream_expected=downstream_expected, downstream_actual=downstream_actual,
        code_paths=code_paths, oracle=oracle,
    ), ensure_ascii=False, sort_keys=True))


class HttpCase(unittest.TestCase):
    session_id = 'talk'

    def setUp(self):
        directory = TemporaryDirectory(prefix='lecture-tests-')
        self.addCleanup(directory.cleanup)
        self.data_dir = Path(directory.name)
        self.gate = ExchangeGate()
        self.reactor = None
        self.process = None
        self.addCleanup(self.stop)
        self.start()

    def start(self, *, process=False):
        if not process:
            self.reactor = running_http(self.data_dir, allow=self.gate)
            self.base = self.reactor.__enter__()
            return
        root = Path(__file__).resolve().parents[1]
        self.process = subprocess.Popen(
            [sys.executable, '-B', '-m', 'dispatch.queries', 'serve', '--data-dir', str(self.data_dir), '--port', '0'],
            cwd=root, stdout=subprocess.PIPE, text=True,
        )
        ready = Queue()
        reader = Thread(target=lambda: ready.put(self.process.stdout.readline()), daemon=True)
        reader.start()
        try:
            announcement = ready.get(timeout=15)
        except Empty as exc:
            raise AssertionError('service did not announce its HTTP address') from exc
        if not announcement:
            raise AssertionError(f'service exited before readiness: {self.process.poll()}')
        self.base = f"http://127.0.0.1:{json.loads(announcement)['port']}"
        reader.join(timeout=1)

    def stop(self):
        if self.reactor is not None:
            self.reactor.__exit__(None, None, None)
            self.reactor = None
        if self.process is not None:
            child, self.process = self.process, None
            try:
                if child.poll() is None:
                    child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
            finally:
                child.stdout.close()

    def restart(self, *, process=True):
        self.stop()
        self.start(process=process)

    def call(self, method, route, code, **values):
        status, result = request_json(self.base, method, route, values)
        self.assertEqual(status, code, (method, route, result))
        return result

    def post(self, route, code=200, **values):
        return self.call('POST', route, code, **values)

    def get(self, route, code=200, **values):
        return self.call('GET', route, code, **values)

    def load_lines(self, extra_pairs=0):
        sample = sample_inputs()
        for line in sample['lines']:
            self.post('/lines', **line)
        pairs = sample['pairs']
        for index in range(extra_pairs):
            left, right = f'k{index}', f'm{index}'
            self.post('/lines', line_id=left, language='zh', text=f'讲台说明 {index}',
                      source={'document': '晨场导览稿', 'locator': f'讲台 {index}'})
            self.post('/lines', line_id=right, language='en', text=f'Lectern note {index}',
                      source={'document': 'Morning guide', 'locator': f'Lectern {index}'})
            pairs.append([left, right])
        return pairs

    def prepare(self, *, opened=True, extra_pairs=0):
        pairs = self.load_lines(extra_pairs)
        self.post('/proof', proof_id='proof', pairs=pairs)
        release = self.post('/release', session_id=self.session_id, proof_id='proof')
        if opened:
            self.post('/open', session_id=self.session_id)
        return release

    def issue(self, cue_id, line_id, language):
        return self.post('/cue', session_id=self.session_id, cue_id=cue_id, line_id=line_id, language=language)

    def play(self, cue, code=200):
        fields = {key: cue[key] for key in ('session_id', 'cue_id', 'line_id', 'language')}
        return self.post('/play', code, **fields)

    def result(self, cue_id, code=200):
        return self.get('/result', code, session_id=self.session_id, cue_id=cue_id)

    def actuals(self):
        return self.get('/actuals', session_id=self.session_id)['actuals']

    def official(self):
        return self.get('/release', session_id=self.session_id)['pairs']
