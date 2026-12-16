import unittest

from waydroid_slack_mcp import server as s


class Portable(unittest.TestCase):
    def test_writer(self):
        self.assertIn("slack_add_reaction", s.schemas)

    def test_reader(self):
        self.assertNotIn("slack_read_visible", s.schemas)
        self.assertEqual(s.dispatch("slack_read_visible", {})["status"], "unavailable")


from test_channel import n
from waydroid_slack_mcp.android import Channel, walk


class Screen(unittest.TestCase):
    def setUp(self):
        self.a = Channel()
        self.a.size = (100, 100)
        self.row = n("message_layout", children=[n("msg_text", "Welcome 世界")])
        self.nodes = list(
            walk(
                [
                    n("toolbar_compose", children=[n("title", "demo")]),
                    n("messages_list", children=[self.row]),
                    n("message_input_field", "secret draft"),
                ]
            )
        )
        self.a.view = lambda: self.nodes

    def test_scope(self):
        from waydroid_slack_mcp.reader import visible

        self.assertEqual(visible(self.a, "demo", "WELCOME"), ["Welcome 世界"])
        self.assertEqual(visible(self.a, "demo", "secret"), [])
        with self.assertRaises(ValueError):
            visible(self.a, "other", "")
        self.row["rect"]["x"] = 110
        self.assertEqual(visible(self.a, "demo", ""), [])
