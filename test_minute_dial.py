import unittest
from unittest.mock import Mock, patch

from waydroid_slack_mcp.scheduling import set_minute


def dial(value):
    def n(t, x, y):
        return dict(text=t, rect=dict(x=x, y=y, width=20, height=20))
    return [n("Select time", 0, 0), n("Select minutes", 0, 1),
            n("09", 120, 330), n(f"{value:02d}", 240, 330),
            n("0 minutes", 522, 282), n("15 minutes", 636, 396),
            n("20 minutes",620,450)]


@patch("time.sleep")
class Dial(unittest.TestCase):
    def test_adjust(self, sleep):
        ui = Mock()
        ui.view.side_effect = [dial(0), dial(14), dial(14), dial(13)]
        set_minute(ui, dial(0), 13)
        self.assertEqual(ui.adb.call_count, 2)
        a, b = [call.args[1] for call in ui.adb.call_args_list]
        self.assertNotEqual(a,b)
        ui.tap.assert_not_called()

    def test_bounded(self, sleep):
        ui = Mock()
        ui.view.return_value = dial(14)
        with self.assertRaises(ValueError):
            set_minute(ui, dial(14), 13)
        self.assertEqual(ui.adb.call_count, 3)
        ui.tap.assert_not_called()

    def test_wrong_screen(self, sleep):
        ui = Mock()
        ui.view.return_value = []
        with self.assertRaises(ValueError):
            set_minute(ui, dial(0), 13)
        ui.adb.assert_not_called()
