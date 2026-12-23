import unittest
from unittest.mock import Mock, patch
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel, walk
from test_channel import n


@patch("time.sleep")
class ChannelSearch(unittest.TestCase):
    def setUp(self):
        self.ui = Channel()
        self.ui.size = (780,838)
        self.ui.tap, self.ui.fill = Mock(), Mock()
        self.prefix = "in:#demo "
        self.query = self.prefix + "after:2026-12-19"

    def screen(self, text, results=False, channel="demo"):
        field = n("nav_search_text_input",text)
        field.update(type="android.widget.MultiAutoCompleteTextView",focused=not results)
        nodes = [n("nav_search_bar", children=[field])]
        if results:
            tab = n("tab","Messages 7")
            tab["selected"] = True
            row = n("row",children=[n("search_channel_name",channel),n("name","Alex"),n("msg_text","sample")])
            row["type"] = "android.widget.RelativeLayout"
            nodes.extend([n("nav_search_tab_layout",children=[tab]),n("recyclerview",children=[row])])
        elif text == self.query:
            item = n("container",children=[n("title",text+" ∙ Search in Slack")])
            item["clickable"] = True
            nodes.append(item)
        return list(walk(nodes))

    def test_scoped(self,sleep):
        self.ui.view = Mock(side_effect=[self.screen(self.prefix),self.screen(self.query),self.screen(self.query,True)])
        result = reader.workspace_search(self.ui,{"channel":"demo"},"after:2026-12-19")
        self.assertEqual(result["messages"],[{"author":"Alex","text":"sample"}])
        self.assertEqual(result["displayed_total"],7)
        self.assertFalse(result["complete"])
        self.ui.fill.assert_called_once_with(self.query)
        self.ui.tap.assert_called_once()

    def test_wrong_scope(self,sleep):
        self.ui.view = Mock(return_value=self.screen("in:#other "))
        for q in ("after:2026-12-19","hello OR world","in:other","one\ntwo"):
            with self.assertRaises(ValueError):
                reader.workspace_search(self.ui,{"channel":"demo"},q)
        self.ui.view.assert_called_once()
        self.ui.fill.assert_not_called()
        self.ui.tap.assert_not_called()

    def test_mixed_results(self,sleep):
        self.ui.view = Mock(side_effect=[self.screen(self.prefix),self.screen(self.query),self.screen(self.query,True,"other")])
        with self.assertRaises(ValueError):
            reader.workspace_search(self.ui,{"channel":"demo"},"after:2026-12-19")

    def test_clipped_last_row(self,sleep):
        nodes = self.screen(self.query,True)
        listing = next(n for n in nodes if n.get("identifier")=="com.Slack:id/recyclerview")
        listing["children"].append(n("last",children=[n("search_channel_name","demo"),n("name","Alex")]))
        listing["children"][-1]["type"]="android.widget.RelativeLayout"
        self.assertEqual(len(reader.channel_results(self.ui,nodes,"demo")["messages"]),1)

    def test_scan_existing_results(self,sleep):
        first = self.screen(self.query,True)
        box = next(x for x in first if x.get("identifier")=="com.Slack:id/recyclerview")
        box["rect"].update(width=300,height=400)
        self.ui.view = Mock(return_value=first)
        self.ui.adb = Mock()
        result = reader.scan_search(self.ui,"demo","after:2026-12-19",2)
        self.assertEqual(result["possible_overlap"],[1])
        self.assertEqual([len(page) for page in result["pages"]],[1,1])
        self.assertFalse(result["complete"])
        self.ui.adb.assert_called_once()
        self.ui.tap.assert_not_called()
        self.ui.fill.assert_not_called()

    def test_scan_changed(self,sleep):
        first = self.screen(self.query,True)
        next(x for x in first if x.get("identifier")=="com.Slack:id/recyclerview")["rect"].update(width=300,height=400)
        self.ui.adb = Mock()
        changed = self.screen(self.query,True)
        next(x for x in changed if x.get("selected"))["text"]="Messages 8"
        for second in (self.screen(self.query+" changed",True),self.screen(self.query,True,"other"),changed):
            self.ui.view = Mock(side_effect=[first,second])
            with self.assertRaises(ValueError):
                reader.scan_search(self.ui,"demo","after:2026-12-19",2)
        self.ui.fill.assert_not_called()

    def test_clipped_first_row_without_channel_is_not_returned(self,sleep):
        nodes = self.screen(self.query,True)
        listing = next(n for n in nodes if n.get("identifier")=="com.Slack:id/recyclerview")
        clipped = n("first",children=[n("name","Sam"),n("msg_text","unverified")])
        clipped["type"]="android.widget.RelativeLayout"
        listing["children"].insert(0,clipped)
        self.assertEqual(reader.channel_results(self.ui,nodes,"demo")["messages"],[{"author":"Alex","text":"sample"}])

    def test_resolve_verified_result(self,sleep):
        from test_scan import screen
        from copy import deepcopy
        search = self.screen(self.query,True)
        hit = next(x for x in search if x.get("type")=="android.widget.RelativeLayout")
        hit["clickable"] = True
        hit["children"].extend([n("message_time","9:56 PM"), n("search_message_date","Yesterday")])
        posted = screen("sample")
        row = next(x for x in posted if x.get("identifier")=="com.Slack:id/message_layout")
        clock = n("message_time","9:56 PM")
        clock["rect"]["y"] = 80
        row["children"].append(clock)
        base = "https://demo.slack.com/archives/C12345678"
        self.ui.adb = Mock(side_effect=lambda _,cmd: "America/Los_Angeles" if "timezone" in cmd else "2026-12-21")
        self.ui.copy_message_url = Mock()
        self.ui.back = Mock()
        def run(url):
            self.ui.view = Mock(side_effect=[search,posted,posted,search])
            self.ui.copy_message_url.return_value = url
            return reader.resolve_search(self.ui,"demo","after:2026-12-19",base,0)
        good = base+"/p1797832572123456"
        self.assertEqual(run(good)["ts"],"1797832572.123456")
        for wrong in (good.replace("C12345678","C12345679"),base+"/p1797829980654321"):
            with self.assertRaises(ValueError):
                run(wrong)
        posted[2]["children"].append(deepcopy(row))
        with self.assertRaises(ValueError):
            run(good)

    def test_absolute_result_date(self, sleep):
        from test_scan import screen
        base = "https://demo.slack.com/archives/C12345678"
        posted = screen("sample")
        clock = n("message_time","9:56 PM")
        clock["rect"]["y"] = 80
        posted[2]["children"][0]["children"].append(clock)
        self.ui.copy_message_url = Mock(return_value=base+"/p1797832572123456")
        self.ui.back = Mock()
        self.ui.adb = Mock(side_effect=lambda _,cmd: "America/Los_Angeles" if "timezone" in cmd else "2027-01-01")
        def run(day):
            search = self.screen(self.query,True)
            hit = next(x for x in search if x.get("type")=="android.widget.RelativeLayout")
            hit["clickable"] = True
            hit["children"].extend([n("message_time","9:56 PM"), n("search_message_date",day)])
            self.ui.view = Mock(side_effect=[search,posted,posted,search])
            return reader.resolve_search(self.ui,"demo","after:2026-12-19",base,0)
        for invalid in ("Dec 20", "12/20/26", "Feb 29, 2026"):
            with self.assertRaises(ValueError):
                run(invalid)
        self.ui.tap.assert_not_called()
        self.assertEqual(run("Dec 20, 2026")["ts"], "1797832572.123456")
        for mismatch in ("Dec 20, 2025", "Dec 21, 2026"):
            with self.assertRaises(ValueError):
                run(mismatch)

    def test_missing_original_returns_to_search(self,sleep):
        from test_scan import screen
        search = self.screen(self.query,True)
        hit = next(x for x in search if x.get("type")=="android.widget.RelativeLayout")
        hit["clickable"] = True
        hit["children"].extend([n("message_time","9:56 PM"), n("search_message_date","Yesterday")])
        self.ui.adb = Mock(side_effect=lambda _,cmd: "America/Los_Angeles" if "timezone" in cmd else "2026-12-21")
        self.ui.back = Mock()
        self.ui.view = Mock(side_effect=[search,screen("other message"),search])
        with self.assertRaises(ValueError):
            reader.resolve_search(self.ui,"demo","after:2026-12-19","https://demo.slack.com/archives/C12345678",0)
        self.ui.back.assert_called_once()

    def test_scoped_long_neighbor(self,sleep):
        from test_scan import screen
        search = self.screen(self.query,True)
        hit = next(x for x in search if x.get("type")=="android.widget.RelativeLayout")
        hit["clickable"] = True
        hit["children"].extend([n("message_time","9:56 PM"), n("search_message_date","Yesterday")])
        base = "https://demo.slack.com/archives/C12345678"
        tall = screen("neighbor")
        tall[2]["children"][0]["rect"]["height"] = 350
        posted = screen("sample")
        clock = n("message_time","9:56 PM")
        clock["rect"]["y"] = 80
        posted[2]["children"][0]["children"].append(clock)
        self.ui.back = Mock()
        self.ui.copy_message_url = Mock(return_value=base+"/p1797832572123456")
        def run(pages,enabled=True):
            self.ui.adb = Mock(side_effect=lambda _,cmd: "America/Los_Angeles" if "timezone" in cmd else "2026-12-21")
            self.ui.view = Mock(side_effect=[search,*pages,search])
            return reader.resolve_search(self.ui,"demo","after:2026-12-19",base,0,scroll=enabled)
        with self.assertRaises(ValueError):
            run([tall],False)
        self.assertEqual(self.ui.adb.call_count,2)
        with self.assertRaises(ValueError):
            run([tall]*8)
        self.assertEqual(self.ui.adb.call_count,9)
        clock["text"]="9:55 PM"
        with self.assertRaises(ValueError):
            run([tall,posted])
        self.ui.copy_message_url.assert_not_called()
        clock["text"]="9:56 PM"
        self.assertEqual(run([tall]*5+[posted,posted])["ts"],"1797832572.123456")
        self.assertEqual(self.ui.adb.call_count,7)
        tall[2]["children"].append(n("message_layout"))
        self.assertEqual(run([tall,posted,posted])["ts"],"1797832572.123456")

    def empty_results(self, count=0, marker=True, stale=False):
        nodes = self.screen(self.query, True)
        next(x for x in nodes if x.get("selected"))["text"] = f"Messages {count}"
        box = next(x for x in nodes if x.get("identifier")=="com.Slack:id/recyclerview")
        if not stale:
            box["children"].clear()
        if marker:
            box["children"].append(n("empty_search_view",children=[n("label","Nothing turned up")]))
        return list(walk([nodes[0], next(x for x in nodes if x.get("identifier")=="com.Slack:id/nav_search_tab_layout"),box]))

    def test_empty_after_loading(self,sleep):
        self.ui.view = Mock(side_effect=[self.screen(self.prefix), self.screen(self.query),
                                        self.empty_results(marker=False),self.empty_results()])
        result = reader.channel_search(self.ui,"demo","after:2026-12-19")
        self.assertEqual(result["messages"],[])
        self.assertEqual(result["displayed_total"],0)
        self.assertFalse(result["complete"])

    def test_empty_scan_does_not_swipe(self,sleep):
        self.ui.view = Mock(return_value=self.empty_results())
        self.ui.adb = Mock()
        result = reader.scan_search(self.ui,"demo","after:2026-12-19",3)
        self.assertEqual(result["stop"],"empty_results")
        self.ui.adb.assert_not_called()

    def test_inconsistent_empty(self,sleep):
        for nodes in (self.empty_results(marker=False),self.empty_results(count=1),
                      self.empty_results(stale=True),self.empty_results(count=1,stale=True)):
            with self.assertRaises(ValueError):
                reader.channel_results(self.ui,nodes,"demo")

    def test_calendar_dates(self,sleep):
        for query in ("on:2026-02-29","after:2026-13-01","before:0000-01-01"):
            with self.assertRaises(ValueError):
                reader.channel_query("demo",query)
        self.assertTrue(reader.channel_query("demo","on:2024-02-29"))

    def file_screen(self,total=0,empty=True):
        nodes = self.screen(self.query,True)
        bar = nodes[0]
        tab = n("tab",f"Files {total}")
        tab.update(selected=True,clickable=True)
        content = n("compose_view",children=[n("label","Nothing turned up")] if empty else [])
        return list(walk([bar,n("nav_search_tab_layout",children=[tab]),n("pager",children=[content])]))

    def test_file_count_requires_consistent_evidence(self,sleep):
        for nodes in (self.file_screen(empty=False),self.file_screen(2),self.screen(self.query,True)):
            self.ui.view = Mock(return_value=nodes)
            with self.assertRaises(ValueError):
                reader.channel_file_count(self.ui,"demo","after:2026-12-19")
        self.ui.tap.assert_not_called()
        self.ui.fill.assert_not_called()

    def test_file_count_only(self,sleep):
        for total in (0,2):
            self.ui.view = Mock(return_value=self.file_screen(total,not total))
            result = reader.channel_file_count(self.ui,"demo","after:2026-12-19")
            self.assertEqual(result["displayed_total"],total)
            self.assertFalse(result["complete"])
            self.assertNotIn("files",result)
        with self.assertRaises(ValueError):
            reader.channel_file_count(self.ui,"other","after:2026-12-19")

    def test_sender_filters_stay_scoped(self,sleep):
        for sender in ("from:me","from:@Alex","from:@alex.r-1"):
            query = "sample "+sender+" after:2026-12-19"
            self.query = self.prefix+query
            self.ui.view = Mock(side_effect=[self.screen(self.prefix),self.screen(self.query),
                                             self.screen(self.query,True)])
            result = reader.channel_search(self.ui,"demo",query)
            self.ui.fill.assert_called_with(self.query)
            self.assertEqual(result["messages"][0]["author"],"Alex")

    def test_reject_ambiguous_sender(self,sleep):
        self.ui.view = Mock()
        for query in ("from:@","from:me from:@alex","from:@alex in:#other","from:@alex OR other",
                      "from:@here","from:@channel","from:@everyone","from:@alex\nother","from:@alex:other"):
            with self.assertRaises(ValueError):
                reader.channel_search(self.ui,"demo",query)
        self.ui.view.assert_not_called()

    def test_thread_pin_and_reaction_filters(self,sleep):
        for modifier in ("is:thread","has:pin","has::eyes:","hasmy::white_check_mark:","has::+1:"):
            query = f"from:me {modifier} after:2026-12-19"
            self.query = self.prefix + query
            self.ui.view = Mock(side_effect=[self.screen(self.prefix),self.screen(self.query),
                                              self.screen(self.query,True)])
            self.assertEqual(reader.channel_search(self.ui,"demo",query)["displayed_total"],7)
            self.ui.fill.assert_called_with(self.query)

    def test_reject_modifier_escape(self,sleep):
        self.ui.view = Mock()
        for query in ("is:thread in:#other","has:pin OR test","has::a:in:#other",
                      "has::a","hasmy::a\nb:","has:::","has:unknown","is:unknown"):
            with self.assertRaises(ValueError):
                reader.channel_search(self.ui,"demo",query)
        self.ui.view.assert_not_called()

    def test_linked_search_pages(self, sleep):
        nodes = self.screen(self.query, True)
        next(x for x in nodes if x.get("identifier")=="com.Slack:id/recyclerview")["rect"].update(width=300,height=400)
        self.ui.view = Mock(return_value=nodes)
        self.ui.adb = Mock()
        base = "https://demo.slack.com/archives/C12345678"
        def hit(i):
            return dict(author="Alex", text="sample", ts=f"1700000000.{i:06}", permalink=base+f"/p1700000000{i:06}")
        with patch.object(reader, "resolve_search", side_effect=[hit(1),hit(1),hit(2)]):
            result = reader.scan_search(self.ui,"demo","after:2026-12-19",3,target=base)
        self.assertEqual([[x["ts"] for x in p] for p in result["pages"]],
                         [[hit(1)["ts"]],[],[hit(2)["ts"]]])
        self.assertFalse(result["complete"])
        self.assertEqual(self.ui.adb.call_count,2)

    def test_linked_search_changed(self, sleep):
        nodes = self.screen(self.query, True)
        self.ui.view = Mock(return_value=nodes)
        with patch.object(reader, "resolve_search", return_value=dict(author="Alex",text="changed",ts="1")):
            with self.assertRaises(ValueError):
                reader.scan_search(self.ui,"demo","after:2026-12-19",1,target="https://demo.slack.com/archives/C12345678")

    def test_linked_author_conflict(self, sleep):
        def page(author):
            nodes = self.screen(self.query, True)
            next(x for x in nodes if x.get("identifier")=="com.Slack:id/recyclerview")["rect"].update(width=300,height=400)
            next(x for x in nodes if x.get("identifier")=="com.Slack:id/name")["text"] = author
            return nodes
        self.ui.view = Mock(side_effect=[page(a) for a in ("Alex","Alex","Sam","Sam")])
        self.ui.adb = Mock()
        base = "https://demo.slack.com/archives/C12345678"
        hits = [dict(author=a,text="sample",ts="1700000000.000001",permalink=base+"/p1700000000000001") for a in ("Alex","Sam")]
        with patch.object(reader, "resolve_search", side_effect=hits) as lookup:
            with self.assertRaises(ValueError):
                reader.scan_search(self.ui,"demo","after:2026-12-19",2,target=base)
            self.assertEqual(lookup.call_count,2)

    def test_search_time_prefix_must_match_date(self, sleep):
        from test_scan import screen
        base = "https://demo.slack.com/archives/C12345678"
        posted = screen("sample")
        clock = n("message_time","9:56 PM")
        clock["rect"]["y"] = 80
        posted[2]["children"][0]["children"].append(clock)
        self.ui.copy_message_url = Mock(return_value=base+"/p1797832572123456")
        self.ui.back = Mock()
        self.ui.adb = Mock(side_effect=lambda _,cmd: "America/Los_Angeles" if "timezone" in cmd else "2026-12-21")
        def run(prefix):
            search = self.screen(self.query,True)
            hit = next(x for x in search if x.get("type")=="android.widget.RelativeLayout")
            hit["clickable"] = True
            hit["children"].extend([n("message_time",prefix+" at 9:56 PM"), n("search_message_date","Yesterday")])
            self.ui.view = Mock(side_effect=[search,posted,posted,search])
            return reader.resolve_search(self.ui,"demo","after:2026-12-19",base,0)
        with self.assertRaises(ValueError):
            run("Today")
        self.ui.tap.assert_not_called()
        self.assertEqual(run("Yesterday")["ts"], "1797832572.123456")

    def test_open_by_date_and_verify_thread_reply(self, sleep):
        from test_scan import screen
        base = "https://demo.slack.com/archives/C12345678"
        search = self.screen(self.query,True)
        hit = next(x for x in search if x.get("type")=="android.widget.RelativeLayout")
        hit["clickable"] = True
        date = n("search_message_date","Yesterday")
        hit["children"].extend([n("message_time","9:56 PM"), date])
        posted = screen("sample",thread=True)
        clock = n("message_time","9:56 PM")
        clock["rect"]["y"] = 80
        posted[1]["children"][0]["children"].append(clock)
        self.ui.copy_message_url = Mock()
        self.ui.back = Mock()
        self.ui.adb = Mock(side_effect=lambda _,cmd: "America/Los_Angeles" if "timezone" in cmd else "2026-12-21")
        def run(cid):
            self.ui.view = Mock(side_effect=[search,posted,posted,search])
            self.ui.copy_message_url.return_value = base+"/p1797832572123456?thread_ts=1797800000.000001&cid="+cid
            return reader.resolve_search(self.ui,"demo","after:2026-12-19",base,0)
        date["clickable"] = True
        with self.assertRaises(ValueError):
            run("C12345678")
        self.ui.tap.assert_not_called()
        date["clickable"] = False
        self.assertEqual(run("C12345678")["thread_ts"],"1797800000.000001")
        self.assertIs(self.ui.tap.call_args_list[0].args[0], date)
        with self.assertRaises(ValueError):
            run("C12345679")

        clock["text"] = "Yesterday at 9:56 PM"
        self.assertEqual(run("C12345678")["thread_ts"], "1797800000.000001")
        clock["text"] = "Today at 9:56 PM"
        with self.assertRaises(ValueError):
            run("C12345678")

    def test_native_multiline_excerpt(self, sleep):
        first = ["a"*40, "b"*40, "c"*40]
        snippet = " … ".join(first + ["next", ""])
        body = "\n".join(first + ["", "next line"])
        self.assertTrue(reader.search_text_matches(snippet,body))
        self.assertTrue(reader.search_text_matches(snippet,body.replace("\nb","\n    b",1)))
        for wrong in ("extra"+body,body.replace("b","d",1),body.replace("next","text"),
                      body.replace("\n"," "),body.replace("next line","next")):
            self.assertFalse(reader.search_text_matches(snippet,wrong))
        self.assertFalse(reader.search_text_matches("short … prefix … ", "short\nprefix here"))
        self.assertFalse(reader.search_text_matches(snippet.rstrip(" …"),body))

    def test_linked_search_coverage_is_per_call(self,sleep):
        base = "https://demo.slack.com/archives/C12345678"
        for total, expected in [(8,"partial"),(1,"count_matched"),(0,"count_matched")]:
            nodes = self.screen(self.query,True) if total else self.empty_results()
            next(x for x in nodes if x.get("selected"))["text"]=f"Messages {total}"
            next(x for x in nodes if x.get("identifier")=="com.Slack:id/recyclerview")["rect"].update(width=300,height=400)
            self.ui.view = Mock(return_value=nodes)
            self.ui.adb = Mock()
            hit = dict(author="Alex", text="sample", ts="1700000000.000001", permalink=base+"/p1700000000000001")
            with patch.object(reader,"resolve_search",return_value=hit):
                result=reader.scan_search(self.ui,"demo","after:2026-12-19",2,target=base)
            self.assertEqual(result["search_coverage"],dict(visible_total=total,verified=int(bool(total)),status=expected))
            self.assertFalse(result["complete"])

    def test_linked_stride_keeps_last_readable_header(self, sleep):
        nodes = self.screen(self.query, True)
        box = next(x for x in nodes if x.get("identifier")=="com.Slack:id/recyclerview")
        box["rect"].update(x=0,y=145,width=780,height=639)
        row = box["children"][0]
        for n0 in walk([row]):
            n0["rect"]["y"] = 373
        row["rect"].update(height=121,width=779)
        self.ui.view = Mock(return_value=nodes)
        self.ui.adb = Mock()
        base = "https://demo.slack.com/archives/C12345678"
        hit = dict(author="Alex",text="sample",ts="1700000000.000001",permalink=base+"/p1700000000000001")
        reader.scan_search(self.ui,"demo","after:2026-12-19",2)
        self.ui.adb.assert_called_once_with("shell","input swipe 390 624 390 304 500")
        self.ui.adb.reset_mock()
        with patch.object(reader,"resolve_search",return_value=hit):
            reader.scan_search(self.ui,"demo","after:2026-12-19",2,target=base)
        self.ui.adb.assert_called_once_with("shell","input swipe 390 624 390 435 500")

    def test_linked_search_replaced_same_text(self, sleep):
        base = "https://demo.slack.com/archives/C12345678"
        def page(day="Yesterday", clock="9:56 PM"):
            nodes = self.screen(self.query, True)
            row = next(x for x in nodes if x.get("type")=="android.widget.RelativeLayout")
            row["clickable"] = True
            row["children"].extend([n("search_message_date", day), n("message_time", clock)])
            return nodes

        def scan():
            reader.scan_search(self.ui, "demo", "after:2026-12-19", 1, target=base)

        self.ui.adb = Mock(side_effect=["America/Los_Angeles", "2026-12-21"])
        self.ui.view = Mock(side_effect=[page(), page(clock="9:55 PM"), []])
        with self.assertRaises(ValueError):
            scan()
        self.ui.tap.assert_not_called()

    def test_linked_return_checks_date_and_minute(self, sleep):
        base = "https://demo.slack.com/archives/C12345678"
        hit = dict(author="Alex", text="sample", ts="1700000000.000001", permalink=base+"/p1700000000000001")
        for field, old, new in [("search_message_date","Yesterday","Today"), ("message_time","9:56 PM","9:55 PM")]:
            with self.subTest(field=field):
                pages = [self.screen(self.query, True) for _ in range(2)]
                for nodes, value in zip(pages, (old,new)):
                    row = next(x for x in nodes if x.get("type")=="android.widget.RelativeLayout")
                    row["children"].append(n(field,value))
                self.ui.view = Mock(side_effect=pages)
                with patch.object(reader,"resolve_search",return_value=hit), self.assertRaises(ValueError):
                    reader.scan_search(self.ui,"demo","after:2026-12-19",1,target=base)

    def test_scoped_exact_phrase(self,sleep):
        for query in ('"marketing report" from:me after:2026-12-19',
                      'has:pin "季度 报告" "follow-up"'):
            self.assertEqual(reader.channel_query("demo",query),(self.prefix,self.prefix+query))

    def test_invalid_phrase_before_input(self,sleep):
        self.ui.view = Mock()
        for query in ('""','"missing end','"foo"bar','"one  two"','"foo" OR bar',
                      '"foo in:other"','"foo" in:#other','"foo\nbar"','"foo" "bar"x',
                      'prefix"foo"','"foo OR bar"','"x"  from:me'):
            with self.subTest(query=query), self.assertRaises(ValueError):
                reader.channel_search(self.ui,"demo",query)
        self.ui.view.assert_not_called()
        self.ui.fill.assert_not_called()

    def test_linked_page_retains_verified_identity(self,sleep):
        nodes = self.screen(self.query,True)
        self.ui.view = Mock(return_value=nodes)
        base = "https://demo.slack.com/archives/C12345678"
        hit = dict(author="Alex",text="sample",channel="C12345678",ts="1700000001.000001",
                   thread_ts="1700000000.000001",
                   permalink=base+"/p1700000001000001?thread_ts=1700000000.000001&cid=C12345678")
        with patch.object(reader,"resolve_search",return_value=hit):
            result=reader.scan_search(self.ui,"demo","after:2026-12-19",1,target=base)
        self.assertEqual(result["pages"][0][0],hit)

    def test_linked_cursor(self, sleep):
        base = "https://demo.slack.com/archives/C12345678"
        query = "after:2026-12-19"
        nodes = self.screen(self.query, True)
        reader.control(nodes, "recyclerview")["rect"].update(width=300,height=400)
        self.ui.view = Mock(return_value=nodes)
        self.ui.adb = Mock()
        def hit(i):
            return dict(author="Alex", text="sample", ts=f"1700000000.{i:06}",
                        permalink=base+f"/p1700000000{i:06}")
        def read(ids, cursor=None):
            with patch.object(reader,"resolve_search",side_effect=list(map(hit,ids))):
                return reader.scan_search(self.ui,"demo",query,len(ids)-int(bool(cursor)),
                                          target=base,cursor=cursor)
        token = read([1])["next_cursor"]
        self.assertTrue(token)
        with self.assertRaises(reader.StaleCursor):
            read([2,3],token)
        reader.control(nodes,"tab")["text"] = "Messages 8"
        with self.assertRaises(reader.StaleCursor):
            read([1,2],token)
        self.ui.adb.assert_not_called()
        reader.control(nodes,"tab")["text"] = "Messages 7"
        result = read([1,1,2],token)
        self.assertEqual(result["pages"],[[],[hit(2)]])
        self.assertEqual(result["search_coverage"]["verified"],1)
        self.assertNotEqual(result["next_cursor"],token)
        self.assertIsNone(read([1,1],token)["next_cursor"])
        self.ui.fill.assert_not_called()

    def test_unlinked_cursor_rejected_before_read(self,sleep):
        self.ui.view = Mock()
        with self.assertRaises(ValueError):
            reader.scan_search(self.ui,"demo","sample",1,cursor="a"*64)
        self.ui.view.assert_not_called()

    def test_cursor_visible_changes_stop_before_open(self, sleep):
        base = "https://demo.slack.com/archives/C12345678"
        query = "after:2026-12-19"
        nodes = self.screen(self.query, True)
        self.ui.view = Mock(return_value=nodes)
        self.ui.adb = Mock()
        hit = dict(author="Alex",text="sample",ts="1700000000.000001",
                   permalink=base+"/p1700000000000001")
        with patch.object(reader,"resolve_search",return_value=hit):
            token = reader.scan_search(self.ui,"demo",query,1,target=base)["next_cursor"]
        for key, value in (("tab","Messages 8"), ("name","Other"), ("msg_text","edited"),
                           ("search_message_date","Yesterday"), ("message_time","1:30 PM"),
                           ("nav_search_text_input","in:#demo sample")):
            with self.subTest(key=key), patch.object(reader,"resolve_search") as lookup:
                changed = self.screen(self.query, True)
                if key in ("search_message_date","message_time"):
                    reader.control(changed,"row")["children"].append(n(key,value))
                else:
                    reader.control(changed,key)["text"] = value
                self.ui.view.return_value = changed
                with self.assertRaises(reader.StaleCursor):
                    reader.scan_search(self.ui,"demo","sample" if key=="nav_search_text_input" else query,
                                       1,target=base,cursor=token)
                lookup.assert_not_called()
        self.ui.adb.assert_not_called()
        self.ui.tap.assert_not_called()
        self.ui.fill.assert_not_called()

    def test_legacy_search_checkpoint_rejected_without_view(self, sleep):
        self.ui.view = Mock()
        with self.assertRaises(reader.StaleCursor):
            reader.scan_search(self.ui, "demo", "sample", 1,
                               target="https://demo.slack.com/archives/C12345678", cursor="a"*64)
        self.ui.view.assert_not_called()

    def test_complete_multiline_search_rendering(self, sleep):
        snippet = "first … second … third"
        for suffix in ("", " (edited)"):
            self.assertTrue(reader.search_text_matches(snippet,"first\nsecond\nthird"+suffix))
        for wrong in ("first\nsecond\nthird more", "first\nsecond\nthird\nmore",
                      "first\n second\nthird", "first\nsecond\nthird (edited) (edited)",
                      "first\nsecond … third", "first\n\nsecond\nthird"):
            self.assertFalse(reader.search_text_matches(snippet,wrong))

    def test_month_day_requires_same_year_bounds(self, sleep):
        from datetime import date
        query = "from:me after:2026-12-19 before:2026-12-23"
        self.assertEqual(reader.bounded_month_day("Dec 20", query),date(2026,12,20))
        for day, q in (("Dec 24",query), ("Feb 29",query), ("Dec 20","after:2026-12-19"),
                       ("Dec 20",query+" before:2026-12-22"),
                       ("Dec 20","after:2025-12-19 before:2026-12-23")):
            with self.assertRaises(ValueError):
                reader.bounded_month_day(day,q)

    def test_relative_clock_requires_prior_link_and_body(self, sleep):
        import hashlib
        from test_scan import screen
        base = "https://demo.slack.com/archives/C12345678"
        link = base + "/p1797832572123456?thread_ts=1797800000.000001&cid=C12345678"
        pin = dict(permalink=link, body_sha256=hashlib.sha256(b"sample").hexdigest())
        query = "after:2026-12-19 before:2026-12-23"
        search = self.screen(self.prefix+query, True)
        hit = next(x for x in search if x.get("type")=="android.widget.RelativeLayout")
        hit["clickable"] = True
        hit["children"].extend([n("message_time","2d"), n("search_message_date","Dec 20")])
        posted = screen("sample",thread=True)
        clock = n("message_time","2d")
        clock["rect"]["y"] = 80
        posted[1]["children"][0]["children"].append(clock)
        self.ui.copy_message_url = Mock(return_value=link)
        self.ui.back = Mock()
        self.ui.adb = Mock(side_effect=lambda _,cmd: "America/Los_Angeles" if "timezone" in cmd else "2026-12-23")
        def run(**kw):
            self.ui.view = Mock(side_effect=[search,posted,posted,search])
            return reader.resolve_search(self.ui,"demo",query,base,0,**kw)
        with self.assertRaises(ValueError):
            run()
        for bad in ({"permalink":link},pin|dict(permalink=link.replace("C12345678","C12345679"))):
            with self.assertRaises(ValueError):
                run(known_message=bad)
        self.ui.tap.assert_not_called()
        with self.assertRaises(ValueError):
            run(known_message=pin|dict(body_sha256="a"*64))
        self.ui.copy_message_url.assert_not_called()
        with self.assertRaises(ValueError):
            run(known_message=pin|dict(permalink=link.replace("1797800000","1797800001")))
        other = link.replace("1797832572123456","1797832572654321")
        with self.assertRaises(ValueError):
            run(known_messages=[dict(pin,permalink=other),dict(pin,body_sha256="b"*64)])
        self.assertEqual(run(known_messages=[pin])["identity_basis"],"prior_link_and_body")
        result = run(known_message=pin)
        self.assertEqual(result["permalink"],link)
        self.assertEqual(result["identity_basis"],"prior_link_and_body")

    def test_batch_known_messages_and_checkpoint(self, sleep):
        base = "https://demo.slack.com/archives/C12345678"
        pin = dict(permalink=base+"/p1700000000000001",body_sha256="a"*64)
        other = dict(permalink=base+"/p1700000000000002",body_sha256="b"*64)
        self.ui.view = Mock(return_value=self.screen(self.query,True))
        def scan(pins, cursor=None):
            return reader.scan_search(self.ui,"demo","after:2026-12-19",1,
                                      target=base, known_messages=pins, cursor=cursor)
        for bad in ([],[pin,pin],[pin,dict(pin,body_sha256="b"*64)],
                    [dict(pin,permalink=pin["permalink"].replace("C12345678","C12345679"))]):
            with self.assertRaises(ValueError):
                scan(bad)
        self.ui.view.assert_not_called()
        hit = dict(author="Alex",text="sample",ts="1700000000.000001",
                   permalink=pin["permalink"],identity_basis="prior_link_and_body")
        with patch.object(reader,"resolve_search",return_value=hit) as lookup:
            first=scan([pin,other])
            self.assertEqual(first["pages"][0][0]["identity_basis"],"prior_link_and_body")
            self.assertEqual(scan([other,pin])["next_cursor"],first["next_cursor"])
            lookup.reset_mock()
            with self.assertRaises(reader.StaleCursor):
                scan([pin],first["next_cursor"])
            lookup.assert_not_called()
