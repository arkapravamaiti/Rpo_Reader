"""Stdio JSON-RPC 2.0 MCP server exposing read-only RepoMind tools to coding agents."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from repomind import __version__
from repomind.config import Settings, get_settings
from repomind.exceptions import RepoMindError
from repomind.mcp.tools import MCPToolRegistry
from repomind.services import RepoMindService

_SUPPORTED_PROTOCOL_VERSION = "2024-11-05"


class MCPStdioServer:
    """JSON-RPC 2.0 stdio transport implementing the Model Context Protocol."""

    def __init__(
        self,
        service: RepoMindService,
        registry: MCPToolRegistry | None = None,
    ) -> None:
        self.service = service
        self.registry = registry or MCPToolRegistry(service)

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single parsed JSON-RPC 2.0 message and return a response or None for notifications."""
        req_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}

        # Notifications have no id and expect no reply
        if req_id is None and isinstance(method, str) and method.startswith("notifications/"):
            return None

        if method == "initialize":
            client_protocol = params.get("protocolVersion") or _SUPPORTED_PROTOCOL_VERSION
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": client_protocol,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": "repomind-mcp",
                        "version": __version__,
                    },
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": self.registry.list_tools()},
            }

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(tool_name, str) or not tool_name:
                return self._error_response(req_id, -32602, "Missing tool name in tools/call.")

            try:
                result_payload = self.registry.call_tool(tool_name, arguments)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(result_payload, indent=2),
                            }
                        ],
                        "structuredContent": result_payload,
                        "isError": False,
                    },
                }
            except RepoMindError as exc:
                error_payload = {
                    "error_code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(error_payload)}],
                        "structuredContent": error_payload,
                        "isError": True,
                    },
                }
            except Exception as exc:  # pragma: no cover - defensive boundary
                return self._error_response(req_id, -32603, f"Internal tool error: {exc}")

        return self._error_response(req_id, -32601, f"Method not found: {method}")

    @staticmethod
    def _error_response(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        }

    def serve(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
        """Read newline-delimited JSON-RPC messages from stdin and write responses to stdout."""
        in_stream = stdin or sys.stdin
        out_stream = stdout or sys.stdout

        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError as exc:
                resp = self._error_response(None, -32700, f"Parse error: {exc}")
                out_stream.write(json.dumps(resp) + "\n")
                out_stream.flush()
                continue

            response = self.handle_message(message)
            if response is not None:
                out_stream.write(json.dumps(response) + "\n")
                out_stream.flush()


def main(settings: Settings | None = None) -> None:
    """CLI entrypoint for running the RepoMind MCP stdio server."""
    resolved = settings or get_settings()
    service = RepoMindService(resolved)
    server = MCPStdioServer(service)
    server.serve()


if __name__ == "__main__":
    main()
