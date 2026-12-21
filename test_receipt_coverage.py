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
