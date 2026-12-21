import unittest
from parity_inventory import inventory


def page(name, cursor=None, next_cursor=None):
    tool = {"name": name, "inputSchema": {"type": "object"}}
    return {"cursor": cursor, "result": {"tools": [tool], "nextCursor": next_cursor}}


class Inventory(unittest.TestCase):
    def test_chain(self):
        pages = [page("a", None, "x"), page("b", "x")]
        self.assertEqual(set(inventory(pages)), {"a", "b"})

    def test_incomplete(self):
        first = page("a", None, "x")
        for pages in ([], [first], [first, page("b", "y")],
                      [first, page("a", "x")], [first, page("b", "x", "x"), page("c", "x")],
                      [page("a"), page("b")]):
            with self.assertRaises(ValueError):
                inventory(pages)
