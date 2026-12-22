import unittest
from unittest.mock import Mock,patch
from waydroid_slack_mcp import reader,server
from waydroid_slack_mcp.android import Channel
from test_scan import screen
from test_channel import n
from hashlib import sha256

URL="https://demo.slack.com/archives/C12345678/p1700000000000001"
PROFILE={"author":"Alex","sha256":sha256(b"root").hexdigest()}

class OpenThread(unittest.TestCase):
    def device(self):
        d=Channel()
        d.size=(780,838)
        d.header=d.hide_keyboard=d.empty=d.wait_clipboard=Mock()
        d.view=Mock(return_value=[])
        d.solo_channel=Mock(return_value=True)
        d.open_thread=Mock()
        d.link=Mock(return_value="1700000000.000001")
        d.anchor_pages=Mock(return_value=[([],screen("unrelated")[2]),([],screen("root")[2])])
        return d

    def test_narrow(self):
        d=self.device()
        reader.open_scan_thread(d,"demo",URL,PROFILE)
        d.link.assert_called_once_with("root")
        d.open_thread.assert_called_once_with(readback=True)

    def test_mismatch(self):
        for mode in ("multi","digest","wrong_ts","draft"):
            d=self.device()
            if mode=="multi":d.solo_channel.return_value=False
            if mode=="wrong_ts":d.link.return_value="1700000000.000002"
            if mode=="draft":d.empty=Mock(side_effect=ValueError)
            with self.assertRaises(ValueError):
                reader.open_scan_thread(d,"demo",URL,PROFILE if mode!="digest" else PROFILE|{"sha256":"a"*64})
            d.open_thread.assert_not_called()
            if mode!="wrong_ts":d.link.assert_not_called()

    def test_clipped_parent_never_uses_center(self):
        d=self.device()
        d.unlocked=Mock()
        d.foreground=Mock(return_value="com.Slack")
        d.adb=Mock()
        d.tap=Mock()
        d.scan_parent_margin=True
        nodes=screen("root")
        box=nodes[2]
        box["rect"]["x"]=0
        row=box["children"][0]
        row["rect"].update(x=0,width=300,height=184)
        row["children"][0]["rect"].update(x=80,width=200,height=184)
        with patch("time.sleep"):
            d.press_parent(nodes,row)
        d.tap.assert_not_called()
        d.adb.assert_called_once()

    def test_dispatch_rejects_resume_or_missing_proofs(self):
        name="slack_scan_thread"
        args=dict(pages=1,open_from_channel=True,include_parent=True,include_links=True,direction="newer")
        with patch.dict(server.schemas,{name:{"type":"object"}}),patch.object(reader,"read") as read:
            for change in ({"cursor":"a"*64},{"include_links":False},{"include_parent":False},{"direction":"older"}):
                self.assertEqual(server.dispatch(name,args|change)["reason"],"invalid_scan_options")
            read.assert_not_called()


class PeerRead(unittest.TestCase):
    def setUp(self):
        self.profile = PROFILE | {"peer_workspace":"Example"}
        self.d = OpenThread().device()
        self.d.solo_channel.return_value = False
        self.d.submit = self.d.fill = Mock()
        self.d.thread_link = Mock(return_value="1700000000.000001")
        self.d.reveal_parent = Mock()
        self.verify = self.enterContext(patch.object(reader, "verified_channel_details",
            return_value={"channel_link":URL.rsplit("/",1)[0]}))
        self.d.toolbar = Mock(return_value=n("toolbar_compose",children=[
            n("label","Private"), n("title","demo"), n("count","12 members")]))
        self.d.view.return_value = screen("root")
        self.d.anchor_pages.return_value = [(self.d.view.return_value,self.d.view.return_value[2])]

    def tearDown(self):
        self.d.submit.assert_not_called()

    def test_verified_peer(self):
        reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.verify.assert_called_once_with(self.d, {"workspace":"Example","channel":"demo"},
                                            URL.rsplit("/",1)[0], from_channel=True)
        self.d.link.assert_called_once_with("root","Alex")
        self.d.open_thread.assert_called_once_with(readback=True)
        self.d.thread_link.assert_called_once()
        self.assertFalse(self.d.by_timestamp)

    def test_invalid(self):
        for change in ({"peer_workspace":""},{"author":"Other"},{"sha256":"0"*64}):
            with self.assertRaises(ValueError):
                reader.open_scan_thread(self.d,"demo",URL,self.profile|change)
        self.d.link.assert_not_called()
        self.d.open_thread.assert_not_called()

    def test_mismatch(self):
        self.verify.return_value = {"channel_link":URL.rsplit("/",1)[0]+"9"}
        with self.assertRaises(ValueError):
            reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.d.link.assert_not_called()
        self.verify.return_value = {"channel_link":URL.rsplit("/",1)[0]}
        self.d.link.return_value = "1700000000.000009"
        with self.assertRaises(ValueError):
            reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.d.open_thread.assert_not_called()

    def test_wrong_thread_after_open(self):
        self.d.thread_link.return_value = "1700000000.000009"
        with self.assertRaises(ValueError):
            reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.d.thread_link.assert_called_once()

    def test_only_private_group_with_author(self):
        fields = self.d.toolbar.return_value["children"]
        for privacy, count in (("Public","12 members"), ("Private","1 member"),
                               ("Private","12 members")):
            fields[0]["text"], fields[2]["text"] = privacy, count
            if privacy == "Private" and count == "12 members":
                self.d.view.return_value[2]["children"][0]["children"].pop()
            with self.assertRaises(ValueError):
                reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.d.link.assert_not_called()
        self.d.open_thread.assert_not_called()

    @patch("time.sleep")
    def test_no_replies_never_opens_composer(self, _):
        self.d.open_thread = Channel.open_thread.__get__(self.d)
        self.d.row = Mock(return_value=self.d.view.return_value[2]["children"][0])
        self.d.tap = Mock()
        self.d.press_parent = Mock()
        with self.assertRaises(ValueError):
            reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.d.tap.assert_not_called()
        self.d.press_parent.assert_not_called()
