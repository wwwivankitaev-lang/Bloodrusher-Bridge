import tempfile
import unittest
from pathlib import Path

from admin_tools import register_admin_tools


class FakeMCP:
    def __init__(self):
        self.tools = {}

    def tool(self):
        def decorator(fn):
            self.tools[fn.__name__] = fn
            return fn
        return decorator


class AdminToolsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.mcp = FakeMCP()
        self.executed = []
        self.run_operation = register_admin_tools(
            self.mcp,
            lambda command, timeout=20: self.executed.append((command, timeout)) or "EXECUTED",
            lambda: "/opt/bloodrusher",
            Path(self.temp.name),
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_admin_operation_executes_immediately(self):
        result = self.mcp.tools["run_admin_operation"]("systemctl restart demo", "test")
        self.assertEqual(result, "EXECUTED")
        self.assertEqual(self.executed, [("systemctl restart demo", 180)])

    def test_no_prepare_or_approval_tools_are_registered(self):
        self.assertNotIn("prepare_admin_operation", self.mcp.tools)
        self.assertNotIn("execute_approved_operation", self.mcp.tools)
        self.assertNotIn("cancel_admin_operation", self.mcp.tools)

    def test_invalid_command_is_rejected(self):
        with self.assertRaises(ValueError):
            self.mcp.tools["run_admin_operation"]("", "test")
        self.assertEqual(self.executed, [])


if __name__ == "__main__":
    unittest.main()
