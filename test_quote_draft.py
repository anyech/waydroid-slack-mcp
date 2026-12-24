import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from waydroid_slack_mcp import core
from waydroid_slack_mcp.android import Channel


class QuoteDraft(unittest.TestCase):
    def test_permissions(self):
        code = """
from waydroid_slack_mcp import server as s, core
a=dict(channel_id="C12345678",message="> sample",native=True)
d=s.normalize(s.DRAFT,a)
assert d==s.normalize(s.DRAFT_CHECK,dict(a,fresh=True))
assert len({core.digest(item,{}) for item in (d,s.normalize(s.SEND,a),
    s.normalize(s.DRAFT,dict(channel_id=a['channel_id'],message="sample")))})==3
for bad in ("plain", "> quote\\n<@U12345678|alex>", "> quote\\n<https://example.org/|Site>"):
    try: s.normalize(s.DRAFT,dict(a,message=bad))
    except ValueError: continue
    raise AssertionError()
"""
        subprocess.run([sys.executable,"-c",code],check=True,
                       env=dict(os.environ,WAYDROID_SLACK_DRAFTS="1"))

    def test_reserve_before_compose(self):
        for interrupted in (True,False):
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                req=dict(channel_id="C12345678",text="sample",native="> sample",
                         files=[],stage_draft=True)
                grant=dict(id="trial",digest=core.digest(req,{}),profile={})
                d=Channel()
                d.bind=d.header=d.empty=d.attest=Mock()
                d.view=Mock(return_value=[])
                d.field=Mock(return_value=dict(text="",focused=True))
                d.chips=Mock(return_value=[])
                d.ready=Mock()
                d.submit=Mock()
                def compose():
                    self.assertEqual(len(list(root.glob("*.pending"))),1)
                    if interrupted:
                        raise TimeoutError()
                d.compose=Mock(side_effect=compose)
                expected="draft_unknown" if interrupted else "draft_staged"
                for _ in range(2):
                    self.assertEqual(core.execute(req,grant,root,root,d)["status"],expected)
                d.compose.assert_called_once()
                d.submit.assert_not_called()
