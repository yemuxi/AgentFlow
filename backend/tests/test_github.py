import httpx
import pytest
from langchain_core.messages import HumanMessage

from agentflow.engine.graph import _github_command
from agentflow.tools.github import analyze, repository_name, snapshot


@pytest.mark.parametrize(
    "value", ["a/..", "a/b?x", "https://evil.example/org/repo", "a/b/c", "", "a/%2f"]
)
async def test_invalid_repo(value):
    assert (await analyze(value)).startswith("Error:")


def test_explicit_command_only():
    for text in ("review src/app.py", "分析 data/accounts.csv", "不要访问 https://github.com/a/b"):
        assert _github_command([HumanMessage(content=text)]) is None
    assert repository_name("https://github.com/org/name.git/") == "org/name"


async def test_public_report():
    def respond(request):
        assert request.url.host == "api.github.com"
        assert request.method == "GET" and "authorization" not in request.headers
        key = request.url.path.split("/")[-1]
        if key == "readme":
            return httpx.Response(200, text="Hello\n![tracking](https://example.com/img)")
        if key == "commits":
            return httpx.Response(403)
        if key == "issues":
            return httpx.Response(
                200,
                json=[
                    {"pull_request": {}},
                    {"title": "Fix", "number": 3, "updated_at": "2026-01-01"},
                ],
            )
        return httpx.Response(
            200,
            json={
                "repo": {
                    "stargazers_count": 2,
                    "forks_count": 1,
                    "open_issues_count": 1,
                    "default_branch": "main",
                    "private": False,
                },
                "pulls": [{"number": 2}],
                "contents": [{"name": "src", "type": "dir"}],
                "languages": {"Python": 75, "Other": 25},
            }[key],
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        report = await snapshot(client, "org/repo")
    for expected in (
        "src/",
        "75.0%",
        "Hello",
        "good first issue",
        "/issues/3",
        "invalid GitHub response",
        "rate limit",
    ):
        assert expected in report
    assert "tracking" not in report
