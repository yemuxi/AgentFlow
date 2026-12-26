"use strict";
const { trace, source, rag, bench } = exhibit;
const gh = "https://github.com/yemuxi/AgentFlow";
const $ = (id) => document.getElementById(id);
const pct = (n) => (100 * n).toFixed(1) + "%";
const esc = (s) =>
  String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const link = (href, title) =>
  `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(title)} ↗</a>`;
const unique = (items) => [...new Set(items)];
let en = false,
  current = 0,
  playing = false,
  job,
  tab = 0,
  q = 0,
  rank = 0,
  timer,
  arch = 2;
const t = (cn, eng) => (en ? eng : cn);
const title = (index, name, subtitle) =>
  `<div class="eyebrow">0${index} / AGENTFLOW</div><h2>${name}</h2><p>${subtitle}</p>`;
const btn = (group, i, text, active) =>
  `<button data-${group}="${i}" aria-pressed="${active}">${esc(text)}</button>`;
const select = (id, label, options, value) =>
  `<select aria-label="${label}" id="${id}">${options.map(([v, text]) => `<option value="${esc(v)}" ${v === value ? "selected" : ""}>${esc(text)}</option>`).join("")}</select>`;
function bar(name, value, frac, tooltip, left = 0) {
  return `<div class="bar" title="${esc(tooltip)}"><span>${esc(name)}</span><b class="value">${esc(value)}</b><i style="width:${100 * frac}%;left:${100 * left}%"></i></div>`;
}

function replay() {
  $("flow").classList.toggle("playing", playing);
  const events = trace.spans,
    event = events[current];
  const steps = [
    [t("任务", "Prompt"), "/deep yemuxi/AgentFlow"],
    [
      t("意图路由", "Router"),
      events[1].complexity + " → " + events[1].route + " · " + trace.strategy,
    ],
    [
      t("源码索引", "Index"),
      t(
        "从本地 Git 快照读取公开源码，生成带行号的报告，并建索引供后续查询。",
        "Read a local Git snapshot, build a line-cited report and index sources for follow-up.",
      ),
    ],
    [
      t("任务拆分", "Dispatch"),
      t(
        "主智能体将同一份报告交给两个无工具权限的角色。",
        "The lead sends the same report to two roles with no tool access.",
      ),
    ],
    ...events
      .slice(4, 6)
      .map((s) =>
        s.profile === "structure"
          ? [
              t("结构审查", "Structure"),
              t(
                "结构角色与证据角色并行执行。本次使用 Mock 模型，仅检验编排流程。",
                "Runs alongside the evidence role. Mock workers exercise orchestration only.",
              ),
            ]
          : [
              t("证据审查", "Evidence"),
              t(
                "证据角色独立处理同一输入，不重新下载源码。",
                "The evidence role receives the shared input without downloading the repository again.",
              ),
            ],
      ),
    [
      t("核验", "Verifier"),
      t(
        "结构核验通过，本次未重试。可修复的只读调用错误可返回工具节点。",
        "Structural checks passed with no retries. Recoverable read errors can return to the tool node.",
      ),
    ],
    [
      t("报告", "Report"),
      t(
        "执行结束。向下查看同版本的 GitHub 分析报告与独立检索实验。",
        "Run complete. Explore the GitHub report for the same commit and the separate retrieval experiment below.",
      ),
    ],
  ];
  const pts = [
    [96, 55],
    [300, 55],
    [504, 55],
    [504, 172],
    [300, 133],
    [300, 211],
    [96, 172],
    [96, 289],
  ];
  const paths = [
    "",
    "M96 55H300",
    "M300 55H504",
    "M504 55V172",
    "M504 172H402V133H300",
    "M504 172H402V211H300",
    "M300 133H198V172H96M300 211H198V172",
    "M96 172V289",
  ];
  $("flow").innerHTML =
    `<svg viewBox="0 0 600 344" preserveAspectRatio="none" aria-hidden="true">${paths.map((d, i) => `<path class="${i <= current ? "past" : ""}" d="${d}"/>`).join("")}<text x="222" y="298" font-family="monospace" font-size="18" fill="#c4dfd3">${event.start_ms.toFixed(2)} / ${trace.latency_ms} ms</text></svg>` +
    pts
      .map(
        ([x, y], i) =>
          `<button data-node="${i}" style="left:${x / 6}%;top:${y / 3.44}%" aria-pressed="${i === current}" class="${i < current ? "visited" : ""}"><span>${i < current ? "✓" : "0" + (i + 1)}</span>${steps[i][0]}</button>`,
      )
      .join("");
  $("mode").textContent = "MOCK · " + (current + 1) + " / " + events.length;
  $("detail").innerHTML =
    `<small>${event.tool || event.profile || event.kind} · +${event.start_ms} ms ${event.end_ms > event.start_ms ? " · Δ " + (event.end_ms - event.start_ms).toFixed(2) + " ms" : ""}</small>${steps[current][1]}`;
  $("play").textContent = playing
    ? t("Ⅱ 暂停", "Ⅱ Pause")
    : t("▶ 播放", "▶ Play");
  $("step").textContent = t("单步", "Step");
  $("reset").textContent = t("重播", "Replay");
}
function advance(i, auto) {
  clearTimeout(job);
  current = i % trace.spans.length;
  playing = auto && current < trace.spans.length - 1;
  replay();
  if (playing)
    job = setTimeout(
      () => advance(current + 1, true),
      1700 / parseFloat($("speed").value),
    );
}
$("play").onclick = () =>
  advance(current === trace.spans.length - 1 ? 0 : current, !playing);
$("step").onclick = () => advance(current + 1, false);
$("reset").onclick = () => advance(0, true);
$("speed").onchange = () => advance(current, playing);
$("flow").onclick = (e) => {
  const b = e.target.closest("button");
  if (b) advance(+b.dataset.node, false);
};

function tree(files) {
  const groups = new Map();
  let html = "";
  for (const [path, url] of files) {
    const [head, ...rest] = path.split("/");
    if (!rest.length) html += link(url, head);
    else {
      if (!groups.has(head)) groups.set(head, []);
      groups.get(head).push([rest.join("/"), url]);
    }
  }
  return (
    [...groups]
      .map(
        ([dir, items]) =>
          `<details open><summary>${esc(dir)}/</summary>${tree(items)}</details>`,
      )
      .join("") + html
  );
}

function repository() {
  const tabs = [
    t("目录与语言", "Files & stack"),
    t("依赖与入口", "Dependencies"),
    t("代码路径", "Call path"),
    t("学习与贡献", "Contribute"),
  ];
  const stack = source.stack.split(" · ").map((part) => part.split(" "));
  const panels = [
    `<div>${tree(source.files)}</div><article><h3>GitHub · ${t("按代码字节占比", "Share of code bytes")}</h3>${stack.map(([name, v]) => bar(name, v, parseFloat(v) / 100, name + " " + v)).join("")}<p>${t("目录列出本次读取的文件样本，语言比例来自整个仓库。", "The tree covers sampled files. Language shares use the whole repository.")}</p></article>`,
    `<article><h3>${t("目录与模块", "Directories → modules")}</h3><pre>${esc(source.map)}</pre></article><article><h3>${t("静态导入节选", "Static imports · excerpts")}</h3><pre>${esc(source.deps)}</pre></article>`,
    `<article><h3>/github → _github_command → github_repository</h3><p>${t("快照中的显式命令会转为工具调用，结果作为工具消息返回。新版把这段逻辑移到了 routing.py，并新增 /deep。", "This snapshot converts an explicit command into a tool call and returns its tool message. The upgrade moves command planning into routing.py and adds /deep.")}</p>${link(source.source, "graph.py · L117–129")}</article><pre>${esc(source.code)}</pre>`,
    `<article><h3>${t("从一次聊天请求开始", "Follow a chat request")}</h3>${["main.tsx", "App.tsx", "api/client.ts", "gateway/app.py", "engine/runner.py", "engine/graph.py"].map((name, i) => `<p>${link(source.files.find(([p]) => p.endsWith(name))[1], i + 1 + " · " + name)}</p>`).join("")}</article><article><h3>${t("公开贡献机会", "Public contributions")}</h3><p>${t("报告采集时没有匹配的入门 Issue。先复现一次离线演示，再查看当前开放问题，核实是否仍需协助。", "No beginner issues appeared in the captured sample. Reproduce the offline demo, then check current issues for work that still needs help.")}</p>${link(gh + "/issues", "GitHub Issues")}</article>`,
  ];
  $("repo").innerHTML =
    title(
      1,
      t("让 AgentFlow 读自己的源码", "AgentFlow reads its own code"),
      `${rag.sha.slice(0, 8)} · ${source.files.length} ${t("个采样文件。以下内容来自同一提交的独立 GitHub API 报告。静态调用点无法证明运行时关系。", "sampled files from a separate GitHub API report at the same commit. Static sites do not establish runtime dispatch.")}`,
    ) +
    `<div class="controls">${tabs.map((x, i) => btn("tab", i, x, i === tab)).join("")}${link("./showcase/report.md", t("完整报告", "Full report"))}</div><div class="duo">${panels[tab]}</div>`;
}
$("repo").onclick = (e) => {
  if (e.target.dataset.tab != null) {
    tab = +e.target.dataset.tab;
    repository();
  }
};

const queries = unique(rag.rows.map((x) => x.query));
function retrieval() {
  const rows = rag.rows.filter((r) => r.query === queries[q]);
  const row = rows[rank],
    summary = rag.summary;
  const stats = summary
    .map(({ method, recall, mrr, ndcg, precision, latency_ms }) =>
      bar(
        method,
        pct(recall),
        recall,
        `P@5 ${pct(precision)} · MRR ${mrr.toFixed(3)} · nDCG ${ndcg.toFixed(3)} · ${latency_ms.toFixed(1)} ms`,
      ),
    )
    .join("");
  $("search").innerHTML =
    title(
      2,
      t("从问题追到代码行", "Trace a query to a line of code"),
      t(
        "选一个问题，逐步比较关键词、向量、融合与重排后的前五条来源。高亮标出包含目标声明的代码块。",
        "Select a question to compare keyword, vector, fusion and reranked results. The highlighted chunk contains the target declaration.",
      ),
    ) +
    `<div class="controls">${select(
      "query",
      "Query",
      queries.map((x, i) => [i, x]),
      q,
    )}<button id="animate">${timer ? t("暂停", "Pause") : t("▶ 演示排名", "▶ Animate ranks")}</button></div>
 <div class="controls">${["BM25", "LSA", "RRF", "Rerank"].map((x, i) => btn("rank", i, x, rank === i)).join("")}</div>
 <div class="duo"><article id="hits"><h3>${row.method} · ${row.latency_ms.toFixed(1)} ms</h3>
 ${row.urls.map((url, i) => `<div>${link(url, "0" + (i + 1) + "   " + url.split(rag.sha + "/")[1]).replace("<a ", i + 1 === row.rank ? '<a class="match" ' : "<a ")}</div>`).join("")}
 <p>${row.rank ? t("证据定位", "Declaration found") + " · " + link(row.urls[row.rank - 1], row.target + ":" + row.line) : t("前五条证据不足，无法定位目标声明。", "No target declaration in the first five results.")}</p>
 </article><article class="panel"><h3>Recall@5 · ${summary[0].queries} ${t("个定位问题", "location queries")}</h3>${stats}<p>${t("语料内 LSA 向量与 BM25 按倒数排名融合。词项覆盖重排可能挤掉相关代码。", "RRF combines corpus-local LSA and BM25 ranks. Coverage reranking can displace relevant code.")}</p>
 <small>OFFLINE · ${rag.date.slice(0, 10)} · ${rag.chunks} chunks · NumPy ${rag.numpy} · ${link(gh + "/blob/main/evals/retrieval/results.json", "JSON")}</small></article></div>`;
  $("query").onchange = (e) => {
    stopRanks();
    q = +e.target.value;
    rank = 0;
    retrieval();
  };
  $("animate").onclick = () => {
    if (timer) {
      stopRanks();
    } else {
      rank = 0;
      timer = setInterval(() => {
        rank++;
        if (rank === 3) stopRanks();
        retrieval();
      }, 1600);
    }
    retrieval();
  };
}
function stopRanks() {
  clearInterval(timer);
  timer = null;
}
$("search").onclick = (e) => {
  if (e.target.dataset.rank != null) {
    stopRanks();
    rank = +e.target.dataset.rank;
    retrieval();
  }
};

const visibility = new Set(["single", "fixed", "adaptive", "verified"]);
let level = "",
  category = "",
  model = "mock";
const mean = (xs, f) =>
  xs.length && xs.every((x) => f(x) != null)
    ? xs.reduce((n, x) => n + Number(f(x)), 0) / xs.length
    : null;
function benchmark() {
  if (!bench) return;
  const { config, keys } = bench;
  const all = bench.rows.map((row) =>
    Object.fromEntries(keys.map((k, i) => [k, row[i]])),
  );
  const plans = ["single", "fixed", "adaptive", "verified"];
  const focused = all.filter(
    (r) =>
      (!level || r.difficulty === level) &&
      (!category || r.category === category),
  );
  const shown = plans.filter((p) => visibility.has(p));
  const graph = (name, f, format = pct, peak = 1) => {
    const values = shown.map((p) => [
      p,
      mean(
        focused.filter((x) => x.strategy === p),
        f,
      ),
    ]);
    const max = peak || Math.max(0.001, ...values.map((v) => v[1] ?? 0));
    return `<article><h3>${name}</h3>${values.map(([p, v]) => bar(p, v == null ? "Unknown" : format(v), (v ?? 0) / max, p + " · " + name + " · " + (v ?? "Unknown"))).join("")}</article>`;
  };
  const filter = (key, label, v) =>
    select(
      key,
      label,
      [["", label], ...unique(all.map((x) => x[key])).map((x) => [x, x])],
      v,
    );
  const useMock = model === "mock",
    rows = focused.filter((r) => visibility.has(r.strategy));
  const failures = rows.filter((r) => r.failure).map((r) => r.failure);
  const before = focused.filter((r) => r.strategy === "adaptive");
  const pairs = before
    .map((x) => [
      x,
      focused.find(
        (y) =>
          y.strategy === "verified" &&
          x.task_id === y.task_id &&
          x.repeat === y.repeat,
      ),
    ])
    .filter((x) => x[1]);
  const workers = trace.spans.filter((x) => x.profile);
  const first = Math.min(...workers.map((x) => x.start_ms)),
    span = Math.max(...workers.map((x) => x.end_ms)) - first;
  const labels = t(
    ["单智能体", "固定多智能体", "自适应", "自适应 + 纠错"],
    ["Single", "Fixed", "Adaptive", "Adaptive + repair"],
  );
  $("metrics").innerHTML =
    title(
      3,
      t("同一批任务，四种执行策略", "Four strategies on the same tasks"),
      t(
        "工作流测试使用 Mock 模型。协作任务要求两名工作智能体完成，单智能体无法满足此项流程条件。请同时参考内容正确率。",
        "These tests use a mock model. Collaboration tasks require two completed workers, which a single agent cannot provide. Compare answer correctness alongside task success.",
      ),
    ) +
    `<div class="controls">${select(
      "model",
      "Model",
      [
        ["mock", config.model],
        ["real", t("真实模型 · 待测", "Real model · pending")],
      ],
      model,
    )}${filter("category", t("全部类别", "All categories"), category)}${filter("difficulty", t("全部难度", "All levels"), level)}</div>
 <div class="controls">${plans.map((p, i) => btn("plan", p, labels[i], visibility.has(p))).join("")}</div>
 ${
   !useMock
     ? `<p>${t("尚无真实模型实验。", "No real-model measurements available.")}</p>`
     : `<small>${config.mode} · ${config.model} · ${config.started.slice(0, 10)} · ${config.dataset} · ${rows.length} runs · ${config.fingerprint.slice(0, 10)} · ${link(gh + "/tree/main/evals/reports/mock", t("数据与配置", "Data & config"))}</small>
 ${
   rows.length
     ? `<div class="graphs" id="bars">${graph(t("任务完成率", "Task success"), (x) => x.success)}${graph(t("内容正确率", "Answer correctness"), (x) => x.correct)}${graph(t("工具集合精确匹配率", "Exact tool selection"), (x) => x.exact_tools)}${graph(
         t("平均响应时间", "Mean latency"),
         (x) => x.latency_ms,
         (v) => v.toFixed(1) + " ms",
         null,
       )}${graph(t("平均 Token", "Mean tokens"), (x) => (x.input_tokens == null || x.output_tokens == null ? null : x.input_tokens + x.output_tokens), String, null)}${graph(t("平均估算成本 · USD", "Mean estimated cost · USD"), (x) => x.cost_usd, String, null)}
 <article><h3>${t("失败分布", "Failures")} · ${failures.length}</h3>${
   unique(failures)
     .map((x) => {
       const n = failures.filter((y) => y === x).length;
       return bar(x, n, n / failures.length, x + " " + n);
     })
     .join("") || "—"
 }</article>
 <article><h3>${t("纠错消融 · 配对任务", "Repair ablation · paired tasks")} · ${pairs.length}</h3>${t("关闭 → 开启，失败转成功", "Off → on, recovered")} ${pairs.filter(([a, b]) => !a.success && b.success).length} · ${t("成功转失败", "regressed")} ${pairs.filter(([a, b]) => a.success && !b.success).length}<small>adaptive ↔ verified</small>
 <details><summary>${t("逐条查看纠错尝试", "Inspect individual repair attempts")}</summary>
 ${
   pairs
     .filter(([, b]) => b.retries)
     .map(
       ([a, b]) =>
         `<p><code>${esc(b.task_id)} · ${b.retries} ×</code><br/>${a.success ? "✓" : "✕"} ${a.latency_ms.toFixed(2)} ms → ${b.success ? "✓" : "✕"} ${b.latency_ms.toFixed(2)} ms</p>`,
     )
     .join("") || "—"
 }</details></article></div>`
     : t("没有匹配的记录。", "No matching records.")
 }`
 }
 <section class="panel"><h3>${t("并行时间线 · 仓库回放局部放大", "Parallel timeline · zoomed repository replay")}</h3>
 ${workers.map((s) => bar(s.profile, `${s.start_ms}–${s.end_ms} ms`, (s.end_ms - s.start_ms) / span, s.profile, (s.start_ms - first) / span)).join("")}
 <small>MOCK · ${trace.model} · ${trace.started_at.slice(0, 10)} · 1 run · ${trace.strategy} · ${link("./showcase/recording.json", "JSON")}</small></section>`;
  $("difficulty").onchange = (e) => {
    level = e.target.value;
    benchmark();
  };
  $("category").onchange = (e) => {
    category = e.target.value;
    benchmark();
  };
  $("model").onchange = (e) => {
    model = e.target.value;
    benchmark();
  };
}
$("metrics").onclick = (e) => {
  const plan = e.target.dataset.plan;
  if (plan) {
    if (!visibility.has(plan)) visibility.add(plan);
    else if (visibility.size > 1) visibility.delete(plan);
    benchmark();
  }
};

function architecture() {
  const modules = [
    [
      "Workspace",
      "frontend/src/App.tsx",
      "React · TypeScript",
      t(
        "提交请求，通过 SSE 更新会话与执行面板。",
        "Submit requests and apply SSE events to chat and execution views.",
      ),
      "Prompt → HTTP • SSE → UI",
    ],
    [
      "Gateway",
      "gateway/routers/threads.py",
      "FastAPI · EventBus",
      t(
        "校验请求，提交命令并订阅线程事件。",
        "Validate requests, submit commands and subscribe to thread events.",
      ),
      "HTTP → EngineRuntime → SSE",
    ],
    [
      "EngineRuntime",
      "engine/runner.py",
      "asyncio · Redis",
      t(
        "按线程串行执行命令，为工作流装配工具、中间件与检查点。",
        "Serialize runs per thread and assemble tools, middleware and checkpoints.",
      ),
      "EngineCommand → StateGraph → AgentEvent",
    ],
    [
      "Router",
      "engine/routing.py",
      "Pydantic",
      t(
        "依据任务信号和预算选择工具、单智能体、协作或澄清。",
        "Use task signals and budgets to select tools, one agent, collaboration or clarification.",
      ),
      "Query + limits → RouterDecision",
    ],
    [
      "Lead graph",
      "engine/graph.py",
      "LangGraph",
      t(
        "准备上下文，调用模型或显式工具，按条件边进入核验与收尾。",
        "Prepare context, call a model or explicit tool, then follow conditional edges to verification.",
      ),
      "AgentState → tools ⇄ agent → verifier",
    ],
    [
      "Workers",
      "engine/subagents/manager.py",
      "ThreadPoolExecutor",
      t(
        "按角色筛选工具并限制并发，汇总任务状态与结果。",
        "Limit concurrency, filter tools by role and collect each task result.",
      ),
      "dispatch_subagents → SubagentRecord[]",
    ],
    [
      "Verifier",
      "engine/verification.py",
      "Python",
      t(
        "检查结果和证据，将可恢复的只读错误发回工具节点。",
        "Check output and evidence, routing recoverable read errors back to tools.",
      ),
      "ToolMessage → verification → retry / finalize",
    ],
    [
      "GitHub",
      "github/service.py",
      "HTTPX · AST",
      t(
        "按固定提交获取源码样本并保存带引用的报告。",
        "Fetch a pinned source sample and store a cited report.",
      ),
      "github_deep → report + IndexStore",
    ],
    [
      "Retrieval",
      "rag/retrieval.py",
      "BM25 · LSA · RRF",
      t(
        "对知识库分块进行排序，返回前 K 条证据。",
        "Rank indexed chunks and return the top K results.",
      ),
      "knowledge_search → ranked chunks",
    ],
    [
      "TraceStore",
      "observability/store.py",
      "SQLite · PostgreSQL",
      t(
        "保存脱敏的终态运行记录，供历史监控查询。",
        "Store redacted terminal run records for the monitor.",
      ),
      "AgentEvent → trace → /api/traces",
    ],
    [
      "Checkpoint",
      "persistence/checkpointer.py",
      "SQLite · PostgreSQL",
      t(
        "保存图状态，在澄清后恢复执行。",
        "Persist graph state and resume after clarification.",
      ),
      "AgentState ⇄ checkpoint saver",
    ],
  ];
  const [name, file, tech, desc, io] = modules[arch];
  const path = file.startsWith("frontend") ? file : "backend/agentflow/" + file;
  $("architecture").innerHTML =
    title(
      4,
      t("从请求到检查点", "From request to checkpoint"),
      t(
        "点击查看当前版本各层之间的关系。箭头表示调用或依赖方向。",
        "Explore the upgraded system. Arrows denote calls or dependencies.",
      ),
    ) +
    `<div class="duo"><div id="archGrid">${[[0], [1], [2], [3, 4, 5, 6], [7, 8, 9, 10]].map((layer) => `<div>${layer.map((i) => btn("arch", i, modules[i][0], arch === i)).join("")}</div>`).join("")}</div><article class="panel"><div class="meta">${tech}</div><h2>${name}</h2><p>${desc}</p><pre>${io}</pre><p>${link(gh + "/blob/main/" + path, path)}</p></article></div>`;
}
$("architecture").onclick = (e) => {
  if (e.target.dataset.arch != null) {
    arch = +e.target.dataset.arch;
    architecture();
  }
};
function render() {
  document.documentElement.lang = t("zh-CN", "en");
  document.title = "AgentFlow · " + t("多智能体协作实验室", "Multi-agent lab");
  $("lang").textContent = t("English", "简体中文");
  $("nav").innerHTML = ["repo", "search", "metrics", "architecture"]
    .map(
      (k, i) =>
        `<a href="#${k}">${t(["仓库分析", "检索", "实验", "架构"], ["Repository", "Retrieval", "Benchmarks", "Architecture"])[i]}</a>`,
    )
    .join("");
  $("intro").innerHTML =
    `<div class="eyebrow">LANGGRAPH / MULTI-AGENT LAB</div><h1>AgentFlow</h1><h2>${t("把仓库问题追溯到源码", "Follow the answer back to code")}</h2><p>${t("让多个智能体分工阅读代码、检索文档并核验来源。播放这次离线分析，查看每一步的工具、证据和耗时。", "Coordinate agents to inspect code, retrieve documents and check sources. Replay an offline run to see each tool and its timing.")}</p><div class="controls"><button id="start" class="cta">${t("▶ 体验回放", "▶ Run replay")}</button>${link(gh + "#readme", t("快速开始", "Quick start"))}</div><small>${trace.model} · ${trace.model_calls} mock calls · ${trace.latency_ms} ms<br/>${t("按步骤播放，非实时推理。Token 和成本未知。", "Step-paced playback. No live inference. Tokens and cost unknown.")}</small>`;
  $("start").onclick = () => {
    advance(0, true);
    if (innerWidth < 951) $("flow").scrollIntoView({ block: "center" });
  };
  replay();
  repository();
  retrieval();
  benchmark();
  architecture();
}
$("lang").onclick = () => {
  en = !en;
  render();
};
render();
