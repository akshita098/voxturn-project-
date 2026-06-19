"""Agent tools.

Each tool is a plain Python callable plus an OpenAI-style JSON schema describing
its name, purpose and parameters. The `registry` exposes the schemas (for the LLM
prompt) and a dispatcher (to execute a chosen tool).

Real tools (order lookup) hit the SQLite DB. Integration tools (ticketing, email,
refund, transfer) are stubs that return a static success message today — when real
credentials/APIs are available, only the tool body changes; the schema and the
agent stay the same.
"""

from .registry import TOOL_SCHEMAS, dispatch_tool, list_tool_names

__all__ = ["TOOL_SCHEMAS", "dispatch_tool", "list_tool_names"]
