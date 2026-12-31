import unittest

from database_tools import register_database_tools


class FakeMCP:
    def __init__(self):
        self.tools = {}

    def tool(self):
        def decorator(fn):
            self.tools[fn.__name__] = fn
            return fn
        return decorator


class DatabaseToolsTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.mcp = FakeMCP()
        register_database_tools(self.mcp, lambda command, timeout=20: self.calls.append(command) or "ok")

    def test_select_is_wrapped_in_read_only_transaction(self):
        self.mcp.tools["postgres_read_query"]("SELECT id FROM users")
        self.assertIn("BEGIN READ ONLY", self.calls[0])
        self.assertIn("SELECT id FROM users", self.calls[0])

    def test_rejects_mutations_and_multiple_statements(self):
        for sql in ("DELETE FROM users", "SELECT 1; DROP TABLE users", "SELECT pg_sleep(10)", "SELECT pg_terminate_backend(1)"):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                self.mcp.tools["postgres_read_query"](sql)

    def test_rejects_invalid_container(self):
        with self.assertRaises(ValueError):
            self.mcp.tools["postgres_schema_overview"]("db;reboot")


if __name__ == "__main__":
    unittest.main()
