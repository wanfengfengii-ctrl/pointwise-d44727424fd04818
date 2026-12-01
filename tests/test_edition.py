from tests.support import HttpCase, endpoints, scenario


class EditionTests(HttpCase):
    def test_equal_text_distinct_sources(self):
        release = self.prepare(opened=False)
        lefts = [pair['left'] for pair in release['pairs'][:2]]
        expected = [['a', '请往前看', '书架'], ['c', '请往前看', '楼梯']]
        official = [[line['line_id'], line['text'], line['source']['locator']] for line in lefts]
        self.assertEqual(official, expected)
        opened = self.post('/open', session_id=self.session_id)
        candidates = [entry['line'] for entry in opened['seats']['zh'][:2]]
        downstream = [[line['line_id'], line['text'], line['source']['locator']] for line in candidates]
        self.assertEqual(downstream, expected)
        scenario('v1.same_text_origins', {'proof_pairs': [['a', 'b'], ['c', 'd'], ['e', 'f'], ['h', 'i']],
                                         'same_text': '请往前看'},
                 expected, official, expected, downstream,
                 ['script/intake.py', 'edition/pairings.py', 'edition/releases.py', 'dispatch/queues.py'],
                 'Read the independently specified bookcase and stairs locators for a and c in the sample.')

    def test_revision_snapshot(self):
        pairs = self.load_lines()
        proof = self.post('/proof', proof_id='proof', pairs=pairs)
        revision = self.post('/lines', line_id='a', language='zh', text='请看新展品',
                             source={'document': '下午稿', 'locator': '展台'})
        self.assertEqual(revision['revision'], 2)
        self.assertEqual(self.post('/proof', proof_id='proof', pairs=pairs), proof)
        release = self.post('/release', session_id=self.session_id, proof_id='proof')
        self.assertEqual(release['pairs'][0]['left']['revision'], 1)
        self.assertEqual(release['pairs'][0]['left']['source']['locator'], '书架')
        self.post('/open', session_id=self.session_id)
        actual = self.play(self.issue('old-a', 'a', 'zh'))['line']
        self.assertEqual([actual['revision'], actual['text'], actual['source']['locator']], [1, '请往前看', '书架'])

    def test_duplicate_line_rejected(self):
        self.prepare(opened=False)
        expected = [['a', 'b'], ['c', 'd'], ['e', 'f'], ['h', 'i']]
        for pairs, code, error in (
            ([['a', 'b'], ['c', 'b']], 400, 'reused_line'),
            ([['a', 'c']], 400, 'same_language_pair'),
            ([['a', 'missing']], 404, 'unknown_line'),
        ):
            with self.subTest(error=error):
                rejected = self.post('/proof', code, proof_id='invalid', pairs=pairs)
                self.assertEqual(rejected['error'], error)
                failed = self.post('/release', 404, session_id='rejected', proof_id='invalid')
                self.assertEqual(failed['error'], 'unknown_proof')
                self.assertEqual(endpoints(self.official()), expected)

    def test_invalid_registration_keeps_line_head(self):
        self.load_lines()
        for params, error in (
            ({'language': 'fr', 'source': {'document': 'x', 'locator': 'L'}}, 'invalid_language'),
            ({'language': 'zh', 'source': {'document': 'x', 'locator': ' '}}, 'invalid_source'),
        ):
            result = self.post('/lines', 400, line_id='a', text='Changed', **params)
            self.assertEqual(result['error'], error)
        proof = self.post('/proof', proof_id='after', pairs=[['b', 'a']])
        self.assertEqual(endpoints(proof['pairs']), [['a', 'b']])
        self.assertEqual(proof['pairs'][0]['left']['revision'], 1)
