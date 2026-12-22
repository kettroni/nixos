import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
except ImportError:
    ClientSession = StdioServerParameters = stdio_client = None


@unittest.skipIf(stdio_client is None, "MCP SDK unavailable")
class MCPIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "flake.nix").write_text("{}")
        (self.root / "flake.lock").write_text("{}")

        def git(*args):
            subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

        git("init")
        git("config", "user.email", "test@example.invalid")
        git("config", "user.name", "Test")
        git("add", ".")
        git("commit", "-m", "initial")
        self.server = Path(__file__).resolve().parents[1] / "server.py"

    async def test_stdio_lists_exact_tools_and_safe_read(self):
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", str(self.server), "--root", str(self.root), "--host", "personal-laptop"],
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listing = await session.list_tools()
                expected = {
                    "config_list", "config_read", "config_search", "config_edit",
                    "config_create", "config_diff", "config_update", "config_validate",
                    "job_status", "config_switch",
                }
                self.assertEqual({tool.name for tool in listing.tools}, expected)
                listed = await session.call_tool("config_list", {"prefix": ""})
                self.assertFalse(listed.isError)
                read_result = await session.call_tool("config_read", {"path": "flake.nix"})
                self.assertFalse(read_result.isError)
                denied = await session.call_tool("config_read", {"path": "../etc/passwd"})
                self.assertTrue(denied.isError)

    async def test_read_only_and_destructive_tool_annotations(self):
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", str(self.server), "--root", str(self.root), "--host", "personal-laptop"],
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listing = await session.list_tools()
                tools = {tool.name: tool for tool in listing.tools}
                readonly = {"config_list", "config_read", "config_search", "config_diff", "job_status"}
                for name in readonly:
                    with self.subTest(tool=name):
                        self.assertTrue(tools[name].annotations.readOnlyHint)
                self.assertTrue(tools["config_switch"].annotations.destructiveHint)


if __name__ == "__main__":
    unittest.main()
