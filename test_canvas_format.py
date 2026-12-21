import json
import unittest
from unittest.mock import Mock

from test_channel import n
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel


class Format(unittest.TestCase):
    def setUp(self):
        self.device = Channel()
        self.device.size = (780,838)
        self.device.tap = Mock()
        self.device.foreground = Mock(return_value="com.Slack")
        self.device.unlocked = Mock()
        self.device.cli = Mock()
        self.nodes = [dict(n("", "Format"),visible=True), dict(n(""),visible=True, **{"content-desc":"Close"})]
        for name in ("Big heading","Medium heading","Small heading","body","Bold","private"):
            self.nodes.append(dict(n("",children=[dict(n("",name),visible=True)]),
                                   enabled=True,visible=True,clickable=True,checkable=True,
                                   selected=False,checked=name=="body"))

    def read(self):
        self.device.cli.return_value = {"rawData": json.dumps({"hierarchy":self.nodes})}
        return reader.check_layout(self.device,"canvas-format",None)

    def test_parent_checked_not_selected(self):
        report=self.read()
        self.assertEqual(report["checked"],["body"])
        self.assertIs(report["selection_verified"], False)
        self.assertNotIn("private",str(report))
        self.device.tap.assert_not_called()

    def test_ambiguous(self):
        for change in ("duplicate","missing","conflict"):
            with self.subTest(change=change):
                self.setUp()
                if change=="duplicate":
                    self.nodes.append(self.nodes[-2])
                elif change=="missing":
                    del self.nodes[-2]["checked"]
                else:
                    self.nodes[2]["checked"]=True
                with self.assertRaises(ValueError):
                    self.read()
