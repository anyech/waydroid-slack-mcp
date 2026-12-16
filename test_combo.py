import unittest
from unittest.mock import Mock

from waydroid_slack_mcp.android import Channel
from waydroid_slack_mcp.core import digest
from waydroid_slack_mcp.server import CHECK, SEND, normalize

BODY = {
    "channel_id": "C12345678",
    "native": True,
    "files": ["report.html"],
    "message": "Hi <@U12345678|alex1> <@W12345678|sam2>, please see <https://example.org/1|Review>.\n• <https://example.org/2|Context> → <https://example.org/3|Results>.",
}
TEXT = "Hi @alex1 @sam2, please see Review.\n• Context → Results."


class Combo(unittest.TestCase):
    def test_payload(self):
        req = normalize(SEND, BODY)
        self.assertEqual(req["text"], TEXT)
        self.assertEqual(req, normalize(CHECK, BODY))
        self.assertNotEqual(
            digest(req, {"report.html": b"a"}), digest(req, {"report.html": b"b"})
        )

    def test_preserve(self):
        a = Channel()
        a.req = normalize(SEND, BODY)
        a.p = {
            "members": {
                "U12345678": {"name": "Alex", "handle": "alex1"},
                "W12345678": {"name": "Sam", "handle": "sam2"},
            }
        }
        state = [""]
        seen = []

        def append(s):
            state[0] += s

        def mention(handle, identity):
            seen.append(identity["name"])
            append("@" + handle + " ")

        def link(title, url, expected):
            seen.append(url)
            append(title + " ")
            self.assertEqual(state[0], expected)

        def delete():
            self.assertTrue(state[0].endswith(" "))
            state[0] = state[0][:-1]

        a.view = list
        a.field = lambda u: {"text": state[0], "focused": True}
        a.append_text = Mock(side_effect=append)
        a.insert_mention = Mock(side_effect=mention)
        a.insert_link = Mock(side_effect=link)
        a.delete_space = Mock(side_effect=delete)
        a.fill = Mock(side_effect=AssertionError("destructive fill"))
        a.compose()
        self.assertEqual(state[0], TEXT)
        self.assertEqual(
            seen, ["Alex", "Sam"] + ["https://example.org/" + str(i) for i in (1, 2, 3)]
        )
        a.check_native(a.field([]))
        a.p["members"].pop("W12345678")
        state[0] = ""
        a.append_text.reset_mock()
        with self.assertRaises((ValueError, KeyError)):
            a.compose()
        a.append_text.assert_not_called()

    def test_attach(self):
        a = Channel()
        req = normalize(SEND, BODY)
        a.req = req
        a.p = {}
        for method in (
            "bind",
            "header",
            "empty",
            "attest",
            "compose",
            "attach",
            "hide_keyboard",
            "ready",
        ):
            setattr(a, method, Mock())
        a.view = list
        a.field = lambda u: {"text": "", "focused": True}
        a.chips = lambda u: []
        a.prepare(req, {}, {"report.html": b"test"})
        a.compose.assert_called_once()
        a.attach.assert_called_once_with("report.html", b"test")
        a.ready.assert_called_once()

    def test_submit_rechecks_attachment_and_draft(self):
        a = Channel()
        a.req = normalize(SEND, BODY)
        a.native_proof = a.req["native"]
        a.view = list
        a.tap = Mock()
        for draft, names in (
            (TEXT, []),
            (TEXT, ["other.html"]),
            (TEXT + " ", BODY["files"]),
        ):
            a.field = Mock(return_value={"text": draft})
            a.chips = Mock(return_value=names)
            with self.assertRaises(ValueError):
                a.submit()
        a.tap.assert_not_called()

    def test_wrong_picker_or_segment_never_proves_composition(self):
        a = Channel()
        a.req = normalize(SEND, BODY)
        a.p = {
            "members": {
                "U12345678": {"name": "Alex", "handle": "alex1"},
                "W12345678": {"name": "Sam", "handle": "sam2"},
            }
        }
        a.view = list
        a.field = lambda u: {"text": "", "focused": True}
        a.append_text = Mock()
        a.insert_mention = Mock()
        with self.assertRaises(ValueError):
            a.compose()
        a.insert_mention.assert_not_called()
        self.assertIsNone(a.native_proof)
