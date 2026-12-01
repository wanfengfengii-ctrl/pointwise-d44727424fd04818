from tests.support import HttpCase, actual_order, scenario


class CloseoutTests(HttpCase):
    def test_unconfirmed_airing_blocks_close(self):
        self.prepare()
        self.play(self.issue('a', 'a', 'zh'))
        unsubmitted = self.issue('untouched', 'h', 'zh')
        b = self.issue('b', 'b', 'en')
        self.gate.hold('play', ('reply', 'lookup'), self.session_id, 'b')
        self.assertEqual(self.play(b)['status'], 'pending')
        self.assertEqual(actual_order(self.actuals()), [[1, 'a'], [2, 'b']])
        rejected = self.post('/close', 409, session_id=self.session_id)
        self.assertEqual(rejected['error'], 'airing_pending')
        self.assertNotIn('archive_id', rejected)
        self.assertEqual(self.get('/archive', 404, archive_id=self.session_id)['error'], 'unknown_archive')
        self.gate.release('play', ('lookup',), self.session_id, 'b')
        self.assertEqual(self.result('b')['status'], 'played')
        self.assertEqual(self.result('untouched')['status'], 'issued')
        archive = self.post('/close', session_id=self.session_id)
        order = actual_order(archive['actuals'])
        self.assertEqual(order, [[1, 'a'], [2, 'b']])
        self.assertEqual(self.get('/archive', archive_id=archive['archive_id']), archive)
        self.assertEqual(self.play(unsubmitted, 409)['error'], 'session_closed')
        scenario('v7.submitted_pending_only', {'submitted': 'b', 'issued_only': 'untouched', 'airings': ['a', 'b']},
                 'airing_pending', rejected['error'], [[1, 'a'], [2, 'b']], order,
                 ['dispatch/cues.py', 'closeout/eligibility.py', 'closeout/archive.py'],
                 'b was sent with a hidden reply. h was only issued. After lookup only the two actual sounds belong to the archive.')

    def test_reopen_reads_frozen_actuals(self):
        self.prepare(extra_pairs=2)
        delivery = [('i', 'en'), ('a', 'zh'), ('d', 'en'), ('c', 'zh'), ('b', 'en'), ('e', 'zh'),
                    ('f', 'en'), ('h', 'zh'), ('m0', 'en'), ('k0', 'zh'), ('m1', 'en'), ('k1', 'zh')]
        cues = {line: self.issue('cue-' + line, line, language) for line, language in reversed(delivery)}
        for line, _ in delivery:
            self.assertEqual(self.play(cues[line])['status'], 'played')
        archive = self.post('/close', session_id=self.session_id)
        expected = [[1, 'i'], [2, 'a'], [3, 'd'], [4, 'c'], [5, 'b'], [6, 'e'],
                    [7, 'f'], [8, 'h'], [9, 'm0'], [10, 'k0'], [11, 'm1'], [12, 'k1']]
        order = actual_order(archive['actuals'])
        self.assertEqual(order, expected)
        old_a = archive['actuals'][1]['line']
        self.assertEqual(old_a['source']['locator'], '书架')
        self.post('/lines', line_id='a', language='zh', text='另一版', source={'document': '新稿', 'locator': '展台'})
        self.restart()
        reread = self.get('/archive', archive_id=archive['archive_id'])
        self.assertEqual(reread, archive)
        self.assertEqual(reread['actuals'][1]['pair']['right']['line_id'], 'b')
        self.assertEqual(self.post('/close', session_id=self.session_id), archive)
        self.assertEqual(self.post('/open', 409, session_id=self.session_id)['error'], 'session_closed')
        scenario('v8.numeric_actual_order', {'delivery': [line for line, _ in delivery]},
                 expected, order, expected, actual_order(reread['actuals']),
                 ['playout/receipts.py', 'closeout/assembly.py', 'closeout/archive.py', 'closeout/readback.py'],
                 'Number the listed deliveries 1 through 12. The second delivery a must precede the tenth delivery k0.')

    def test_empty_archive_for_issued_only_session(self):
        self.prepare()
        cue = self.issue('only-issued', 'a', 'zh')
        archive = self.post('/close', session_id=self.session_id)
        self.assertEqual(archive['actuals'], [])
        self.assertEqual(self.result(cue['cue_id'])['status'], 'issued')
        self.assertEqual(self.get('/archive', archive_id=archive['archive_id']), archive)
