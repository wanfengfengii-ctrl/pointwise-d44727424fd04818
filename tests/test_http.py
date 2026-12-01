from urllib.error import HTTPError
from urllib.request import Request, urlopen

from tests.support import HttpCase, endpoints


class HttpTests(HttpCase):
    def test_session_errors_and_original_ticket_scope(self):
        unknown = self.post('/open', 404, session_id='missing')
        self.assertEqual(unknown['error'], 'unknown_release')
        self.prepare(opened=False)
        self.assertEqual(self.post('/close', 409, session_id=self.session_id)['error'], 'session_not_open')
        opened = self.post('/open', session_id=self.session_id)
        self.assertEqual(opened, self.post('/open', session_id=self.session_id))
        wrong = self.post('/cue', 400, session_id=self.session_id, cue_id='seat', line_id='a', language='en')
        self.assertEqual(wrong['error'], 'wrong_seat')
        issued = self.issue('seat', 'a', 'zh')
        self.post('/release', session_id='second', proof_id='proof')
        self.post('/open', session_id='second')
        moved = self.post('/cue', 409, session_id='second', cue_id='seat', line_id='a', language='zh')
        self.assertEqual(moved['error'], 'cue_session_conflict')
        self.assertEqual(self.play({**issued, 'session_id': 'second'}, 409)['error'], 'cue_session_conflict')
        self.assertEqual(self.get('/actuals', session_id='second')['actuals'], [])
        self.assertEqual(self.play(issued)['sequence'], 1)
        self.assertEqual(endpoints(self.official()), [['a', 'b'], ['c', 'd'], ['e', 'f'], ['h', 'i']])

    def test_invalid_json_and_unknown_route(self):
        req = Request(self.base + '/lines', data=b'{', method='POST', headers={'Content-Type': 'application/json'})
        with self.assertRaises(HTTPError) as rejected:
            urlopen(req, timeout=5)
        with rejected.exception as response:
            self.assertEqual(response.code, 400)
            self.assertIn(b'invalid_json', response.read())
        self.assertEqual(self.get('/missing', 404)['error'], 'unknown_route')
