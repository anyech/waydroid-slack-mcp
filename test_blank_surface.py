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
