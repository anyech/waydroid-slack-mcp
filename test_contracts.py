import unittest
from unittest.mock import AsyncMock

from mcp.types import ListToolsResult
from parity_inventory import collect, compare
from test_inventory import page


class Contracts(unittest.IsolatedAsyncioTestCase):
    async def test_discovery(self):
        session = AsyncMock()
        session.list_tools.side_effect = [
            ListToolsResult.model_validate(page("a", None, "x")["result"]),
            ListToolsResult.model_validate(page("b")["result"]),
        ]
        self.assertEqual(set(await collect(session)), {"a", "b"})
        self.assertEqual(session.list_tools.call_args.kwargs, {"cursor": "x"})
        session.call_tool.assert_not_called()

    async def test_loop(self):
        session = AsyncMock()
        session.list_tools.return_value = ListToolsResult.model_validate(page("a", None, "x")["result"])
        with self.assertRaises(ValueError):
            await collect(session)
        self.assertEqual(session.list_tools.await_count, 2)

    def test_diff(self):
        self.assertEqual(compare({"a": "1", "b": "2", "c": "3"},
                                 {"a": "1", "b": "3", "d": "4"}),
                         {"missing": ["c"], "extra": ["d"], "changed": ["b"], "same_schema": ["a"]})
