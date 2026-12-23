import unittest
from unittest.mock import Mock
from waydroid_slack_mcp import server
from waydroid_slack_mcp.android import Channel
from waydroid_slack_mcp.core import digest
from test_channel import n


class Quote(unittest.TestCase):
    def req(self, text):
        args = dict(channel_id="C12345678", message=text, native=True, bold_headings=True)
        req = server.normalize(server.SEND, args)
        self.assertEqual(server.normalize(server.CHECK, args), req)
        return req

    def test_plain(self):
        self.assertEqual(self.req("ordinary\n正文")["text"], "ordinary\n正文")

    def test_quote(self):
        req = self.req("Start\n> 引用\n*Heading*\n<https://example.org/|Site>")
        self.assertEqual(req["text"], "Start\n引用\nHeading\nSite")
        self.assertNotEqual(digest(self.req("> sample"),{}), digest(self.req("sample"),{}))

    def test_reject(self):
        for msg in ("> ", "> @here", ">> nested", "text > other", "> <@channel>"):
            with self.assertRaises(ValueError):
                self.req(msg)

    def compose(self, stuck=False):
        a = Channel()
        a.req = self.req("> first\n> second\nplain")
        a.p = {}
        a.size = (780,838)
        a.text, a.selected, a.events = "", False, []
        def view():
            return [dict(n("format", ("Selected, " if a.selected else "")+"Quote text formatting"), clickable=True)]
        a.view = view
        a.action = Mock()
        def tap(node):
            if not stuck:
                a.selected = not a.selected
        a.tap = Mock(side_effect=tap)
        def paste(value):
            a.events.append((value,a.selected))
            a.text += value
        a.append_text = paste
        def editor(expected):
            self.assertEqual(a.text, expected)
            return {"focused":True,"text":a.text}
        a.editor = editor
        a.adb = Mock()
        self.ui = a
        a.compose()

    def test_restore(self):
        self.compose()
        self.assertEqual(self.ui.text,"first\nsecond\nplain")
        self.assertEqual([state for text,state in self.ui.events if text.strip()], [True,True,False])
        self.assertFalse(self.ui.selected)
        self.ui.adb.assert_not_called()

    def test_stuck(self):
        with self.assertRaises(ValueError):
            self.compose(True)
        self.assertIsNone(self.ui.native_proof)
        self.ui.tap.assert_called_once()

    def test_controls_and_empty_quotes(self):
        for text in ("> \nend", "> bad\tdata", "> x\u202e","> x\x00","> @channel"):
            with self.assertRaises(ValueError):
                self.req(text)

    def test_last_line(self):
        self.assertEqual(self.req("body\n> final")["text"],"body\nfinal")

    def test_link_before_quote(self):
        self.assertEqual(self.req("<https://example.org/|Site>\n> note\nbody")["text"],
                         "Site\nnote\nbody")

    def test_cannot_restore(self):
        a = Channel()
        a.size = (780,838)
        a.req = self.req("> quote\nplain")
        a.p = {}
        a.append_text = Mock()
        a.editor = Mock(return_value={"focused":True})
        a.tap = Mock()
        a.action = Mock()
        a.view = lambda: [dict(n("format", ("Selected, " if a.tap.called else "")+
                                "Quote text formatting"),clickable=True)]
        with self.assertRaises(ValueError):
            a.compose()
        self.assertIsNone(a.native_proof)
        self.assertEqual(a.tap.call_count,2)
        self.assertNotIn("plain",[c.args[0] for c in a.append_text.call_args_list])

    def test_markers(self):
        a=Channel()
        a.quote_offsets=[0,4]
        self.assertEqual(a.editor_value({"text":" abc\n  def"}),"abc\n def")
        for raw in ("Xabc\n def"," abc\nXdef"):
            with self.assertRaises(ValueError):
                a.editor_value({"text":raw})

    def test_delivered_quote_marker(self):
        for reply in (False, True):
            a = Channel()
            req = self.req("Start\n>  quoted\n plain")
            if reply:
                req["thread_ts"] = "1700000000.123456"
            a.req = req
            a.view = Mock(return_value=[])
            a.reveal_long_message = Mock()
            a.attest = a.open_thread = Mock()
            seen = []
            def observe(*args):
                seen.append(args[0] if not reply else a.req["text"])
                raise ValueError()
            a.link = a.confirm_reply = observe
            with self.assertRaises(ValueError):
                a.readback()
            self.assertEqual(seen, ["Start\n  quoted\n plain"])
            self.assertIs(a.req, req)
            self.assertEqual(req["text"], "Start\n quoted\n plain")
