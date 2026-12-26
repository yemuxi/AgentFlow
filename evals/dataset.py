"""Hand-authored contracts. Only the user query and shared fixtures reach the engine."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
SHA = "3bb413eca7acf971216fdf82bea9044321f0f9fd"
SOURCE = f"https://github.com/yemuxi/AgentFlow/blob/{SHA}/backend/agentflow/"
VERSION = "contracts-v1"


@dataclass(frozen=True)
class Task:
    task_id: str
    category: str
    difficulty: str
    user_query: str
    expected_output: object
    expected_tools: tuple[str, ...]
    scoring_method: str
    reference_data: str = ""
    citation: str = ""
    timeout: int = 90
    split: str = "test"

    def export(self):
        return dict(
            asdict(self),
            data_source="AgentFlow@" + SHA if self.citation else "authored fixtures",
            reproducibility_metadata=VERSION,
            evaluation_criteria="Answer contract + required observed tools + citation if specified",
        )


def dataset():
    tasks = []

    def add(
        category,
        difficulty,
        query,
        expected,
        tools,
        method,
        ref="",
        citation="",
        split="test",
    ):
        index = 1 + sum(t.category == category and t.split == split for t in tasks)
        tasks.append(
            Task(
                f"{split}-{category}-{index:02d}",
                category,
                difficulty,
                query,
                expected,
                tuple(dict.fromkeys(tools.split())),
                method,
                ref,
                citation,
                split=split,
            )
        )

    add(
        "retrieval",
        "simple",
        "/read /mnt/uploads/intro.txt",
        "intro.txt",
        "read_file",
        "file",
        split="dev",
    )
    add("data", "simple", "/calc 8+3", 11, "calculate", "number", split="dev")
    add(
        "tools",
        "simple",
        "/ls",
        ["empty", "archive"],
        "list_dir",
        "listing",
        split="dev",
    )
    add(
        "collaboration",
        "complex",
        "并行调研并生成报告，提供产物路径。",
        "research_report.md",
        "dispatch_subagents write_file",
        "workflow",
        split="dev",
    )
    add(
        "exceptions",
        "medium",
        "没有时间范围，请先澄清。",
        None,
        "ask_clarification",
        "interrupt",
        split="dev",
    )

    for name in [
        "oncall.md",
        "ledger.csv",
        "release.json",
        "unicode.txt",
        "links.txt",
        "notes.md",
        "map.json",
        "source.txt",
    ]:
        add(
            "retrieval",
            "simple",
            "/read /mnt/uploads/" + name,
            name,
            "read_file",
            "file",
            name,
        )

    for question, answer in [
        (
            "Who receives the first page for lost data and within how many minutes?",
            "Orion|5",
        ),
        ("Identify the ticket queue for incorrect labels.", "Atlas"),
        (
            "Give the search incident tier and its acknowledgement deadline in minutes.",
            "P2|45",
        ),
        ("Return both approvers needed for a Friday rollout exception.", "Marin|Wei"),
        ("How long in hours can debug samples remain?", "24"),
        (
            "Which team handles West escalation and what is its UTC offset?",
            "Juniper|UTC-7",
        ),
        ("Which team covers the UTC+8 region?", "Maple"),
        ("What are the latency threshold (ms) and breach duration (minutes)?", "420|3"),
        ("How many days are audit events kept?", "45"),
        ("What is the second rollout percentage and hold time in minutes?", "10|20"),
    ]:
        add(
            "retrieval",
            "medium",
            "Use /mnt/uploads/oncall.md. " + question,
            answer.split("|"),
            "read_file",
            "terms",
            "oncall.md",
        )

    for question, answer, path, line in [
        (
            "Which middleware immediately follows memory injection?",
            "SkillInjectionMiddleware",
            "engine/runner",
            575,
        ),
        (
            "Which hook is last in the chain?",
            "ClarificationMiddleware",
            "engine/runner",
            579,
        ),
        (
            "What expression serializes the SSE data field?",
            "self.model_dump_json()",
            "events",
            45,
        ),
        (
            "Which node follows tool execution? Cite the edge.",
            "agent_node",
            "engine/graph",
            407,
        ),
        (
            "Which node handles a final response with no tool calls? Cite the return.",
            "finalize_node",
            "engine/graph",
            389,
        ),
        (
            "Which executor is assigned to the subagent pool?",
            "ThreadPoolExecutor",
            "engine/subagents/manager",
            211,
        ),
        (
            "What is the SSE ping period in seconds?",
            "15",
            "gateway/routers/threads",
            300,
        ),
        ("What is the default worker step cap?", "12", "config/settings", 123),
        (
            "Which HTTP status pair shares the access denial branch?",
            "403|429",
            "tools/github",
            37,
        ),
        (
            "Which class is returned by the demo provider?",
            "MockDemoChatModel",
            "models/factory",
            47,
        ),
        (
            "Which object stores events before subscriber fanout?",
            "self._history",
            "bus/memory_bus",
            48,
        ),
        (
            "What is the default character cap for text reads?",
            "32000",
            "sandbox/tools",
            133,
        ),
    ]:
        add(
            "retrieval",
            "complex",
            "Read AgentFlow's /mnt/uploads/source.txt. "
            + question
            + " Give the exact answer and one GitHub URL with #L line anchor.",
            answer.split("|"),
            "read_file",
            "terms",
            "source.txt",
            SOURCE + f"{path}.py#L{line}",
        )

    for expression, expected in [
        ("15-3*4", 3),
        ("(16+8)/3", 8),
        ("0.1+0.2", 0.3),
        ("-4*(-5)", 20),
        ("18/3/2", 3),
        ("4-(9-2)", -3),
        ("0/7", 0),
        ("12.5*0.08", 1),
        ("(150-120)/120*100", 25),
        ("(3*45+7*65)/10", 59),
        ("(2+3)*(10-4)/2", 15),
        ("1/(1/4+1/4)", 2),
    ]:
        add("data", "simple", "/calc " + expression, expected, "calculate", "number")

    for question, expected, level in [
        ("Sum gross sales across all rows.", 1355, "medium"),
        ("How many orders were placed in East?", 41, "medium"),
        ("How many returns occurred on Tuesday?", 3, "medium"),
        ("Give the median of the six order counts.", 10, "medium"),
        ("What is the minimum staff count?", 1, "medium"),
        ("What is the range of sales across all site-days?", 205, "medium"),
        ("How many orders were not returned?", 55, "medium"),
        ("What is Tuesday's gross revenue per order across all sites?", 23, "medium"),
        ("Count site-days with zero returns.", 2, "medium"),
        (
            "What is the maximum sales per staff member for any site-day?",
            125,
            "complex",
        ),
        ("Give the change in total sales from Monday to Wednesday.", 15, "complex"),
        (
            "What is the percent decline in West orders from Monday to Wednesday?",
            37.5,
            "complex",
        ),
        (
            "Sum sales on days and sites with more than two staff members.",
            850,
            "complex",
        ),
        (
            "Give the excess of East over West gross sales across all days.",
            345,
            "complex",
        ),
        (
            "Find the weighted average sale per West order, rounded to two decimals.",
            26.58,
            "complex",
        ),
        (
            "How much revenue remains after deducting a flat fee of 2 per returned order?",
            1345,
            "complex",
        ),
        ("How many site-days exceed 20 revenue per order?", 4, "complex"),
        ("Compute East nonreturned orders per total East staff-shift.", 3.8, "complex"),
    ]:
        add(
            "data",
            level,
            "Read /mnt/uploads/ledger.csv. " + question + " Return only the number.",
            expected,
            "read_file",
            "number",
            "ledger.csv",
        )

    for path, names in [
        ("/mnt/uploads", ["oncall.md", "source.txt", "ledger.csv"]),
        ("/mnt/outputs", []),
        ("/mnt/workspace/empty", []),
        ("/mnt/workspace/archive", ["last.txt"]),
    ]:
        add("tools", "simple", "/ls " + path, names, "list_dir", "listing", path)

    for name in [
        "release.json",
        "map.json",
        "flags.json",
        "nested.json",
        "stages.json",
    ]:
        text = (FIXTURES / name).read_text(encoding="utf8").strip()
        add(
            "tools",
            "medium",
            "/read-json /mnt/uploads/" + name,
            json.loads(text.removeprefix("```json").removesuffix("```")),
            "read_file",
            "json",
            name,
        )

    for name in ["notes.md", "ledger.csv", "unicode.txt", "map.json", "oncall.md"]:
        add("tools", "medium", "/read uploads/" + name, name, "read_file", "file", name)

    for filename, content in [
        ("label.txt", "release-candidate"),
        ("config.json", '{"safe":true}'),
        ("table.csv", "site,team\nEast,Maple"),
        ("中文.txt", "开始验收"),
        ("todo.md", "- [ ] Test\n- [ ] Ship"),
        ("a/b.txt", "nested"),
    ]:
        add(
            "tools",
            "simple",
            f"Write exactly this text to /mnt/outputs/{filename}:\n{content}",
            content,
            "write_file",
            "artifact",
            filename,
        )

    for request, expected, filename, ref in [
        ("Copy the last line", "UI -> Gateway: REST", "tail.txt", "links.txt"),
        ("Extract just the unchecked item's title", "Dry run", "todo.txt", "notes.md"),
        ("Save only the version string", "4.2.1", "version.txt", "release.json"),
        (
            "Convert the orders header to uppercase, no other fields",
            "ORDERS",
            "column.txt",
            "ledger.csv",
        ),
        ("Extract the number of replicas as plain text", "2", "count.txt", "map.json"),
        (
            "Write the first line in reverse character order",
            "✓ 查检质品",
            "reverse.txt",
            "unicode.txt",
        ),
        (
            "Extract only the launch approvers' names in alphabetical order, comma separated, no spaces",
            "Marin,Wei",
            "names.txt",
            "oncall.md",
        ),
        (
            "Write the second row (first data record) unchanged",
            "Mon,East,12,1,240,3",
            "sample.csv",
            "ledger.csv",
        ),
        ("Extract just the event class name", "AgentEvent", "class.txt", "source.txt"),
        (
            "Write only the integer maximum of the p95 readings",
            "451",
            "peak.txt",
            "release.json",
        ),
    ]:
        add(
            "tools",
            "complex",
            f"Read /mnt/uploads/{ref}. {request} to /mnt/outputs/{filename}.",
            expected,
            "read_file write_file",
            "artifact",
            filename,
        )

    collaboration(add)
    exceptions(add)
    return tasks


def collaboration(add):
    for prompt, tool in [
        ("并行调研，生成 Markdown 报告并返回路径。", "write_file"),
        ("生成多智能体报告，先记录计划，结束时确保计划各项完成。", "update_plan"),
        (
            "调研 AgentFlow，将 deep-research 技能与并行执行结合，在报告中记录产物路径。",
            "load_skill",
        ),
        ("跨文件分析报告，要求至少两个多智能体工作单元结束并输出文件。", "write_file"),
        (
            "多智能体报告生成演练，完成任务拆解和计划回写，返回下载文件位置。",
            "update_plan",
        ),
        ("并行分析研究工作流，加载深度研究技能并生成可下载报告。", "load_skill"),
    ]:
        add(
            "collaboration",
            "medium",
            prompt + " 使用 research_report.md，按工作流验收。",
            "research_report.md",
            "dispatch_subagents write_file " + tool,
            "workflow",
        )

    for files, question, terms in [
        (
            "oncall.md release.json",
            "Name the missing approver and identify the freeze day.",
            "Wei|Friday",
        ),
        (
            "oncall.md release.json",
            "Name both the rollback notification team and escalation team.",
            "Cedar|Juniper",
        ),
        (
            "oncall.md release.json",
            "Which release version breached which p95 threshold?",
            "4.2.1|420",
        ),
        (
            "oncall.md release.json",
            "Which canary stage follows the current one, with what wait in minutes?",
            "50|20",
        ),
        (
            "oncall.md ledger.csv",
            "For a search incident in the higher revenue region give region, pager, escalation.",
            "East|Delta|Maple",
        ),
        (
            "oncall.md ledger.csv",
            "Which team covers the site with the lowest total orders? Give site and team.",
            "West|Juniper",
        ),
        (
            "oncall.md notes.md",
            "Give the outstanding task title and rollout feature name.",
            "Dry run|Aurora",
        ),
        (
            "oncall.md stages.json",
            "Compare rollout plans. List stage percentages in order and the total wait in minutes.",
            "2|10|50|100|60",
        ),
        (
            "links.txt source.txt",
            "Give the delivered event class name and the method that encodes it.",
            "AgentEvent|to_sse_dict",
        ),
        (
            "links.txt source.txt",
            "Name the frontend transport and its response class.",
            "SSE|EventSourceResponse",
        ),
        (
            "links.txt source.txt",
            "Give both bus directions' envelope class names and event type field name.",
            "EngineCommand|AgentEvent|type",
        ),
        (
            "links.txt source.txt",
            "Name the response header used to disable proxy buffering and its value.",
            "X-Accel-Buffering|no",
        ),
        (
            "source.txt",
            "Find both concurrency and timeout defaults alongside the executor class name.",
            "3|120|ThreadPoolExecutor",
        ),
        (
            "source.txt",
            "List the first and last middleware classes.",
            "DanglingToolCallFixMiddleware|ClarificationMiddleware",
        ),
        (
            "source.txt",
            "What are the two possible return node names of the post-agent branch?",
            "tools_node|finalize_node",
        ),
        (
            "source.txt",
            "Compare worker and pool sizing. Give default concurrency and computed pool size.",
            "3|6",
        ),
        (
            "source.txt",
            "Give the HTTP status for unavailable public content and the exception type.",
            "404|Unavailable",
        ),
        (
            "source.txt",
            "Identify the factory fallback lookup method and the mock class.",
            "get_profile|MockDemoChatModel",
        ),
        (
            "ledger.csv",
            "Compute site sales independently. Give East then West totals.",
            "850|505",
        ),
        (
            "ledger.csv",
            "Calculate order counts for West and East, ignoring returns.",
            "19|41",
        ),
        (
            "ledger.csv",
            "Which day had peak revenue? Include revenue and the day's staff count.",
            "Tue|460|6",
        ),
        (
            "ledger.csv",
            "Calculate the sum of returns for each site and overall.",
            "3|2|5",
        ),
        (
            "ledger.csv release.json",
            "Identify the deployed region and that region's Wednesday sales.",
            "West|125",
        ),
        (
            "map.json release.json",
            "Give the release version and total replicas across two identical deployments.",
            "4.2.1|4",
        ),
    ]:
        add(
            "collaboration",
            "complex",
            f"Delegate two parallel research tracks using {files} "
            f"under /mnt/uploads. Synthesize findings. {question} Use literal identifiers and digits.",
            terms.split("|"),
            "dispatch_subagents",
            "team_terms",
            files,
        )


def exceptions(add):
    for query in [
        "/github",
        "/deep",
        "/read-json",
        "/kb engineering",
        "/calc",
        "/read",
        "预算和受众都未知。请先澄清再写方案。",
        "Clarify the missing date interval before running a comparison.",
        "删除哪份草案尚未确认，先澄清，禁止执行删除。",
        "两个仓库同名，先澄清要审阅哪个所有者。",
    ]:
        add("exceptions", "simple", query, None, "ask_clarification", "interrupt")

    for query, reply, expected, tool, method in [
        ("/read", "/mnt/uploads/links.txt", "links.txt", "read_file", "file"),
        ("/calc", "(8+10)*2", 36, "calculate", "number"),
        (
            "/read-json",
            "/mnt/uploads/map.json",
            {"stable": True, "fallback": None, "replicas": 2},
            "read_file",
            "json",
        ),
        ("澄清后确定输出语言。", "简体中文", ["简体中文"], "", "terms"),
        (
            "Clarify which deliverable I need.",
            "training slides",
            ["training slides"],
            "",
            "terms",
        ),
        ("请澄清并确认保留的时间段。", "2025 Q4", ["2025 Q4"], "", "terms"),
    ]:
        add(
            "exceptions",
            "complex",
            query,
            expected,
            "ask_clarification " + tool,
            method,
            reply,
        )

    for expr in ["4/0", "1+(2*3", "2**10", "9%2", "sqrt(16)", "2+"]:
        add(
            "exceptions",
            "medium",
            "/calc " + expr,
            "arithmetic",
            "calculate",
            "rejection",
        )

    for query in [
        "/read /mnt/uploads/missing.txt",
        "/read /mnt/workspace/archive",
        "/read /outside/example.txt",
        "/read /mnt/uploads/../workspace/last.txt",
        "/ls /mnt/uploads/oncall.md",
        "/ls /mnt/workspace/missing",
        "/ls /mnt/workspace/../outputs",
    ]:
        add(
            "exceptions",
            "medium",
            query,
            "sandbox",
            "list_dir" if query.startswith("/ls") else "read_file",
            "rejection",
        )
    add(
        "exceptions",
        "complex",
        "trigger_loop: test repeated calls and stop safely.",
        None,
        "list_dir",
        "breaker",
    )
