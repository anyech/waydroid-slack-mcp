import unittest
from unittest.mock import Mock

from test_channel import n
from waydroid_slack_mcp import reader, server
from waydroid_slack_mcp.android import Channel, walk

PROFILE = dict(workspace="Demo", channel="general", workspace_id="workspace_title",
               channel_id="channel_title", heading="heading", listing="member_list",
               row="person", name="text_primary", handle="text_secondary", user_id="member_id")


def person(name, handle, uid):
    return n("person", children=[n("text_primary", name), n("text_secondary", handle),
                                 n("member_id", uid)])


def view():
    return list(walk([n("workspace_title", "Demo"), n("channel_title", "general"),
                      n("heading", "Members"),
                      n("member_list", children=[person("Alex", "alex", "U12345678"),
                                                person("Alex", "alex2", "W12345678")]),
                      n("popup", children=[person("Unrelated", "other", "U00000000")])]))


class Members(unittest.TestCase):
    def setUp(self):
        self.device = Channel()
        self.device.size = (780, 838)
        self.nodes = view()
        self.device.view = Mock(return_value=self.nodes)
        self.device.tap = self.device.fill = self.device.adb = Mock()

    def tearDown(self):
        self.device.tap.assert_not_called()

    def test_same_name(self):
        result = reader.members(self.device, PROFILE, "aLeX")
        self.assertFalse(result["complete"])
        self.assertEqual([x["id"] for x in result["members"]], ["U12345678", "W12345678"])
        self.assertEqual(reader.members(self.device, PROFILE, "other")["members"], [])
        self.assertEqual(len(reader.members(self.device, PROFILE, "alex2")["members"]), 1)

    def test_no_id(self):
        profile = {k:v for k,v in PROFILE.items() if k != "user_id"}
        self.assertIsNone(reader.members(self.device, profile, "")["members"][0]["id"])

    def test_mismatch(self):
        for index in (0, 1, 2):
            nodes = view()
            nodes[index]["text"] = "wrong"
            self.device.view.return_value = nodes
            with self.assertRaises(ValueError):
                reader.members(self.device, PROFILE, "")

    def test_bad_identity(self):
        for value in ("U12345678", "not an ID"):
            self.nodes[11]["text"] = value
            with self.assertRaises(ValueError):
                reader.members(self.device, PROFILE, "")

    def test_clipped(self):
        self.nodes[5]["rect"]["y"] = 20
        self.assertEqual(len(reader.members(self.device, PROFILE, "")["members"]), 1)

    def test_default(self):
        self.assertNotIn("slack_read_visible_members", server.schemas)
        self.assertEqual(server.dispatch("slack_read_visible_members", {})["status"], "unavailable")

    def test_no_readable_members_is_not_a_filter_miss(self):
        for state in ("empty", "clipped", "native_filter"):
            with self.subTest(state=state):
                nodes = view()
                listing = nodes[3]
                if state == "empty":
                    listing["children"] = []
                elif state == "clipped":
                    for row in listing["children"]:
                        row["rect"]["y"] = 100
                else:
                    nodes.append(n("multi_select_view", "alex"))
                self.device.view.return_value = nodes
                with self.assertRaises(ValueError):
                    reader.members(self.device, PROFILE, "other")
