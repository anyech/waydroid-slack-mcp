import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from waydroid_slack_mcp import server as s
from waydroid_slack_mcp import todo_actions as a


class Flow(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.ui = UI()
        self.grant = dict(profile=dict(mode="todo"), expires_at=int(time.time())+300)
        for p in (patch.object(s,"STATE",Path(root.name)), patch.object(s,"load_grant",return_value=self.grant),
                  patch.object(s.reader,"open_device",return_value=self.ui),patch.object(s,"TODO_TITLE","Sample"),
                  patch.dict(s.schemas,a.schemas),patch('time.sleep')):
            p.start()
            self.addCleanup(p.stop)

    def call(self, op, **args):
        req=s.normalize(op,args)
        self.grant.update(id=op,digest=s.digest(req,{}))
        return s.dispatch(op,args)

    def test_cycle(self):
        for op, args, status in [(a.CREATE,dict(local="2099-01-01T12:00+00:00",timezone="UTC"),"confirmed"),
                                 (a.CLEAR,{},"confirmed"),(a.COMPLETE,{},"confirmed")]:
            self.assertEqual(self.call(op,**args)["status"],status)
            self.assertTrue(self.call(op,**args)["replayed"])
        self.assertEqual(self.ui.events,["Create a to-do","Edit reminder","Clear reminder","Complete","Completed"])
        self.assertEqual(s.dispatch(a.READ,{})["state"],"completed")

    def test_timeout(self):
        self.ui.state="active"
        self.ui.timeout=True
        for _ in range(2):
            self.assertEqual(self.call(a.COMPLETE)["status"],"unknown")
        self.assertEqual(self.ui.events,["Complete"])

    def test_wrong_or_duplicate(self):
        self.ui.state="active"
        for names in (["Other"],["Sample","Sample"]):
            self.ui.names=names
            self.assertEqual(self.call(a.COMPLETE)["status"],"not_submitted")
        self.assertFalse(self.ui.events)


def n(text="", key="", children=None, **kw):
    return dict(text=text, identifier="com.Slack:id/"+key, children=children or [], **kw)


class UI:
    state="form"
    timeout=False
    names=["Sample"]
    def __init__(self):
        self.events=[]

    def visible(self,node):
        return True

    def adb(self,*args):
        return "UTC"

    def view(self):
        if self.state=="form":
            submit=n("Create a to-do",children=[n("Create a to-do")],clickable=True)
            return [dict(identifier="android:id/content",children=[
                n(self.names[0]+"\n"),n("When"),n("Thu, Jan 1"),n("Time"),n("12:00 PM"),
                n(children=[n("Close")]),n("To-do"),submit])]
        if self.state=="date":
            return [n("Cancel"),n("Thursday, January 1, 2099",checked=True)]
        if self.state=="menu":
            return [n("Clear reminder")]
        done=self.state=="completed"
        children=[]
        if self.state!="pending":
            for title in self.names:
                children.extend([n(title,"body"),n("Complete","complete_button"),
                                 n("Clear","clear_button"),n("Edit reminder" if self.state=="reminded"
                                 else "Set reminder","remind_button")])
        return [n(key="sk_toolbar",children=[n("To-dos")]),n(key="tab_layout",children=[
            n("Added by you 1",selected=not done),n("Completed",selected=done)]),
            n(key="view_pager",children=[n(key="recycler_view",children=children)])]

    def tap(self,node):
        self._before_dispatch()
        key=node["text"]
        if key not in ("Thu, Jan 1","Cancel"):
            self.events.append(key)
        self.state={"Thu, Jan 1":"date","Cancel":"form","Create a to-do":"reminded",
                    "Edit reminder":"menu","Clear reminder":"active","Complete":"pending",
                    "Completed":"completed"}[key]
        if self.timeout:
            raise TimeoutError()
