import unittest

from operations_tools import register_operations_tools


class FakeMCP:
    def __init__(self):
        self.tools = {}

    def tool(self):
        def decorator(fn):
            self.tools[fn.__name__] = fn
            return fn
        return decorator


class OperationsToolsTests(unittest.TestCase):
    def setUp(self):
        self.mcp = FakeMCP()
        self.executed = []
        register_operations_tools(
            self.mcp,
            lambda command, reason: self.executed.append((command, reason)) or "EXECUTED",
            lambda: "/opt/bloodrusher",
        )

    def test_service_action_executes_immediately(self):
        result = self.mcp.tools["service_action"]("ssh", "restart")
        self.assertEqual(result, "EXECUTED")
        self.assertIn("systemctl restart ssh", self.executed[0][0])

    def test_rejects_shell_metacharacters_in_service(self):
        with self.assertRaises(ValueError):
            self.mcp.tools["service_action"]("ssh;reboot", "restart")

    def test_rejects_parent_traversal(self):
        with self.assertRaises(ValueError):
            self.mcp.tools["project_path_action"]("../etc", "delete")

    def test_delete_executes_directly(self):
        self.mcp.tools["project_path_action"]("tmp/cache", "delete")
        self.assertIn("rm -rf", self.executed[0][0])

    def test_package_names_are_validated(self):
        with self.assertRaises(ValueError):
            self.mcp.tools["package_action"]("apt", "install", ["nginx;reboot"])

    def test_git_commit_requires_message(self):
        with self.assertRaises(ValueError):
            self.mcp.tools["git_action"]("commit")

    def test_git_commit_excludes_secret_paths(self):
        self.mcp.tools["git_action"]("commit", message="test")
        command = self.executed[0][0]
        self.assertIn("!.env", command)
        self.assertIn("!.db_password", command)

    def test_backup_restore_executes_and_rejects_path(self):
        self.mcp.tools["backup_restore"]("snapshot.tar.gz")
        self.assertIn("tar --no-same-owner", self.executed[0][0])
        with self.assertRaises(ValueError):
            self.mcp.tools["backup_restore"]("../snapshot.tar.gz")


if __name__ == "__main__":
    unittest.main()
