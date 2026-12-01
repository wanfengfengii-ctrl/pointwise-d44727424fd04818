import argparse
import json
import unittest

from tests.support import HttpCase, actual_order, endpoints


ORIGINAL = [["a", "b"], ["c", "d"], ["e", "f"], ["h", "i"]]
A_SWAP = [["a", "d"], ["c", "b"], *ORIGINAL[2:]]
B_SPLIT = [["a", "g"], ["c", "d"], ["e", "i"], ["h", "f"]]
PARTIAL = [*ORIGINAL[:2], *B_SPLIT[2:]]
A_AND_B = [*A_SWAP[:2], *B_SPLIT[2:]]
B_OVERLAP = [B_SPLIT[0], *ORIGINAL[1:]]
B_OTHER_USE_OF_G = [ORIGINAL[0], ["c", "g"], *ORIGINAL[2:]]


class Walkthrough(HttpCase):
    def open_parallel(self):
        self.prepare(opened=False)
        opened = self.post("/open", session_id=self.session_id, parallel_corrections=True)
        policy = opened.get("correction_policy")
        self.assertIn(policy, ("editorial_first", "site_first"))
        return policy

    def change(self, name, table, code=200):
        return self.post("/correct", code, session_id=self.session_id, correction_id=name, pairs=table)

    def groups(self, result):
        return {group["group_id"]: group["status"] for group in result["groups"]}

    def hold(self, name, *phases):
        self.gate.hold("correct", phases, self.session_id, name, "a")

    def release(self, name, *phases):
        self.gate.release("correct", phases, self.session_id, name, "a")

    def report(self, **values):
        print(json.dumps(values, ensure_ascii=False, sort_keys=True))

    def case_ordinary(self):
        self.prepare()
        old = self.issue("old-b", "b", "en")
        self.hold("A", "reply", "lookup")
        self.assertEqual(self.groups(self.change("A", A_SWAP)), {"a": "pending"})
        denied = self.change("B", B_SPLIT, 409)
        self.assertEqual(denied["error"], "correction_in_progress")
        self.assertEqual(endpoints(self.official()), ORIGINAL)
        self.assertEqual(self.play(old)["status"], "unplayed")
        self.post("/close", 409, session_id=self.session_id)
        self.release("A", "reply", "lookup")
        self.assertEqual(self.groups(self.change("A", A_SWAP)), {"a": "applied"})
        self.assertEqual(endpoints(self.official()), A_SWAP)
        self.assertEqual(self.post("/close", session_id=self.session_id)["actuals"], [])
        self.report(mode="ordinary", second=denied, official=endpoints(self.official()))

    def case_reply(self):
        policy = self.open_parallel()
        old = self.issue("old-b", "b", "en")
        self.hold("A", "reply", "lookup")
        self.assertEqual(self.groups(self.change("A", A_SWAP)), {"a": "pending"})
        b = self.change("B", B_SPLIT)
        conflict = "stale" if policy == "site_first" else "pending"
        self.assertEqual(self.groups(b), {"a": conflict, "e": "applied"})
        self.assertEqual(endpoints(self.official()), PARTIAL)
        self.assertEqual(self.play(old)["status"], "unplayed")
        live = self.play(self.issue("new-i", "i", "en"))
        self.assertEqual(live["pair"]["left"]["line_id"], "e")
        self.post("/close", 409, session_id=self.session_id)
        self.change("B", ORIGINAL, 409)
        self.restart(process=False)
        self.assertEqual(self.change("B", B_SPLIT), b)
        self.release("A", "reply", "lookup")
        self.assertEqual(self.groups(self.change("A", A_SWAP)), {"a": "applied"})
        terminal = self.change("B", B_SPLIT)
        self.assertEqual(self.groups(terminal), {"a": "stale", "e": "applied"})
        self.assertEqual(endpoints(self.official()), A_AND_B)
        sealed = self.post("/close", session_id=self.session_id)
        self.assertEqual(actual_order(sealed["actuals"]), [[1, "i"]])
        self.restart()
        self.assertEqual(self.change("B", B_SPLIT), terminal)
        self.assertEqual(self.get("/archive", archive_id=sealed["archive_id"]), sealed)
        self.report(policy=policy, first=b, terminal=terminal, actuals=actual_order(sealed["actuals"]))

    def case_delivery(self):
        policy = self.open_parallel()
        site_first = policy == "site_first"
        self.hold("A", "deliver")
        self.assertEqual(self.groups(self.change("A", A_SWAP)), {"a": "pending"})
        b = self.change("B", B_SPLIT)
        self.assertEqual(self.groups(b), {"a": "applied" if site_first else "pending", "e": "applied"})
        self.assertEqual(endpoints(self.official()), B_SPLIT if site_first else PARTIAL)
        self.release("A", "deliver")
        a = self.change("A", A_SWAP)
        b = self.change("B", B_SPLIT)
        self.assertEqual(self.groups(a), {"a": "stale" if site_first else "applied"})
        self.assertEqual(self.groups(b), {"a": "applied" if site_first else "stale", "e": "applied"})
        self.assertEqual(endpoints(self.official()), B_SPLIT if site_first else A_AND_B)
        self.report(policy=policy, A=self.groups(a), B=self.groups(b), official=endpoints(self.official()))

    def case_kept(self):
        policy = self.open_parallel()
        receipt = self.play(self.issue("first-a", "a", "zh"))
        self.hold("A", "reply", "lookup")
        self.assertEqual(self.groups(self.change("A", B_OVERLAP)), {"a": "pending"})
        b = self.change("B", B_OTHER_USE_OF_G)
        self.assertEqual(self.groups(b), {"c": "applied" if policy == "site_first" else "pending"})
        self.release("A", "reply", "lookup")
        a = self.change("A", B_OVERLAP)
        self.assertEqual(self.groups(a), {"a": "kept"})
        self.assertIn(receipt["receipt_id"], a["groups"][0]["basis"]["played_receipt_ids"])
        self.assertEqual(self.groups(self.change("B", B_OTHER_USE_OF_G)), {"c": "applied"})
        self.assertEqual(endpoints(self.official()), B_OTHER_USE_OF_G)
        self.assertEqual(self.change("A", B_OVERLAP), a)
        self.report(policy=policy, kept=a, official=endpoints(self.official()))

    def case_identity(self):
        policy = self.open_parallel()
        first = self.official()[0]["pair_id"]
        self.hold("A", "deliver")
        self.hold("B", "deliver")
        self.assertEqual(self.groups(self.change("A", A_SWAP)), {"a": "pending"})
        self.assertEqual(self.groups(self.change("B", B_OVERLAP)), {"a": "pending"})
        self.change("C", ORIGINAL, 409)
        self.release("A", "deliver")
        self.assertEqual(self.groups(self.change("A", A_SWAP)), {"a": "applied"})
        if policy == "editorial_first":
            self.release("B", "deliver")
            stale_before_restore = self.change("B", B_OVERLAP)
            self.assertEqual(self.groups(stale_before_restore), {"a": "stale"})
        self.assertEqual(self.groups(self.change("C", ORIGINAL)), {"a": "applied"})
        self.assertEqual(endpoints(self.official()), ORIGINAL)
        restored = self.official()[0]["pair_id"]
        self.assertNotEqual(first, restored)
        self.release("B", "deliver")
        b = self.change("B", B_OVERLAP)
        self.assertEqual(self.groups(b), {"a": "stale"})
        if policy == "editorial_first":
            self.assertEqual(b, stale_before_restore)
        else:
            self.assertEqual(set(b["groups"][0]["basis"]["site_pair_ids"]), {restored})
        self.assertEqual(endpoints(self.official()), ORIGINAL)
        self.report(policy=policy, original_instance=first, restored_instance=restored, B=b)


def main():
    parser = argparse.ArgumentParser(description="演练青禾讲堂的勘误办理")
    cases = ("reply", "delivery", "kept", "identity")
    parser.add_argument("case", choices=("ordinary", "parallel", *cases))
    selected = parser.parse_args().case
    methods = cases if selected == "parallel" else (selected,)
    suite = unittest.TestSuite(Walkthrough("case_" + name) for name in methods)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
