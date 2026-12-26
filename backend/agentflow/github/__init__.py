"""GitHub analysis entry points for the tool registry and the MCP server."""

from langchain_core.tools import tool


def build_deep_tool(settings, user_id: str):
    @tool
    async def github_deep(repository: str) -> str:
        """Index a public owner/repo at its current commit and report cited source evidence."""
        from .service import analyze

        return await analyze(repository, settings, user_id)

    return github_deep
