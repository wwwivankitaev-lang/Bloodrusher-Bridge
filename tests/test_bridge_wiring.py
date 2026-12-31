import ast
import unittest
from pathlib import Path


class BridgeWiringTests(unittest.TestCase):
    def test_every_registered_tool_factory_is_imported(self):
        source = Path(__file__).resolve().parents[1] / "bridge.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        imported = set()
        called = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported.update(alias.asname or alias.name for alias in node.names)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                called.add(node.func.id)
        factories = {
            "register_admin_tools",
            "register_transfer_tools",
            "register_server_tools",
            "register_git_tools",
            "register_operations_tools",
            "register_dev_tools",
            "register_database_tools",
        }
        self.assertTrue(factories <= imported)
        self.assertTrue(factories <= called)


if __name__ == "__main__":
    unittest.main()
