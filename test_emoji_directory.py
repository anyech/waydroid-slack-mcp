import unittest
from unittest.mock import Mock

from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel, walk


def item(kind, text, y, clickable=False):
    return dict(type="android." + ("view." if kind == "View" else "widget.") + kind,
                text=text, rect=dict(x=40, y=y, width=50, height=25),
                children=[], clickable=clickable)


class EmojiDirectory(unittest.TestCase):
    def setUp(self):
        self.device = Channel()
        self.device.size = (780, 838)
        self.device.tap = self.device.adb = self.device.fill = Mock()
        self.panel = item("View", "", 435)
        self.panel["rect"].update(width=710, height=403)
        self.parts = self.panel["children"] = [
            item("TextView", "Emoji", 478), item("EditText", "", 546),
            item("View", "Custom", 637), item("TextView", "Custom", 691),
            item("ImageView", "demo icon", 730, True),
            item("ImageView", "clipped", 813, True)]
        self.device.view = lambda: list(walk([self.panel]))

    def tearDown(self):
        self.device.tap.assert_not_called()

    def test_visible_labels_not_codes(self):
        result = reader.visible_custom_emoji(self.device)
        self.assertEqual(result["labels"], ["demo icon"])
        self.assertFalse(result["complete"])
        self.assertTrue(result["untrusted"])

    def test_wrong_category_or_filter(self):
        for index, value in [(0, "GIFs"), (1, "query"), (2, "Custom other"), (3, "Recent")]:
            original = self.parts[index]["text"]
            self.parts[index]["text"] = value
            with self.assertRaises(ValueError):
                reader.visible_custom_emoji(self.device)
            self.parts[index]["text"] = original

    def test_duplicate_header_or_no_visible_icons(self):
        self.parts.append(self.parts[3])
        with self.assertRaises(ValueError):
            reader.visible_custom_emoji(self.device)
        self.parts.pop()
        self.parts[4]["clickable"] = False
        with self.assertRaises(ValueError):
            reader.visible_custom_emoji(self.device)


class Expansion(unittest.TestCase):
    def setUp(self):
        base = EmojiDirectory()
        base.setUp()
        self.d, self.panel = base.device, base.panel
        self.d.tap = Mock()
        self.handle = item("View", "", 422, True)
        self.handle["children"] = [item("View", "Drag handle", 440)]
        self.panel["children"].insert(0, self.handle)

    def expand(self, button):
        self.assertIs(button, self.handle)
        self.panel["rect"].update(y=32, height=806)
        self.panel["children"].insert(-1, item("ImageView", "another", 770, True))

    def test_expand_once(self):
        self.d.tap.side_effect = self.expand
        for _ in range(2):
            result = reader.visible_custom_emoji(self.d, expand=True)
            self.assertEqual(result["labels"], ["demo icon", "another"])
        self.d.tap.assert_called_once_with(self.handle)

    def test_no_handle(self):
        self.handle["children"].clear()
        with self.assertRaises(ValueError):
            reader.visible_custom_emoji(self.d, expand=True)
        self.d.tap.assert_not_called()

    def test_grid_replaced(self):
        def changed(button):
            self.expand(button)
            self.panel["children"][-3]["text"] = "other"
        self.d.tap.side_effect = changed
        with self.assertRaises(ValueError):
            reader.visible_custom_emoji(self.d, expand=True)
        self.d.tap.assert_called_once()


class Pagination(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.enterContext(patch("time.sleep"))
        base = EmojiDirectory()
        base.setUp()
        self.d, self.panel = base.device, base.panel
        self.panel["rect"].update(x=30, y=32, width=720, height=806)
        self.parts = self.panel["children"]
        for node in self.parts:
            node["rect"]["y"] -= 400
        self.parts[4:] = []
        self.d.adb = Mock()
        self.d.tap = Mock()
        self.grid(0)

    def grid(self, offset):
        del self.parts[4 if offset == 0 else 3:]
        for i in range(24):
            node = item("ImageView", f"item-{offset+i}", 330+i//4*65, True)
            node["rect"]["x"] += i%4 * 80
            node["rect"]["height"] = 50
            self.parts.append(node)

    def test_overlap(self):
        self.d.adb.side_effect = lambda *_: self.grid(8)
        result = reader.visible_custom_emoji(self.d, pages=2)
        self.assertEqual(result["overlap"], [16])
        self.assertEqual(len(result["pages"]), 2)
        self.assertFalse(result["complete"])
        self.d.tap.assert_not_called()
        self.d.adb.assert_called_once()

    def test_wrong_category_or_gap(self):
        def change(*args):
            self.grid(8)
            self.parts[2]["text"] = "Recent"
        self.d.adb.side_effect = change
        with self.assertRaises(ValueError):
            reader.visible_custom_emoji(self.d, pages=2)
        self.parts[2]["text"] = "Custom"
        self.d.adb.assert_called_once()

    def test_no_safe_lane(self):
        for n in self.parts[4:]:
            n["rect"]["x"] = 40 + (n["rect"]["x"] - 40) // 80 * 52
        with self.assertRaises(ValueError):
            reader.visible_custom_emoji(self.d, pages=2)
        self.d.adb.assert_not_called()

    def test_missing_overlap(self):
        self.d.adb.side_effect = lambda *_: self.grid(100)
        with self.assertRaises(ValueError):
            reader.visible_custom_emoji(self.d, pages=2)

    def test_resume(self):
        self.d.adb.side_effect = lambda *_: self.grid(8)
        first = reader.visible_custom_emoji(self.d, pages=2)
        self.d.adb.side_effect = lambda *_: self.grid(16)
        second = reader.visible_custom_emoji(self.d, pages=1, cursor=first["next_cursor"])
        self.assertEqual(second["pages"][0][0], "item-16")
        self.assertEqual(second["overlap"], [16])
        self.assertNotEqual(first["next_cursor"], second["next_cursor"])
        with self.assertRaises(reader.StaleCursor):
            reader.visible_custom_emoji(self.d, pages=1, cursor=first["next_cursor"])
        self.assertEqual(self.d.adb.call_count, 2)

    def test_stalled_resume(self):
        first = reader.visible_custom_emoji(self.d, pages=1)
        second = reader.visible_custom_emoji(self.d, pages=1, cursor=first["next_cursor"])
        self.assertIsNone(second["next_cursor"])
        self.assertEqual(second["pages"], [])
        self.assertFalse(second["complete"])

    def test_reject_changed_position(self):
        token = reader.visible_custom_emoji(self.d, pages=1)["next_cursor"]
        self.parts[4]["rect"]["y"] += 12
        with self.assertRaises(reader.StaleCursor):
            reader.visible_custom_emoji(self.d, pages=1, cursor=token)
        self.d.adb.assert_not_called()
