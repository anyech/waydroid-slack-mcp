import unittest
from unittest.mock import Mock

from waydroid_slack_mcp.android import Android, SLACK


class BlankSurface(unittest.TestCase):
    def test_shell_only(self):
        ui = Android()
        ui.connect = Mock()
        ui.foreground = Mock(return_value=SLACK)
        nodes = [{"identifier":key} for key in ("com.Slack:id/action_bar_root",
                 "android:id/content","com.Slack:id/container","android:id/navigationBarBackground")]
        ui.view = Mock(return_value=nodes)
        self.assertEqual(ui.health()["reason"], "slack_surface_empty")
        nodes[:] = [{"identifier":"com.Slack:id/nav_search_text_input","clickable":True}]
        self.assertEqual(ui.health()["status"], "reachable")

    def test_loading_home_requires_empty_progress_region(self):
        import json
        ui=Android()
        ui.connect=Mock()
        ui.foreground=Mock(return_value=SLACK)
        ui.view=Mock(return_value=[dict(text=t) for t in ("Workspace menu","Home","DMs","Search")])
        def node(kind,children=None,**extra):
            return {"class":"android."+kind,"visible":True,"children":children or [],**extra}
        spinner=node("widget.ProgressBar")
        content=node("view.View")
        section=node("view.View",[content,node("view.View",[spinner])])
        raw=[node("view.View",**{"content-desc":"Workspace menu"}),
             node("view.View",[node("widget.TextView",text="Home")],selected=True),section]
        ui.cli=Mock(side_effect=lambda *args: {"rawData":json.dumps({"hierarchy":raw})})
        self.assertEqual(ui.health().get("reason"),"home_loading")
        content["children"]=[node("widget.TextView",text="private")]
        self.assertEqual(ui.health()["status"],"reachable")
        self.assertNotIn("private",str(ui.health()))
        content["children"]=[]
        spinner["visible"]=False
        self.assertEqual(ui.health()["status"],"reachable")
        spinner["visible"]=True
        raw[1]["selected"]=False
        self.assertEqual(ui.health()["status"],"reachable")
