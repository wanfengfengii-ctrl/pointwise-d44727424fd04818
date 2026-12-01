from tests.support import HttpCase


class InitializationTests(HttpCase):
    def test_repeat_initialization_keeps_user_data(self):
        self.assertEqual(self.get('/release', 404, session_id='morning')['error'], 'unknown_release')
        self.prepare()
        receipt = self.play(self.issue('a', 'a', 'zh'))
        initial = self.post('/close', session_id=self.session_id)
        updated = self.post('/lines', line_id='a', language='zh', text='用户修订',
                            source={'document': '用户稿本', 'locator': '台前'})
        self.assertEqual(updated['revision'], 2)
        for _ in range(2):
            self.restart()
            proof = self.post('/proof', proof_id='user-proof', pairs=[['a', 'b']])
            self.assertEqual(proof['pairs'][0]['left'], updated)
            self.assertEqual(self.result('a'), receipt)
            self.assertEqual(self.get('/archive', archive_id=initial['archive_id']), initial)
        released = self.get('/release', session_id=self.session_id)
        self.assertEqual(released['pairs'][0]['left']['revision'], 1)
