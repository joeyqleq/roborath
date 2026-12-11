import sqlite3
import unittest
from invokes import InvokeStore, parse


class InvokeParserTests(unittest.TestCase):
    def test_allowance_phrasings_and_wrappers(self):
        cases = {
            "allow joey": ("add", ("joey",), 5),
            "!ask give @alice 3 invokes": ("add", ("alice",), 3),
            "!rr ask allow alice and bob to invoke your commands": ("add", ("alice", "bob"), 5),
            "grant everyone 2 invokes": ("add", ("*",), 2),
            "global allow": ("add", ('*',), 5),
            "global turn off": ("global_off", (), None),
            "take away @alice access": ("deny", ("alice",), None),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                intent = parse(raw)
                self.assertIsNotNone(intent)
                self.assertEqual((intent.action, intent.targets, intent.amount), expected)

    def test_natural_permissions_default_five_and_give_tops_up(self):
        for raw,targets in [
            ('ask, give permissions to everyone',('*',)),
            ('!ask global allow all users to invoke commands',('*',)),
            ('give to Saeedmsr',('saeedmsr',)),
            ('give permissions to user Saeedmsr',('saeedmsr',)),
            ('give alice and bob permissions',('alice','bob'))]:
            intent=parse(raw)
            self.assertEqual((intent.action,intent.targets,intent.amount),('add',targets,5))
        for modifier in ('invoke','invocation','command','AI'):
            for target in ('all','everyone','all users','all viewers','every username'):
                intent=parse('!ask give '+modifier+' permissions to '+target)
                self.assertIsNotNone(intent)
                self.assertEqual((intent.action,intent.targets,intent.amount),('add',('*',),5))
        intent=parse('give alice 4 invokes')
        self.assertEqual((intent.action,intent.amount),('add',4))

    def test_spelled_out_extra_invokes_with_optional_bot_name(self):
        for phrase in (
            '!rr give xyz username five extra invokes',
            '!rr roborath give xyz username five extra invokes',
            '!rr roboraf give xyz username five extra invokes',
        ):
            with self.subTest(phrase=phrase):
                intent=parse(phrase)
                self.assertEqual((intent.action,intent.targets,intent.amount),
                                 ('add',('xyz',),5))

    def test_ambiguous_or_unsafe_phrases_are_not_controls(self):
        for raw in ("allow me to tell you a story", "how many invokes do I have?", "everyone can invoke commands"):
            self.assertIsNone(parse(raw))

    def test_unlimited_natural_controls(self):
        for raw,targets in [
            ('!ask give prince SAEEDMSR unliited invokes for this stream so he can test the bot',('saeedmsr',)),
            ('give alice unlimited invokes',('alice',)),
            ('give unlimited invokes to alice and bob for this stream',('alice','bob')),
            ('allow everyone unlimited invokes for the current stream',('*',))]:
            intent=parse(raw)
            self.assertEqual((intent.action,intent.targets,intent.amount),('unlimited',targets,None))


class InvokeStoreTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.store = InvokeStore(self.db, "1414798445", "98765")

    def tearDown(self):
        self.db.close()

    def apply(self, mid, targets, action, amount=None):
        return self.store.apply("1414798445", mid, targets, action, amount, "stream-A")

    def test_owner_only_audited_idempotent_apply_and_set_vs_add(self):
        with self.assertRaises(PermissionError):
            self.store.apply("123", "bad", ("456",), "allow")
        self.assertTrue(self.apply("a1", ("456",), "set", 2))
        self.assertFalse(self.apply("a1", ("456",), "set", 2))
        self.assertTrue(self.apply("a2", ("456",), "add", 3))
        self.assertEqual(self.store.limit("456", "stream-A"), 5)

    def test_shared_allowance_atomic_reserve_and_refund(self):
        self.apply("set", ("456",), "set", 2)
        self.assertTrue(self.store.reserve("456", "m1", "stream-A"))
        self.assertTrue(self.store.reserve("456", "m2", "stream-A"))
        self.assertFalse(self.store.reserve("456", "m3", "stream-A"))
        self.store.refund("m1")
        self.assertTrue(self.store.reserve("456", "m4", "stream-A"))
        self.assertEqual(self.store.status("stream-A")["usage"], [("stream-A", "456", 2)])

    def test_global_allow_deny_precedence_and_owner_streamer_rules(self):
        self.apply("wild", ("*",), "set", 2)
        self.assertTrue(self.store.reserve("456", "m1", "s",))
        self.apply("deny", ("456",), "deny")
        self.assertFalse(self.store.reserve("456", "m2", "s"))
        self.apply("off", (), "global_off")
        self.assertFalse(self.store.reserve("98765", "m3", "s"))
        self.assertTrue(self.store.reserve("1414798445", "m4", "s"))
        self.apply("on", (), "global_allow")
        self.assertFalse(self.store.reserve("456", "m5", "s"))  # explicit deny remains

    def test_stream_scoped_allowance_isolated(self):
        self.apply("set", ("456",), "set", 1)
        self.assertTrue(self.store.reserve("456", "m1", "stream-A"))
        self.assertTrue(self.store.reserve("456", "m2", "stream-B"))
        # The numeric budget applies only to the stream in the owner command;
        # future streams fall back to legacy capability-specific quotas.
        self.assertIsNone(self.store.limit("456", "stream-B"))

    def test_unlimited_allow_and_global_allow(self):
        self.apply("allow", ("456",), "allow")
        self.assertEqual(self.store.limit("456", "s"), -1)
        self.assertTrue(self.store.reserve("456", "a", "s"))
        self.apply("off", (), "global_off")
        self.apply("on", (), "global_allow")
        self.assertTrue(self.store.reserve("789", "b", "s"))

    def test_subtract_and_forget(self):
        self.apply("set", ("456",), "set", 5)
        self.apply("sub", ("456",), "subtract", 2)
        self.assertEqual(self.store.limit("456", "stream-A"), 3)
        self.assertTrue(self.store.reserve("456", "a", "stream-A"))
        self.store.forget("456")
        self.assertEqual(self.store.status("stream-A")["usage"], [])

    def test_unlimited_stream_overrides_numeric_wildcard_and_is_revocable(self):
        self.apply('wild',('*',),'set',2)
        self.apply('unlimited',('456',),'unlimited')
        self.assertEqual(self.store.limit('456','stream-A'),-1)
        for i in range(12):self.assertTrue(self.store.reserve('456',str(i),'stream-A'))
        self.assertIsNone(self.store.limit('456','stream-B'))
        self.apply('gift',('456',),'add',2)
        self.assertEqual(self.store.limit('456','stream-A'),-1)
        self.apply('cap',('456',),'set',3)
        self.assertFalse(self.store.reserve('456','capped','stream-A'))
        self.apply('again',('456',),'unlimited')
        self.apply('off',(),'global_off')
        self.assertFalse(self.store.reserve('456','blocked','stream-A'))
        self.assertTrue(self.store.reserve('1414798445','owner','stream-A'))
        with self.assertRaises(PermissionError):self.store.apply('456','fake',('456',),'unlimited',stream_id='stream-A')
        with self.assertRaises(ValueError):self.store.apply('1414798445','no-stream',('456',),'unlimited')

    def test_global_gift_reopens_and_repeated_gift_extends_remaining(self):
        self.apply('off',(),'global_off')
        intent=parse('give permissions to everyone')
        self.apply('everyone',intent.targets,intent.action,intent.amount)
        self.assertTrue(self.store.reserve('456','used','stream-A'))
        self.assertEqual(self.store.limit('456','stream-A'),5)
        intent=parse('give to alice')
        self.apply('alice',('456',),intent.action,intent.amount)
        self.assertEqual(self.store.limit('456','stream-A'),10)
        self.assertTrue(self.store.reserve('456','again','stream-A'))


if __name__ == "__main__":
    unittest.main()
