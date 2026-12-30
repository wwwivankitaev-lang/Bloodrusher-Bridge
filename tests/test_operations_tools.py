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
        self.prepared = []
        register_operations_tools(
            self.mcp,
            lambda command, reason: self.prepared.append((command, reason)) or "PREPARED",
            lambda: "/opt/bloodrusher",
        )

    def test_service_action_is_prepared_not_executed(self):
        result = self.mcp.tools["prepare_service_action"]("ssh", "restart")
        self.assertEqual(result, "PREPARED")
        self.assertIn("systemctl restart ssh", self.prepared[0][0])

    def test_rejects_shell_metacharacters_in_service(self):
        with self.assertRaises(ValueError):
            self.mcp.tools["prepare_service_action"]("ssh;reboot", "restart")

    def test_rejects_parent_traversal(self):
        with self.assertRaises(ValueError):
            self.mcp.tools["prepare_project_path_action"]("../etc", "delete")

    def test_delete_is_only_prepared(self):
        self.mcp.tools["prepare_project_path_action"]("tmp/cache", "delete")
        self.assertIn("rm -rf", self.prepared[0][0])

    def test_package_names_are_validated(self):
        with self.assertRaises(ValueError):
            self.mcp.tools["prepare_package_action"]("apt", "install", ["nginx;reboot"])

    def test_git_commit_requires_message(self):
        with self.assertRaises(ValueError):
            self.mcp.tools["prepare_git_action"]("commit")

    def test_git_commit_excludes_secret_paths(self):
        self.mcp.tools["prepare_git_action"]("commit", message="test")
        command = self.prepared[0][0]
        self.assertIn("!.env", command)
        self.assertIn("!.db_password", command)

    def test_backup_restore_is_prepared_and_rejects_path(self):
        self.mcp.tools["prepare_backup_restore"]("snapshot.tar.gz")
        self.assertIn("tar --no-same-owner", self.prepared[0][0])
        with self.assertRaises(ValueError):
            self.mcp.tools["prepare_backup_restore"]("../snapshot.tar.gz")


if __name__ == "__main__":
    unittest.main()
