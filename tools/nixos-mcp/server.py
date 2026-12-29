"""MCP and interactive command-line front end for the NixOS controller."""
import argparse
import sys
import time

from core import Controller, ControllerError

try:
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations
except ImportError:
    FastMCP = None
    ToolAnnotations = None


def make_server(controller):
    if FastMCP is None:
        raise ControllerError("mcp.server.fastmcp is required for serve mode")
    mcp = FastMCP("nixos-config")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False))
    def config_list(prefix: str = "") -> dict:
        """List repository files under the configured root without mutation."""
        return controller.config_list(prefix)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False))
    def config_read(path: str, line_offset: int = 0, limit: int = 200) -> dict:
        """Read bounded lines from an indexed or non-ignored untracked relative path."""
        return controller.config_read(path, line_offset, limit)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False))
    def config_search(query: str, max_results: int = 100) -> dict:
        """Search indexed and non-ignored untracked repository text files."""
        return controller.config_search(query, max_results)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
    def config_edit(path: str, original: str, new: str) -> dict:
        """Edit one exact unique match in an allowlisted configuration file."""
        return controller.config_edit(path, original, new)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
    def config_create(path: str, content: str) -> dict:
        """Create an allowlisted file only when no mutating job is active."""
        return controller.config_create(path, content)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False))
    def config_diff() -> dict:
        """Show repository diff and untracked names without staging or committing."""
        return controller.config_diff()

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
    def config_update(inputs: list[str]) -> dict:
        """Start an explicit named-input update; poll job_status while it runs."""
        return controller.config_update(inputs)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    def config_validate() -> dict:
        """Start snapshot validation/build; poll job_status for its receipt and logs."""
        return controller.config_validate()

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False))
    def job_status(job_id: str, offset: int = 0, limit: int = 16000) -> dict:
        """Poll a job and retrieve the next bounded log segment."""
        return controller.job_status(job_id, offset, limit)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
    def config_switch(validation_id: str) -> dict:
        """Request OS authorization to activate only a successful validation receipt."""
        return controller.config_switch(validation_id)

    return mcp


def wait_job(controller, job_id):
    offset = 0
    while True:
        result = controller.job_status(job_id, offset, 16000)
        if result["log"]:
            print(result["log"], end="", file=sys.stderr)
        offset = result["next_offset"]
        if result["status"] != "running" and not result["has_more"]:
            return result
        time.sleep(0.25)


def confirm_switch(host):
    try:
        with open("/dev/tty", "r") as tty_in, open("/dev/tty", "w") as tty_out:
            print(f"Type exactly 'switch {host}' to authorize activation:", file=tty_out, flush=True)
            confirmation = tty_in.readline()
    except OSError as exc:
        raise ControllerError("cannot open /dev/tty for confirmation") from exc
    if confirmation.rstrip("\r\n") != f"switch {host}":
        raise ControllerError("confirmation did not match")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--host", required=True, help="named flake host (e.g. personal-laptop)")
    parser.add_argument("command", nargs="?", choices=("serve", "switch"), default="serve")
    args = parser.parse_args(argv)
    try:
        with Controller(args.root, args.host) as controller:
            if args.command == "serve":
                # Controller.close joins any active worker before deleting private logs/snapshots.
                make_server(controller).run(transport="stdio")
                return 0

            started = controller.config_validate()
            result = wait_job(controller, started["job_id"])
            if result["status"] != "succeeded":
                raise ControllerError(result.get("error") or "validation failed")
            receipt = result["result"]
            print(
                f"Host: {receipt['host']}\nSystem: {receipt['system']}\n"
                f"Source digest: {receipt['source_digest']}\nDiff summary: {controller.config_diff()}",
                file=sys.stderr,
            )
            confirm_switch(args.host)
            started = controller.config_switch(receipt["validation_id"])
            result = wait_job(controller, started["job_id"])
            if result["status"] != "succeeded":
                raise ControllerError(result.get("error") or "switch failed")
            print("Activation completed.", file=sys.stderr)
            return 0
    except (ControllerError, OSError, ValueError) as exc:
        print(f"nixos-mcp: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
