"""Run with python -m agentflow.mcp.servers.github_server."""

from agentflow.tools.github import analyze

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP

mcp = FastMCP("agentflow-github")
mcp.tool(name="github_repository_report")(analyze)

if __name__ == "__main__":
    mcp.run(transport="stdio")
