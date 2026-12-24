import unittest
from unittest.mock import Mock
from waydroid_slack_mcp import reader


class VisibleList(unittest.TestCase):
    def setUp(self):
        self.d = Mock()
        self.d.visible.return_value = True
        self.nodes = self.d.view.return_value = [
            dict(type='android.view.View', text=s, rect=dict(y=y, height=24))
            for y, s in [(50, 'Demo'), (50, 'Open more actions'), (110, 'All items'),
                         (200, 'Completed, Not checked., Name, First., Assignee, Empty., Due Date, Empty.'),
                         (320, 'Completed, Not checked., Name, Empty., Assignee, Empty., Due Date, Empty.'),
                         (600, '2 of 2 items'), (700, 'Add Item')]]

    def test_read(self):
        r = reader.visible_list(self.d, 'Demo')
        self.assertEqual(r['displayed_names'], ['First', 'Empty'])
        self.assertFalse(r['complete'])
        self.d.tap.assert_not_called()

    def test_detail_rejects_before_tap(self):
        for position,total,name in ((2,2,"First"),(1,3,"First"),(2,2,"Empty")):
            with self.assertRaises(ValueError):
                reader.read_list(self.d, "Demo", dict(position=position,total=total,name=name))
        self.d.tap.assert_not_called()

    def test_conflict(self):
        for i, value in [(0, 'Wrong'), (2, 'Other view'), (5, '1 of 1 items'),
                         (3, self.nodes[3]['text'].replace('First', 'First., Assignee, Other'))]:
            with self.subTest(i=i), self.assertRaises(ValueError):
                self.d.view.return_value = [dict(n, text=value) if j == i else n
                                            for j, n in enumerate(self.nodes)]
                reader.visible_list(self.d, 'Demo')


class ListNavigation(unittest.TestCase):
    def setUp(self):
        from test_channel import n
        from waydroid_slack_mcp.android import Channel
        self.d = Channel()
        self.d.size = (780, 838)
        self.d.tap = Mock()

        def field(text, y, kind='android.widget.TextView', children=None):
            node = dict(n('', text, children), type=kind)
            node['rect']['y'] = y
            return node

        icon = field('List', 230, 'android.view.View')
        self.card = dict(field('', 230, 'android.view.View', [
            icon, field('Demo\n', 230), field('Private', 230)]), clickable=True)
        recent = dict(field('', 150, children=[field('Recently viewed', 150)]), clickable=True)
        self.rows = [field('Files', 50), recent, self.card]
        self.d.view = lambda: [dict(n(''), identifier='android:id/content', children=self.rows)]

    def test_reject(self):
        from copy import deepcopy
        for case in ('duplicate', 'wrong', 'clipped'):
            with self.subTest(case=case), self.assertRaises(ValueError):
                card = deepcopy(self.card)
                self.rows[2:] = [card]
                if case == 'duplicate':
                    self.rows.append(self.card)
                elif case == 'wrong':
                    card['children'][0]['text'] = 'Canvas'
                else:
                    card['rect']['y'] = 835
                reader.list_from_files(self.d, 'Demo')
        self.d.tap.assert_not_called()

    def test_unique(self):
        self.assertIs(reader.list_card(self.d, 'Demo'), self.card)
