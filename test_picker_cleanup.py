import unittest
from unittest.mock import Mock,patch
from waydroid_slack_mcp.android import Channel,sha
from test_channel import n


@patch("time.sleep")
class PickerCleanup(unittest.TestCase):
    def setUp(self):
        ui = self.ui = Channel()
        ui.req = {"text":"sample"}
        ui.view = Mock(return_value=[n("title","Upload a file")])
        ui.field = Mock(return_value={"text":"sample"})
        ui.button = Mock()
        ui.foreground = Mock(return_value="com.android.documentsui")
        ui.cleanup = Mock()
        ui.adb = Mock(side_effect=lambda _,cmd,*a: "/sdcard/Download/wslack.demo"
                      if cmd.startswith("mktemp") else sha(b"content"))
        entries = [n("title",s) for s in ("Downloads","wslack.demo","sample.txt")]
        entries.append(n("breadcrumb_text","wslack.demo"))
        ui.check_tap_target = Mock(return_value="@e5")
        ui.cli = Mock(return_value={"elements": entries})

    def test_preflight_rejection(self,sleep):
        self.ui.check_tap_target.side_effect=["a","b","c","d",ValueError()]
        with self.assertRaises(ValueError):
            self.ui.attach("sample.txt",b"content")
        self.ui.cleanup.assert_called_once_with(last_only=True)

    def test_uncertain_click(self,sleep):
        self.ui.check_tap_target.side_effect=["a","b","c","d","e"]
        def cli(*args):
            if args == ("io","tap","e"):
                raise TimeoutError()
            return self.ui.cli.return_value
        self.ui.cli.side_effect=cli
        with self.assertRaises(TimeoutError):
            self.ui.attach("sample.txt",b"content")
        self.ui.cleanup.assert_not_called()
