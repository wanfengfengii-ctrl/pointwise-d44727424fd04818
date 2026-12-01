from tests.support import HttpCase, actual_order, endpoints


class WorkdayTests(HttpCase):
    def test_rehearsal_from_proof_to_archive(self):
        self.prepare()
        self.play(self.issue('en', 'i', 'en'))
        self.play(self.issue('zh', 'h', 'zh'))
        previous_f = self.issue('old-f', 'f', 'en')
        target = [['a', 'b'], ['c', 'd'], ['e', 'g'], ['h', 'i']]
        result = self.post('/correct', session_id=self.session_id, correction_id='display', pairs=target)
        self.assertEqual([group['status'] for group in result['groups']], ['applied'])
        self.assertEqual(endpoints(self.official()), target)
        self.assertEqual(self.play(previous_f)['status'], 'unplayed')
        self.play(self.issue('display-en', 'g', 'en'))
        archive = self.post('/close', session_id=self.session_id)
        self.assertEqual(actual_order(archive['actuals']), [[1, 'i'], [2, 'h'], [3, 'g']])
        self.assertEqual(endpoints([entry['pair'] for entry in archive['actuals']]),
                         [['h', 'i'], ['h', 'i'], ['e', 'g']])
        self.assertEqual([entry['line']['source']['locator'] for entry in archive['actuals']],
                         ['Thanks', '致谢', 'Community wall'])
        self.assertEqual(self.get('/archive', archive_id=self.session_id), archive)
