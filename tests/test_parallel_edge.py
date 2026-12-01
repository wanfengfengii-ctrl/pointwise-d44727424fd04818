from tests.support import HttpCase

A = [["a", "d"], ["c", "b"], ["e", "f"], ["h", "i"]]
B = [["a", "g"], ["c", "d"], ["e", "i"], ["h", "f"]]
OLD = [["a", "b"], ["c", "d"], ["e", "f"], ["h", "i"]]


class Edge(HttpCase):
    def test_edges(self):
        rel = self.prepare()
        opened = self.post('/open', session_id=self.session_id)
        self.assertNotIn('correction_policy', opened)
        self.assertEqual(self.post('/open', session_id=self.session_id), opened)
        self.assertEqual(
            self.post('/open', 400, session_id='s2', parallel_corrections='yes')['error'],
            'invalid_parallel_corrections')
        self.post('/release', session_id='s2', proof_id='proof')
        p = self.post('/open', session_id='s2', parallel_corrections=True)
        self.assertEqual(p['correction_policy'], 'editorial_first')
        self.post('/release', session_id='s3', proof_id='proof')
        self.assertEqual(
            self.post('/open', 400, session_id='s3', parallel_corrections=True,
                      correction_policy='nope')['error'], 'invalid_correction_policy')
        again = self.post('/open', session_id='s2', parallel_corrections=False)
        self.assertEqual(again['correction_policy'], 'editorial_first')
        plain = self.post('/open', session_id=self.session_id, correction_policy='site_first')
        self.assertNotIn('correction_policy', plain)

        # Hold every group so both corrections stay open (incomplete).
        for cid in ('A', 'B'):
            for gid in ('a', 'e'):
                self.gate.hold('correct', ('deliver',), 's2', cid, gid)
        self.post('/correct', session_id='s2', correction_id='A', pairs=A)
        self.post('/correct', session_id='s2', correction_id='B', pairs=B)
        self.assertEqual(
            self.post('/correct', 409, session_id='s2', correction_id='C', pairs=A)['error'],
            'correction_in_progress')
        self.assertEqual(
            self.post('/correct', 409, session_id='s2', correction_id='A', pairs=B)['error'],
            'correction_parameter_conflict')
        self.assertEqual(self.post('/close', 409, session_id='s2')['error'], 'correction_pending')
        for cid in ('A', 'B'):
            for gid in ('a', 'e'):
                self.gate.release('correct', ('deliver',), 's2', cid, gid)
        self.post('/correct', session_id='s2', correction_id='A', pairs=A)
        self.post('/correct', session_id='s2', correction_id='B', pairs=B)
        sealed = self.post('/close', session_id='s2')
        self.assertTrue(sealed['archive_id'])
        self.assertEqual(
            self.post('/correct', 409, session_id='s2', correction_id='D', pairs=A)['error'],
            'session_closed')

        # Ordinary session still rejects a second correction while one is open.
        self.gate.hold('correct', ('deliver',), self.session_id, 'X', 'a')
        self.post('/correct', session_id=self.session_id, correction_id='X', pairs=A)
        self.assertEqual(
            self.post('/correct', 409, session_id=self.session_id, correction_id='Y',
                      pairs=B)['error'], 'correction_in_progress')
        self.gate.release('correct', ('deliver',), self.session_id, 'X', 'a')
