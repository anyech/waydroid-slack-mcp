import hashlib
import unittest
from unittest.mock import Mock

from test_channel import n
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel


class Canvas(unittest.TestCase):
    def setUp(self):
        self.d = Channel()
        self.d.size = (780, 838)
        self.d.tap = Mock()
        self.d.wait_clipboard = Mock()
        self.link = 'https://demo.slack.com/docs/T12345678/F12345678'
        self.pin = hashlib.sha256(self.link.encode()).hexdigest()
        self.d.copy_link = Mock(return_value=self.link)
        self.d.cli = Mock(side_effect=[{'text': self.link}, {}, {'text': ' '}])
        self.more = dict(n('', 'Open more actions'), clickable=True)
        self.copy = n('', 'Copy link')
        self.menu = [n('', 'Share in Slack'), self.copy]
        self.text = ' sample\nline two '

    def screen(self, text):
        field = dict(n('', text), type='android.widget.EditText')
        return [dict(n('', 'Demo'), type='android.widget.TextView'),
                dict(n('', 'Untitled'), type='android.widget.TextView'), self.more,
                dict(n('', children=[field]), type='android.webkit.WebView')]

    def read(self, after=None):
        self.d.view = Mock(side_effect=[self.screen(self.text), self.menu,
                                       self.screen(after or self.text)])
        return reader.visible_canvas(self.d, self.pin)

    def test_exact(self):
        self.assertEqual(self.read(), dict(status='ok', scope='visible_canvas',
                         text=self.text, complete=False, untrusted=True))
        self.d.tap.assert_called_once_with(self.more)
        self.d.copy_link.assert_called_once_with(self.copy)
        self.d.cli.assert_any_call('io', 'clipboard', 'set', ' ')

    def test_changed(self):
        with self.assertRaises(ValueError):
            self.read('different')

    def test_other_canvas(self):
        self.pin = '0' * 64
        with self.assertRaises(ValueError):
            self.read()
        self.d.cli.assert_any_call('io', 'clipboard', 'set', ' ')

    def test_other_clipboard(self):
        self.d.cli.side_effect = [{'text': 'unrelated'}]
        self.read()
        self.d.cli.assert_called_once_with('io', 'clipboard', 'get')

    def test_ambiguous(self):
        screen = self.screen(self.text)
        screen.append(screen[-1])
        self.d.view = Mock(return_value=screen)
        with self.assertRaises(ValueError):
            reader.visible_canvas(self.d, self.pin)
        self.d.tap.assert_not_called()

    def test_long_editor_value_is_not_an_export(self):
        self.text = "START\n" + "".join(f"Test paragraph {i:03d}: synthetic plain text.\n" for i in range(65)) + "END"
        result = self.read()
        self.assertEqual(result["text"], self.text)
        self.assertFalse(result["complete"])
        self.assertTrue(result["untrusted"])

    def test_literal_markup_preserved(self):
        self.text = "## Test heading\n**Bold sample**\n- First\n- Second"
        self.assertEqual(self.read()["text"], self.text)

    def test_host_mismatch(self):
        self.d.view = Mock(side_effect=[self.screen(self.text), self.menu, self.screen(self.text)])
        with self.assertRaises(ValueError):
            reader.visible_canvas(self.d,self.pin,host="other.slack.com")


    def test_wait_for_body(self):
        from unittest.mock import patch
        self.d.view = Mock(side_effect=[[], self.screen("\n"), self.screen(self.text), self.menu,
                                       self.screen(self.text)])
        with patch("time.sleep"):
            result = reader.visible_canvas(self.d, self.pin, wait=True)
        self.assertEqual(result["text"], self.text)
        self.d.tap.assert_called_once_with(self.more)

    def test_persistent_blank(self):
        from unittest.mock import patch
        self.d.view = Mock(return_value=self.screen("\n"))
        with patch("time.sleep"), self.assertRaises(ValueError):
            reader.visible_canvas(self.d, self.pin, wait=True)
        self.d.tap.assert_not_called()


class ChannelCanvas(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.d = Channel()
        self.d.size = (780, 838)
        self.d.tap = Mock()
        self.profile = {"workspace":"Example", "channel":"demo"}
        self.link = "https://demo.slack.com/archives/C12345678"
        self.pin = "a"*64
        self.verify = self.enterContext(patch.object(reader, "verified_channel_details",
            return_value={"channel_link":self.link,"canvas_tab_state":"present"}))
        self.open = self.enterContext(patch.object(reader, "open_details_panel"))
        self.read = self.enterContext(patch.object(reader, "visible_canvas"))
        self.sheet = [n("heading","#demo"), n("item","Messages"), n("item","Members"),
                      n("item","Settings & details"), self.row("Untitled")]
        self.d.view = Mock(return_value=self.sheet)

    def row(self, text):
        field = dict(n("text",text),type="android.widget.TextView")
        group = dict(n("group","Canvas. "+text,[field]),type="android.view.View")
        return dict(n("entry",children=[group]),type="android.view.View",clickable=True)

    def run_read(self):
        return reader.channel_canvas(self.d, self.pin, self.profile, self.link)

    def test_existing(self):
        self.assertIs(self.run_read(), self.read.return_value)
        self.d.tap.assert_called_once_with(self.sheet[-1])
        self.read.assert_called_once_with(self.d, self.pin, host="demo.slack.com", wait=True)

    def test_unsafe(self):
        for value in ("Add canvas", "Add Canvas", ""):
            self.sheet[-1] = self.row(value)
            with self.assertRaises(ValueError):
                self.run_read()
        self.sheet[-1:] = [self.row("A"),self.row("B")]
        with self.assertRaises(ValueError):
            self.run_read()
        self.d.tap.assert_not_called()
        self.read.assert_not_called()

    def test_change(self):
        self.d.view.side_effect = [self.sheet, self.sheet[:-1]+[self.row("Other")]]
        with self.assertRaises(ValueError):
            self.run_read()
        self.d.tap.assert_not_called()

    def test_wrong_channel(self):
        self.verify.return_value["channel_link"] += "9"
        with self.assertRaises(ValueError):
            self.run_read()
        self.open.assert_not_called()
        self.read.assert_not_called()

    def test_whitespace_is_not_editor_evidence(self):
        for value in ("\n", "  ", "\u200b", "\ufffc"):
            self.d.view = Mock(
                return_value=[dict(n("", "Title"),type="android.widget.TextView"),
                    dict(n("", "Open more actions"), clickable=True),
                    dict(n("", children=[dict(n("",value), type="android.widget.EditText")]),
                         type="android.webkit.WebView")])
            with self.assertRaises(ValueError):
                reader.canvas_snapshot(self.d)
        self.d.tap.assert_not_called()


class BlankEvidence(unittest.TestCase):
    def test_only_stable_pinned_blank(self):
        from unittest.mock import patch
        for mode in ("blank", "wrong", "changed"):
            fixture = Canvas()
            fixture.setUp()
            d = fixture.d
            d.view = Mock(side_effect=[fixture.screen("\n"), fixture.menu,
                                       fixture.screen("content" if mode == "changed" else "\n")])
            pin = "0"*64 if mode == "wrong" else fixture.pin
            with patch("time.sleep"):
                if mode == "blank":
                    self.assertEqual(reader.visible_canvas(d, pin, diagnose_blank=True),
                                     {"status":"unavailable","reason":"canvas_text_not_exposed"})
                else:
                    with self.assertRaises(ValueError):
                        reader.visible_canvas(d, pin, diagnose_blank=True)
            d.tap.assert_called_once_with(fixture.more)


class Fingerprint(unittest.TestCase):
    def fixture(self, second=None, text="\n"):
        c = Canvas()
        c.setUp()
        c.d.view = Mock(side_effect=[c.screen(text), c.menu, c.screen(text),
                                     c.menu, c.screen(text)])
        c.d.copy_link.side_effect = [c.link, second or c.link]
        c.d.cli.side_effect = [{"text":c.link},{},{"text":" "},
                               {"text":second or c.link},{},{"text":" "}]
        return c

    def test_blank(self):
        from unittest.mock import patch
        c = self.fixture()
        with patch("time.sleep"):
            result = reader.canvas_fingerprint(c.d, "demo.slack.com")
        self.assertEqual(result, {"status":"observed","link_sha256":c.pin,
                                  "text_exposed":False})
        self.assertEqual(c.d.copy_link.call_count, 2)

    def test_replaced_or_wrong_host(self):
        from unittest.mock import patch
        with patch("time.sleep"):
            c = self.fixture("https://demo.slack.com/docs/T12345678/F99999999")
            with self.assertRaises(ValueError):
                reader.canvas_fingerprint(c.d, "demo.slack.com")
            c = self.fixture()
            with self.assertRaises(ValueError):
                reader.canvas_fingerprint(c.d, "wrong.slack.com")

    def test_no_body_or_link(self):
        from unittest.mock import patch
        c = self.fixture(text="private")
        with patch("time.sleep"):
            result = reader.canvas_fingerprint(c.d, "demo.slack.com")
        self.assertEqual(result, {"status":"observed","link_sha256":c.pin,
                                  "text_exposed":True})
