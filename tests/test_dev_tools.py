import unittest

from dev_tools import register_dev_tools


class FakeMCP:
    def __init__(self):
        self.tools = {}

    def tool(self):
        def decorator(fn):
            self.tools[fn.__name__] = fn
            return fn
        return decorator


class DevToolsTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.mcp = FakeMCP()
        register_dev_tools(
            self.mcp,
            lambda command, timeout=20: self.calls.append((command, timeout)) or "ok",
            lambda: "/opt/bloodrusher",
        )

    def test_project_tree_is_bounded(self):
        self.mcp.tools["project_tree"](max_depth=3, max_entries=50)
        self.assertIn("-maxdepth 3", self.calls[0][0])
        self.assertIn("head -n 50", self.calls[0][0])

    def test_build_and_test_commands_are_allowlisted(self):
        self.mcp.tools["project_build_or_test"]("go", "test")
        self.assertIn("go test ./...", self.calls[0][0])
        self.assertEqual(self.calls[0][1], 240)
        with self.assertRaises(ValueError):
            self.mcp.tools["project_build_or_test"]("shell", "test")
        with self.assertRaises(ValueError):
            self.mcp.tools["project_build_or_test"]("python", "clean")

    def test_http_url_validation(self):
        with self.assertRaises(ValueError):
            self.mcp.tools["http_endpoint_check"]("file:///etc/passwd")
        with self.assertRaises(ValueError):
            self.mcp.tools["http_endpoint_check"]("https://user:pass@example.com")
        self.mcp.tools["http_endpoint_check"]("http://127.0.0.1:8080/health", 200)
        self.assertIn("--max-redirs 0", self.calls[0][0])
        self.assertIn('test "$status" = 200', self.calls[0][0])


if __name__ == "__main__":
    unittest.main()
