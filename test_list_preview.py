import io
import json
import unittest

from waydroid_slack_mcp.lists import preview


class ListPreview(unittest.TestCase):
    def setUp(self):
        self.plan = dict(name="private fixture", fields=[
            dict(name="Item", type="text"), dict(name="Due", type="date"),
            dict(name="State", type="select", options=["New", "Done"]),
            dict(name="Labels", type="multi_select", options=["A", "B"])],
            rows=[dict(Item="test", Due="2028-02-29", State="New", Labels=["A","B"])])

    def check(self):
        return preview(io.StringIO(json.dumps(self.plan)))

    def test_local(self):
        self.assertEqual(self.check(), dict(fields=4, rows=1, submitted=False, device_checked=False))

    def test_bad_cells(self):
        for key, value in (("Due","2027-02-29"),("Due","20280229"),("State","Other"),
                           ("Labels",["A","A"]),("Labels","A"),("Item",True),("Unknown","x")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.plan["rows"]=[{key:value}]
                self.check()

    def test_fields(self):
        for field in (dict(name="item",type="text"),dict(name="User",type="user"),
                      dict(name="X",type="select",options=["A","a"])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.plan["fields"]=self.plan["fields"][:4]+[field]
                self.check()

    def test_sharing(self):
        self.plan["share"]=["C12345678"]
        with self.assertRaises(ValueError):
            self.check()

    def test_duplicate_key(self):
        with self.assertRaises(ValueError):
            preview(io.StringIO(json.dumps(self.plan).replace('"Item":', '"Item":"x","Item":')))
