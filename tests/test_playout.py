from concurrent.futures import ThreadPoolExecutor

from tests.support import HttpCase, actual_order, endpoints, scenario


class PlayoutTests(HttpCase):
    def test_fixed_pair_either_side_first(self):
        self.prepare()
        zh = self.issue('zh-first-issued', 'h', 'zh')
        en = self.issue('en-second-issued', 'i', 'en')
        first = self.play(en)
        second = self.play(zh)
        self.assertEqual([first['status'], second['status']], ['played', 'played'])
        self.assertEqual(endpoints([first['pair'], second['pair']]), [['h', 'i'], ['h', 'i']])
        expected = [[1, 'i'], [2, 'h']]
        receipts = actual_order([first, second])
        actuals = actual_order(self.actuals())
        self.assertEqual(receipts, expected)
        self.assertEqual(actuals, expected)
        scenario('v3.either_side_sequence', {'issue': ['h', 'i'], 'delivery': ['i', 'h']},
                 expected, receipts, expected, actuals,
                 ['playout/eligibility.py', 'playout/play.py', 'playout/receipts.py'],
                 'Count the two accepted deliveries beginning at one in delivery order.')

    def test_one_side_once(self):
        self.prepare()
        first = self.issue('en-1', 'i', 'en')
        duplicate = self.issue('en-2', 'i', 'en')
        zh = self.issue('zh-1', 'h', 'zh')
        with ThreadPoolExecutor(max_workers=2) as workers:
            answers = list(workers.map(self.play, [first, duplicate]))
        self.assertCountEqual([answer['status'] for answer in answers], ['played', 'unplayed'])
        rejected = next(answer for answer in answers if answer['status'] == 'unplayed')
        self.assertEqual(rejected['reason'], 'already_played')
        self.assertEqual(self.play(zh)['sequence'], 2)
        self.assertEqual(actual_order(self.actuals()), [[1, 'i'], [2, 'h']])

    def test_retry_and_parameter_conflict(self):
        self.restart()
        self.prepare()
        cue = self.issue('one', 'a', 'zh')
        receipt = self.play(cue)
        self.assertEqual(receipt['receipt_id'], 'one')
        self.restart()
        self.assertEqual(self.result('one'), receipt)
        self.assertEqual(self.issue('one', 'a', 'zh'), cue)
        self.assertEqual(self.play(cue), receipt)
        changed = self.post('/cue', 409, session_id=self.session_id, cue_id='one', language='zh', line_id='c')
        self.assertEqual(changed['error'], 'cue_parameter_conflict')
        changed = self.play({**cue, 'line_id': 'c'}, 409)
        self.assertEqual(changed['error'], 'cue_parameter_conflict')
        self.assertEqual(self.result('one'), receipt)
        self.assertEqual(actual_order(self.actuals()), [[1, 'a']])

    def test_unknown_vs_pending_and_lookup_has_no_side_effect(self):
        self.prepare()
        cue = self.issue('waiting', 'a', 'zh')
        self.assertEqual(self.result('no-such-cue', 404)['status'], 'unknown')
        self.assertEqual(self.result('waiting')['status'], 'issued')
        key = (self.session_id, 'waiting')
        self.gate.hold('play', ('deliver',), *key)
        self.assertEqual(self.play(cue)['status'], 'pending')
        self.assertEqual(self.result('waiting')['status'], 'pending')
        self.assertEqual(self.actuals(), [])
        self.gate.release('play', ('deliver',), *key)
        self.gate.hold('play', ('reply', 'lookup'), *key)
        self.assertEqual(self.play(cue)['status'], 'pending')
        self.assertEqual(self.result('waiting')['status'], 'pending')
        self.assertEqual(actual_order(self.actuals()), [[1, 'a']])
        self.gate.release('play', ('lookup',), *key)
        receipt = self.result('waiting')
        self.assertEqual(receipt['status'], 'played')
        self.assertEqual(self.play(cue), receipt)
        self.assertEqual(actual_order(self.actuals()), [[1, 'a']])
