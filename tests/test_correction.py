from tests.support import HttpCase, actual_order, endpoints, scenario


OLD = [['a', 'b'], ['c', 'd'], ['e', 'f'], ['h', 'i']]
SWAP = [['a', 'd'], ['c', 'b'], ['e', 'g'], ['h', 'i']]
PARTIAL = [['a', 'b'], ['c', 'd'], ['e', 'g'], ['h', 'i']]


class CorrectionTests(HttpCase):
    def change(self, candidate=SWAP, correction_id='swap', code=200):
        return self.post('/correct', code, session_id=self.session_id, correction_id=correction_id, pairs=candidate)

    def hold_main_observation(self):
        self.gate.hold('correct', ('lookup', 'reply'), self.session_id, 'swap', 'a')

    def test_lost_reply_keeps_linked_pairs(self):
        self.prepare()
        b = self.issue('old-b', 'b', 'en')
        a = self.issue('first-a', 'a', 'zh')
        self.gate.hold('play', ('reply', 'lookup'), self.session_id, 'first-a')
        self.assertEqual(self.play(a)['status'], 'pending')
        self.assertEqual(actual_order(self.actuals()), [[1, 'a']])
        self.hold_main_observation()
        waiting = self.change()
        statuses = [[group['lines'], group['status']] for group in waiting['groups']]
        expected = [[['a', 'b', 'c', 'd'], 'pending'], [['e', 'f', 'g'], 'applied']]
        self.assertEqual(waiting['status'], 'pending')
        self.assertEqual(statuses, expected)
        partial_table = endpoints(self.official())
        self.assertEqual(partial_table, PARTIAL)
        self.assertEqual(self.change(OLD, code=409)['error'], 'correction_parameter_conflict')
        self.assertEqual(self.change(SWAP, 'another', code=409)['error'], 'correction_in_progress')
        independent = self.play(self.issue('fresh-g', 'g', 'en'))
        self.assertEqual(independent['status'], 'played')
        self.assertEqual(endpoints([independent['pair']]), [['e', 'g']])
        scenario('v4.independent_settles', {'before': OLD, 'after': SWAP, 'first': 'a'},
                 expected, statuses, PARTIAL, partial_table,
                 ['edition/pairings.py', 'playout/install.py', 'edition/corrections.py', 'edition/releases.py'],
                 'Shared sentences join a,b,c,d while e,f,g share no sentence with that group.')
        self.restart()
        self.assertEqual(self.result('first-a')['sequence'], 1)
        confirmed = self.change()
        self.assertEqual([group['status'] for group in confirmed['groups']], ['kept', 'applied'])
        self.assertEqual(endpoints(self.official()), PARTIAL)
        translated = self.play(b)
        self.assertEqual(translated['status'], 'played')
        actual_pair = endpoints([translated['pair']])
        self.assertEqual(actual_pair, [['a', 'b']])
        self.assertEqual(self.play(b), translated)
        self.assertEqual(self.result('old-b'), translated)
        order = actual_order(self.actuals())
        self.assertEqual(order, [[1, 'a'], [2, 'g'], [3, 'b']])
        scenario('v4.original_partner', {'held': 'first-a', 'old_cue': 'old-b', 'before': OLD, 'after': SWAP},
                 [['a', 'b']], actual_pair, [[1, 'a'], [2, 'g'], [3, 'b']], order,
                 ['playout/install.py', 'playout/eligibility.py', 'playout/receipts.py'],
                 'The first actual a fixes a with b, with one sequence for each of the three accepted deliveries.')

    def test_confirmed_change_retires_old_cue(self):
        self.prepare()
        b = self.issue('old-b', 'b', 'en')
        self.hold_main_observation()
        waiting = self.change()
        self.assertEqual([group['status'] for group in waiting['groups']], ['pending', 'applied'])
        self.assertEqual(endpoints(self.official()), PARTIAL)
        declined = self.play(b)
        self.assertEqual([declined['status'], declined['reason']], ['unplayed', 'stale_pair'])
        previous = self.actuals()
        self.assertEqual(previous, [])
        scenario('v5.late_old_unplayed', {'before': OLD, 'after': SWAP, 'late': 'b'},
                 'unplayed', declined['status'], [], previous,
                 ['playout/install.py', 'playout/eligibility.py', 'playout/play.py'],
                 'The original b ticket still refers to a plus b after the site has exchanged partners.')
        self.restart()
        self.assertEqual(self.play(b), declined)
        self.assertEqual(self.result('old-b'), declined)
        confirmed = self.change()
        self.assertEqual([group['status'] for group in confirmed['groups']], ['applied', 'applied'])
        self.assertEqual(self.change(), confirmed)
        self.assertEqual(endpoints(self.official()), SWAP)
        fresh = self.issue('fresh-b', 'b', 'en')
        self.assertNotEqual(fresh['pair']['pair_id'], b['pair']['pair_id'])
        receipt = self.play(fresh)
        self.assertEqual(receipt['status'], 'played')
        pair = endpoints([receipt['pair']])
        self.assertEqual(pair, [['c', 'b']])
        self.assertEqual(self.play(fresh), receipt)
        self.assertEqual(self.play({**fresh, 'line_id': 'd'}, 409)['error'], 'cue_parameter_conflict')
        order = actual_order(self.actuals())
        self.assertEqual(order, [[1, 'b']])
        scenario('v5.confirmed_new_first', {'after': SWAP, 'new': 'fresh-b'}, [['c', 'b']], pair,
                 [[1, 'b']], order, ['edition/corrections.py', 'dispatch/cues.py', 'playout/play.py'],
                 'The exchanged table assigns b to c and the declined older delivery occupied no sequence.')

    def test_first_play_between_registration_and_installation(self):
        self.prepare()
        a, b = self.issue('a', 'a', 'zh'), self.issue('b', 'b', 'en')
        key = (self.session_id, 'swap', 'a')
        self.gate.hold('correct', ('deliver',), *key)
        self.assertEqual(self.change()['status'], 'pending')
        self.assertEqual(endpoints(self.official()), PARTIAL)
        self.assertEqual(self.play(a)['status'], 'played')
        self.gate.release('correct', ('deliver',), *key)
        self.assertEqual(self.change()['groups'][0]['status'], 'kept')
        self.assertEqual(endpoints(self.official()), PARTIAL)
        self.assertEqual(endpoints([self.play(b)['pair']]), [['a', 'b']])

    def test_restoring_members_creates_new_pair_instance(self):
        self.prepare()
        original = self.issue('before-removal', 'b', 'en')
        self.assertEqual(self.change()['status'], 'confirmed')
        self.assertEqual(self.change(OLD, 'restore')['status'], 'confirmed')
        self.assertEqual(endpoints(self.official()), OLD)
        self.assertEqual(self.play(original)['reason'], 'stale_pair')
        fresh = self.issue('after-restoration', 'b', 'en')
        self.assertNotEqual(original['pair']['pair_id'], fresh['pair']['pair_id'])
        self.assertEqual(self.play(fresh)['sequence'], 1)
