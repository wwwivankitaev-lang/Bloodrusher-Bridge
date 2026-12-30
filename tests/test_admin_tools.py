import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
        self.prepare = register_admin_tools(
            self.mcp,
            lambda command, timeout=20: self.executed.append((command, timeout)) or "EXECUTED",
            lambda: "/opt/bloodrusher",
            Path(self.temp.name),
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_prepare_does_not_execute(self):
        result = self.prepare("systemctl restart demo", "test")
        self.assertIn("НЕ выполнена", result)
        self.assertEqual(self.executed, [])

    def test_operation_executes_once(self):
        result = self.prepare("systemctl restart demo", "test")
        operation_id = result.split("ID: ", 1)[1].splitlines()[0]
        self.assertEqual(self.mcp.tools["execute_approved_operation"](operation_id), "EXECUTED")
        self.assertEqual(len(self.executed), 1)
        with self.assertRaises(ValueError):
            self.mcp.tools["execute_approved_operation"](operation_id)

    def test_cancel_prevents_execution(self):
        result = self.prepare("reboot", "test")
        operation_id = result.split("ID: ", 1)[1].splitlines()[0]
        self.mcp.tools["cancel_admin_operation"](operation_id)
        with self.assertRaises(ValueError):
            self.mcp.tools["execute_approved_operation"](operation_id)
        self.assertEqual(self.executed, [])

    def test_expired_operation_is_rejected(self):
        with patch("admin_tools.time.time", side_effect=[1000, 1700]):
            result = self.prepare("reboot", "test")
            operation_id = result.split("ID: ", 1)[1].splitlines()[0]
            with self.assertRaises(ValueError):
                self.mcp.tools["execute_approved_operation"](operation_id)
        self.assertEqual(self.executed, [])


if __name__ == "__main__":
    unittest.main()
