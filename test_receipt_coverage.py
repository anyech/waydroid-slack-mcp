import unittest
from parity_reads import receipt_coverage

BASE = "https://demo.slack.com/archives/C12345678"
ROOT = "1700000000.000001"


def message(i, parent=None):
    ts = f"1700000000.{i:06}"
    url = BASE + "/p" + ts.replace(".", "")
    if parent:
        url += f"?thread_ts={parent}&cid=C12345678"
    return dict(channel="C12345678", ts=ts, permalink=url, thread_ts=parent)


def receipt(m):
    return dict(status="confirmed",message_ts=m["ts"],permalink=m["permalink"])


def scan(*rows,scope="channel_viewports"):
    return dict(status="ok",scope=scope,complete=False,pages=[list(rows)],gap_detected=False)


class Coverage(unittest.TestCase):
    def test_equal_counts_do_not_imply_identity(self):
        a,b,c=map(message,(1,2,3))
        refs=[receipt(a),receipt(b)]
        self.assertEqual(receipt_coverage(refs,[scan(a,c)]),"missing")
        self.assertEqual(receipt_coverage(refs,[scan(a,b),scan(b)]),"duplicate")
        self.assertEqual(receipt_coverage(refs,[scan(a),scan(b,c)]),"known_once")
        self.assertEqual(receipt_coverage(refs,[scan(a,b)|{"gap_detected":True}]),"gap")
        self.assertEqual(receipt_coverage([], [scan()]),"invalid_reference")

    def test_reply_and_broadcast(self):
        m=message(3,ROOT)
        refs=[receipt(m)|{"broadcast_confirmed":True}]
        self.assertEqual(receipt_coverage(refs,[scan(m)]),"broadcast")
        self.assertEqual(receipt_coverage(refs,[scan(m|{"broadcast":True})]),"known_once")
        self.assertEqual(receipt_coverage(refs,[scan(m,scope="thread_viewports")]),"known_once")
        self.assertEqual(receipt_coverage(refs,[scan(message(3,"1700000000.000002"),scope="thread_viewports")]),"parent")
        self.assertEqual(receipt_coverage(refs,[scan(message(3),scope="thread_viewports")]),"invalid_candidate")

    def test_malformed_or_mixed(self):
        m=message(1)
        refs=[receipt(m)]
        for bad in (dict(m,channel="C12345679"),dict(m,ts="0"),dict(m,permalink=m["permalink"]+"?x=1"),
                    dict(m,permalink=m["permalink"].replace("demo.","other."))):
            self.assertEqual(receipt_coverage(refs,[scan(bad)]),"invalid_candidate")
        self.assertEqual(receipt_coverage(refs,[scan(m),scan(m,scope="linked_channel_search_viewports")]),"invalid_candidate")
        self.assertEqual(receipt_coverage([receipt(m)|{"status":"unknown"}],[scan(m)]),"invalid_reference")

    def test_parent_links_with_reply_metadata(self):
        root=message(1)
        observed=message(1,ROOT)|{"thread_ts":None}
        self.assertEqual(receipt_coverage([receipt(root)],[scan(observed)]),"known_once")

    def test_no_mixed_threads(self):
        a = message(3,ROOT)
        b = message(4,"1700000000.000002")
        self.assertEqual(receipt_coverage([receipt(a)],[scan(a,b,scope="thread_viewports")]),"parent")

    def test_explicit_parent_must_match_across_batches(self):
        reply = message(3, ROOT)
        refs = [receipt(reply)]
        page = scan(reply, scope="thread_viewports")
        def parent_only(row):
            return scan(scope="thread_viewports") | {"parent":row}
        self.assertEqual(receipt_coverage(refs, [parent_only(message(1)), page]), "known_once")
        self.assertEqual(receipt_coverage(refs, [page, parent_only(message(2))]), "parent")
        self.assertEqual(receipt_coverage(refs, [parent_only(message(2)), page]), "parent")
        for wrong in (reply, message(1) | {"channel":"C12345679"},
                      message(1) | {"permalink":BASE.replace("demo.", "other.")+"/p1700000000000001"}):
            with self.subTest(wrong=wrong):
                self.assertEqual(receipt_coverage(refs, [page | {"parent":wrong}]), "invalid_candidate")

class Traversal(unittest.TestCase):
    def test_chain_and_time_order(self):
        from parity_reads import channel_traversal
        a,b,c,d=map(message,(1,2,3,4))
        refs=[receipt(a),receipt(d)]
        def batch(rows,start,end):
            return scan(*rows)|dict(resume_cursor=start,next_cursor=end,
                stop="limit" if end else "channel_beginning",
                chronological_index=[[0,i] for i in range(len(rows))])
        first=batch([c,d],None,"a"*64)
        middle=batch([b],"a"*64,"b"*64)
        last=batch([a],"b"*64,None)
        self.assertEqual(channel_traversal(refs,[first,middle,last]),"boundary_linked")
        self.assertEqual(receipt_coverage(refs,[first,last]),"known_once")
        for batches in ([first,last],[last,first],[first,middle|dict(next_cursor="a"*64),last],
                        [first,middle,last|dict(stop="limit")],
                        [first,middle,last|dict(next_cursor="c"*64)]):
            self.assertEqual(channel_traversal(refs,batches),"chain")
        self.assertEqual(channel_traversal(refs,[first|dict(chronological_index=[[0,1],[0,0]]),middle,last]),"order")
        self.assertEqual(channel_traversal(refs,[batch([b,d],None,"a"*64),batch([c],"a"*64,"b"*64),last]),"order")
        self.assertEqual(channel_traversal(refs,[first,middle|dict(gap_detected=True),last]),"gap")
        self.assertEqual(channel_traversal(refs,[first,batch([],"a"*64,"b"*64),last]),"boundary_linked")
        self.assertEqual(channel_traversal(refs,[scan(a,d)]),"chain")

    def test_forward_thread_chain(self):
        from parity_reads import thread_traversal
        a,b,c=(message(i,ROOT) for i in (2,3,4))
        refs=[receipt(a),receipt(c)]
        def batch(rows,start,end):
            return scan(*rows,scope="thread_viewports")|dict(resume_cursor=start,next_cursor=end,
                direction="newer",stop="limit",chronological_index=[[0,i] for i in range(len(rows))])
        first=batch([a],None,"a"*64)|{"parent":message(1)}
        middle=batch([b],"a"*64,"b"*64)
        last=batch([c],"b"*64,"c"*64)
        def check(*parts):
            return thread_traversal(refs,list(parts))
        self.assertEqual(check(first,middle,last),"thread_linked")
        self.assertEqual(check(first,last),"chain")
        self.assertEqual(check(first,middle|dict(direction="older"),last),"chain")
        self.assertEqual(check(first,middle,last|dict(next_cursor="a"*64)),"chain")
        self.assertEqual(check(first,middle,last|dict(parent=message(1))),"parent")
        self.assertEqual(check(first,middle,last|dict(parent=message(2))),"parent")
        self.assertEqual(check(first,middle,last|dict(pages=[[a,c]])),"duplicate")
        self.assertEqual(check(first,middle,last|dict(chronological_index=[])),"order")
        self.assertEqual(check(first,middle|dict(pages=[[message(5,ROOT)]]),last),"order")
        self.assertEqual(check(first,middle|dict(gap_detected=True),last),"gap")
        self.assertEqual(check(first,middle,last|dict(stop="repeated_view",next_cursor=None)),"thread_linked")

    def test_thread_empty_terminal_pages_need_progress_evidence(self):
        from parity_reads import thread_traversal
        reply = message(2, ROOT)
        first = scan(reply, scope="thread_viewports") | dict(
            parent=message(1), direction="newer", resume_cursor=None,
            next_cursor="a"*64, stop="limit", chronological_index=[[0,0]])
        last = scan(scope="thread_viewports") | dict(direction="newer",
            resume_cursor="a"*64, next_cursor=None, stop="repeated_view",
            chronological_index=[])
        def check(**extra):
            return thread_traversal([receipt(reply)], [first, last | extra])
        self.assertEqual(check(pages=[]), "no_progress")
        self.assertEqual(check(continuation_status="no_progress"), "no_progress")
        self.assertEqual(check(resume_cursor="b"*64), "chain")
        self.assertEqual(check(gap_detected=True), "gap")
        for pages in ([[]], [[], []]):
            with self.subTest(pages=pages):
                self.assertEqual(check(pages=pages), "progress_unverified")
        self.assertEqual(check(reply_coverage=dict(verified=2,visible_total=2,
            status="count_matched")), "progress_unverified")

    def test_thread_coverage_conflicts(self):
        from parity_reads import thread_traversal
        a,b=message(2,ROOT),message(3,ROOT)
        first=scan(a,scope="thread_viewports")|dict(parent=message(1),direction="newer",
            resume_cursor=None,next_cursor="a"*64,stop="limit",chronological_index=[[0,0]])
        last=scan(b,scope="thread_viewports")|dict(direction="newer",resume_cursor="a"*64,
            next_cursor="b"*64,stop="limit",chronological_index=[[0,0]])
        def check(total, second, status="partial", verified=1):
            return thread_traversal([receipt(a),receipt(b)],[
                dict(first,reply_coverage=dict(visible_total=total,verified=1,
                    status="count_matched" if total==1 else "partial")),
                dict(last,reply_coverage=dict(visible_total=second,verified=verified,status=status))])
        self.assertEqual(check(3,3),"thread_linked")
        self.assertEqual(check(2,None,"unknown"),"thread_linked")
        for args in ((2,3),(1,1,"count_matched"),(2,2,"count_matched"),
                     (2,None,"inconsistent"),(2,2,"partial",0),(2,True,"count_matched")):
            with self.subTest(args=args):
                self.assertEqual(check(*args),"coverage_conflict")
