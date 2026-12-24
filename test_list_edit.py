import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from waydroid_slack_mcp import server as s, reader


def node(text, kind='TextView', **kw):
    return dict(text=text, type='android.widget.'+kind, **kw)


class Device:
    def __init__(self):
        self.value = 'Alpha'
        self.editor = self.timeout = False
        self.taps = []
        self.position = '1 of 3'

    def view(self):
        if self.editor:
            return [node('Name'), node('Cancel'), node('Done'),
                    node(self.value, 'MultiAutoCompleteTextView', focused=True)]
        return [node('Item'), node('Demo\n'), node(self.position),
                node(self.value+'\n'), node('Back')]

    def visible(self, n):
        return True

    def tap(self, n):
        self._before_dispatch()
        self.taps.append(n['text'])
        self.editor = not self.editor
        if self.timeout and not self.editor:
            raise TimeoutError()

    def adb(self, mode, cmd):
        if cmd.startswith('input text '):
            self.value += cmd.split()[-1]


class Edit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Device()
        self.args = dict(position=1, total=3, old='Alpha', new='AlphaV2')
        self.tool = 'slack_rename_list_item'
        self.grant = dict(id='example', profile=dict(mode='rename_list_item'),
                          expires_at=int(time.time())+90)
        for p in (patch.object(s,'STATE',Path(tmp.name)), patch.object(s,'LIST_TITLE','Demo'),
                  patch.dict(s.schemas,{self.tool:s.LIST_EDIT_SCHEMA}),
                  patch.object(s,'load_grant',return_value=self.grant),
                  patch.object(reader,'open_device',return_value=self.d)):
            p.start()
            self.addCleanup(p.stop)
        self.grant['digest'] = s.digest(s.normalize(self.tool,self.args),{})

    def run_tool(self):
        return s.dispatch(self.tool,self.args)['status']

    def test_replay(self):
        self.assertEqual(self.run_tool(),'confirmed')
        self.assertEqual(self.run_tool(),'confirmed')
        self.assertEqual(self.d.taps,['Alpha\n','Done'])

    def test_timeout(self):
        self.d.timeout = True
        self.assertEqual(self.run_tool(),'unknown')
        self.assertEqual(self.run_tool(),'unknown')
        self.assertEqual(self.d.taps,['Alpha\n','Done'])

    def test_wrong_row(self):
        self.d.position = '2 of 3'
        self.assertEqual(self.run_tool(),'not_submitted')
        self.assertFalse(self.d.taps)

    def test_expiry_and_binding(self):
        self.args['new']='AlphaV3'
        self.assertEqual(self.run_tool(),'not_submitted')
        self.args['new']='AlphaV2'
        self.grant['expires_at']=0
        self.assertEqual(self.run_tool(),'not_submitted')
        reader.open_device.assert_not_called()

    def test_last_frame_changed(self):
        from waydroid_slack_mcp.android import Channel, SLACK
        from unittest.mock import Mock
        d = self.d
        def tap(n):
            if n['text'] != 'Done':
                Device.tap(d, n)
                return
            ui = Channel()
            ui.foreground = lambda: SLACK
            ui.unlocked = Mock()
            ui._list_editor_check = d._list_editor_check
            frame = d.view()
            frame[-1]['text'] = 'Changed'
            n['ref'] = frame[2]['ref'] = '42'
            ui.cli = Mock(return_value={'elements':frame})
            ui._dispatch_tap = Mock()
            try:
                ui.tap(n)
            finally:
                d.dispatched = ui._dispatch_tap.called
        d.tap = tap
        self.assertEqual(self.run_tool(),'unknown')
        self.assertFalse(d.dispatched)
        self.assertEqual(self.run_tool(),'unknown')
        self.assertEqual(d.taps,['Alpha\n'])

    def test_replace_last(self):
        self.d.value = 'AlphaV2'
        self.args.update(old='AlphaV2', new='AlphaV3')
        self.grant['digest'] = s.digest(s.normalize(self.tool,self.args),{})
        with patch.object(self.d,'adb',side_effect=self.d.adb) as adb:
            self.assertEqual(self.run_tool(),'unknown')
            self.assertEqual(self.d.taps,['AlphaV2\n'])
            self.assertEqual(adb.call_count,2)

    def test_replace_success(self):
        self.d.value = 'AlphaV2'
        self.args.update(old='AlphaV2', new='AlphaV3')
        self.grant['digest'] = s.digest(s.normalize(self.tool,self.args),{})
        send = self.d.adb
        def key(mode,cmd):
            if cmd == 'input keyevent KEYCODE_DEL':
                self.d.value = self.d.value[:-1]
            else:
                send(mode,cmd)
        self.d.adb = key
        self.assertEqual(self.run_tool(),'confirmed')
        self.assertEqual(self.d.value,'AlphaV3')
        self.assertEqual(self.d.taps,['AlphaV2\n','Done'])

    def test_unfocused_existing_name(self):
        view, tap = self.d.view, self.d.tap
        def frame():
            nodes = view()
            if self.d.editor and len(self.d.taps) == 1:
                nodes[-1]['focused'] = False
            return nodes
        def focus(n):
            if n['text'] == 'Alpha':
                self.d._before_dispatch()
                self.d.taps.append('focus')
            else:
                tap(n)
        self.d.view, self.d.tap = frame, focus
        self.assertEqual(self.run_tool(),'confirmed')
        self.assertEqual(self.d.taps,['Alpha\n','focus','Done'])
