"""MCP HTTP API removed from Chaco workbench/steward path.

The blueprint is intentionally not registered in server.app.__init__.
External CLI MCP usage (if any) lives outside this workbench/steward stack
and is not served by /api/mcp here.
"""
