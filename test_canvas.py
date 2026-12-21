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
