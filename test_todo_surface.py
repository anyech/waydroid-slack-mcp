import unittest
from unittest.mock import Mock
from test_channel import n
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel, walk


class ToDoSurface(unittest.TestCase):
    def setUp(self):
        self.ui=Channel()
        self.ui.size=(780,838)
        self.ui.tap=self.ui.fill=self.ui.adb=Mock()
        self.tab=dict(n("", "Added by you 2"),selected=True)
        self.completed=n("", "Completed")
        self.action=dict(n("complete_button","Complete"),clickable=True)
        self.file=n("file_name","confidential.txt")
        self.row=n("",children=[n("file_frame_layout",children=[self.file]),self.action])
        self.listing=n("recycler_view",children=[n("compose_container"),self.row])
        self.root=[n("sk_toolbar",children=[n("","To-dos"),n("action_filter","Filter"),
                    n("action_create_reminder","Add to-do")]),
                   n("tab_layout",children=[self.tab,self.completed]),
                   n("view_pager",children=[self.listing])]
        self.ui.view=lambda:list(walk(self.root))

    def tearDown(self):
        self.ui.tap.assert_not_called()

    def test_counts_only(self):
        result=reader.todo_summary(self.ui)
        self.assertEqual(result,dict(status="ok",scope="added_by_you",displayed_count=2,
                         visible_file_cards=1,complete=False))

    def test_mismatch(self):
        for node,key,value in ((self.tab,"selected",False),(self.completed,"selected",True),
                               (self.tab,"text","Added by you 0"),(self.action,"text","Clear"),
                               (self.tab,"text","Completed 2")):
            original=node.get(key)
            node[key]=value
            with self.assertRaises(ValueError):
                reader.todo_summary(self.ui)
            node[key]=original

    def test_clipped_card(self):
        self.file["rect"]["y"]=900
        self.assertEqual(reader.todo_summary(self.ui)["visible_file_cards"],0)

    def test_todo_editor_is_not_a_message_composer(self):
        title=n("title","Add to-do")
        field=dict(n("message_input_field"),focused=True,type="android.widget.MultiAutoCompleteTextView")
        cancel=dict(n("action_cancel","Cancel"),clickable=True)
        done=dict(n("action_done","Done"),clickable=True)
        root=n("design_bottom_sheet",children=[title,n("message_send_bar",children=[field]),cancel,done])
        self.ui.view=lambda:list(walk([root]))
        check=lambda:reader.check_layout(self.ui,"todo-editor",None)
        self.assertEqual(check(),dict(status="matched",layout="todo-editor",empty=True))
        for node,key,value in ((title,"text","Message"),(field,"text","existing"),
                               (field,"focused",False),(done,"focused",True),
                               (cancel,"clickable",False),(done,"text","Send")):
            original=node.get(key)
            node[key]=value
            with self.assertRaises(ValueError):
                check()
            node[key]=original
        self.ui.view=lambda:list(walk([root,n("message_input_field")]))
        with self.assertRaises(ValueError):
            check()


class ReminderTime(unittest.TestCase):
    def test_checked_date_and_clock(self):
        from waydroid_slack_mcp.todos import reminder_time
        def run(clock):
            return reminder_time("Fri, Jan 1\ufffd",clock,"Friday, January 1, 2027","America/Los_Angeles")
        self.assertEqual(run("12:00 AM\ufffd"),"2027-01-01T00:00-08:00")
        self.assertEqual(run("12:00 PM"),"2027-01-01T12:00-08:00")
        for date,clock,selected in (("Sun, Nov 1","1:30 AM","Sunday, November 1, 2026"),
                                    ("Sun, Mar 8","2:30 AM","Sunday, March 8, 2026"),
                                    ("Fri, Jan 1","1:30 PM","Thursday, January 1, 2027"),
                                    ("Fri, Jan 1","1:30 PM","Friday, January 8, 2027"),
                                    ("Fri, Jan 1","1:30","Friday, January 1, 2027")):
            with self.assertRaises(ValueError):
                reminder_time(date,clock,selected,"America/Los_Angeles")

    def test_only_calendar_opened(self):
        def button(text):
            return dict(n("",text),type="android.widget.Button",clickable=True)
        date=button("Wed, Dec 23")
        fields=[button("Write a new to-do"),n("","When"),date,n("","Time"),button("1:30 AM"),
                n("",children=[n("","Close")]),n("","To-do"),
                dict(n("",children=[n("","Create a to-do")]),enabled=False)]
        def form(items):
            return list(walk([dict(n("",children=items),identifier="android:id/content")]))
        calendar=[n("","Cancel"),n("","OK"),n("","Dec 23, 2026"),
                  dict(n("","Today, Wednesday, December 23, 2026"),checked=True)]
        for changed in (False,True):
            d=Channel()
            d.size=(780,838)
            d.tap,d.back,d.fill=Mock(),Mock(),Mock()
            d.adb=Mock(return_value="America/Los_Angeles")
            after=fields.copy()
            if changed:
                after[4]=button("2:30 AM")
            d.view=Mock(side_effect=[form(fields),calendar,form(after)])
            if changed:
                with self.assertRaises(ValueError):
                    reader.inspect_todo_time(d)
            else:
                self.assertEqual(reader.inspect_todo_time(d)["displayed_local"],"2026-12-23T01:30-08:00")
            d.tap.assert_called_once_with(date)
            d.back.assert_called_once()
            d.fill.assert_not_called()


class TodoTimeGate(unittest.TestCase):
    def run_gate(self, args, zone="America/Los_Angeles", observed="America/Los_Angeles"):
        import json, io
        from unittest.mock import patch
        from waydroid_slack_mcp import server
        packet=dict(arguments=args,timezone=zone)
        with (patch("sys.argv", ["server","--check-todo-time"]),
              patch("sys.stdin",io.StringIO(json.dumps(packet))),
              patch("sys.stdout",new_callable=io.StringIO) as out,
              patch("sys.stderr",new_callable=io.StringIO),
              patch.object(server,"locked"),patch.object(reader,"open_device") as device,
              patch.object(reader,"inspect_todo_time",return_value=dict(
                  displayed_local="2026-12-23T01:30-08:00",timezone=observed,submitted=False))):
            code=0
            try:
                server.main()
            except SystemExit as exc:
                code=exc.code
            self.assertNotIn("secret",out.getvalue())
            return code, json.loads(out.getvalue() or "{}"),device.called

    def test_time_comparison(self):
        args=dict(title="secret",date_due="2026-12-23 01:30:00")
        for value in (args["date_due"],"2026-12-23T09:30:00Z"):
            code,result,opened=self.run_gate(dict(args,date_due=value))
            self.assertEqual(code,0)
            self.assertTrue(result["time_matched"] and opened)
            self.assertFalse(result["submitted"])
        for code,result,opened in (
            self.run_gate(dict(args,date_due="2026-12-23 01:31:00")),
            self.run_gate(args,observed="America/Denver")):
            self.assertEqual(code,1)
            self.assertFalse(result["time_matched"])
            self.assertTrue(opened)

    def test_invalid_pre_device(self):
        for due in (None,True,"2026-12-23 01:30:01","2026-11-01 01:30:00","2026-03-08 02:30:00"):
            code,_,opened=self.run_gate(dict(title="secret",date_due=due))
            self.assertEqual(code,"invalid_todo_time_request")
            self.assertFalse(opened)
