// Verify the static exhibit both from disk and at the Pages project prefix.
import { chromium, expect } from "@playwright/test";
import { readFile, mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import http from "node:http";
const src = new URL("../docs/", import.meta.url);
const out = process.env.SHOTS || "../.agentflow/screens";
await mkdir(out, { recursive: true });
const server = http.createServer(async (req, res) => {
  const path =
    req.url === "/AgentFlow/"
      ? "index.html"
      : req.url.slice("/AgentFlow/".length);
  try {
    if (!/^(index\.html|showcase\/[\w.-]+)$/.test(path)) throw Error();
    const data = await readFile(new URL(path, src));
    res.writeHead(200, {
      "Content-Type":
        { js: "text/javascript", css: "text/css", html: "text/html" }[
          path.split(".").pop()
        ] || "text/plain",
    });
    res.end(data);
  } catch {
    res.writeHead(404);
    res.end();
  }
});
await new Promise((done) => server.listen(0, "127.0.0.1", done));
const browser = await chromium.launch();
try {
  const urls = [
    new URL("index.html", src).href,
    "http://127.0.0.1:" + server.address().port + "/AgentFlow/",
  ];
  if (process.env.PAGES_URL) urls.push(process.env.PAGES_URL);
  for (const url of urls) {
    const p = await browser.newPage({
      viewport: { width: 1440, height: 940 },
      reducedMotion: "reduce",
    });
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    p.on("response", (r) => {
      if (r.status() >= 400) errors.push(r.url());
    });
    p.setDefaultTimeout(5000);
    await p.goto(url);
    await expect(p.locator("#bars")).toBeVisible();
    await p.screenshot({ path: out + "/showcase.png" });
    await p.click("#start");
    await p.click("#play");
    await expect(p.locator("#play")).toContainText("播放");
    await p.click("#step");
    await expect(p.locator("#detail")).toContainText("MULTI_AGENT");
    await p.click('[data-node="4"]');
    await expect(p.locator("#detail")).toContainText(/structure|evidence/);
    await p.selectOption("#speed", "4×");
    await p.click("#reset");
    await expect(p.locator("#detail")).toContainText("done");
    await p.click("#lang");
    await expect(p.locator("html")).toHaveAttribute("lang", "en");
    await expect(p.locator(".git")).toHaveAttribute(
      "href",
      "https://github.com/yemuxi/AgentFlow",
    );
    await p.click('[data-tab="1"]');
    await expect(p.locator("#repo")).toContainText("agentflow.engine.runner");
    await p.click('[data-tab="2"]');
    await expect(p.locator("#repo pre")).toContainText("def _github_command");
    await expect(p.locator("#repo .duo a")).toHaveAttribute(
      "href",
      /\/blob\/[0-9a-f]{40}\/.+#L117-L129$/,
    );
    await p.click('[data-tab="3"]');
    await p.click('[data-tab="0"]');
    await p.locator("summary").first().click();
    await p.selectOption("#query", "2");
    await p.click("#animate");
    await expect(p.locator('[data-rank="1"]')).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await p.click('[data-rank="3"]');
    await expect(p.locator("#hits")).toContainText("rerank");
    const actual = JSON.parse(
      await readFile(
        new URL("../evals/reports/mock/summary.json", import.meta.url),
        "utf8",
      ),
    );
    const single = actual.strategies.single.success_rate;
    await expect(p.locator("#bars .value").first()).toHaveText(
      (single * 100).toFixed(1) + "%",
    );
    await p.click('[data-plan="fixed"]');
    await expect(
      p.locator("#bars article").first().locator(".bar"),
    ).toHaveCount(3);
    await p.selectOption("#category", { index: 1 });
    await p.selectOption("#difficulty", { index: 1 });
    await p.selectOption("#model", "real");
    await expect(p.locator("#metrics")).toContainText("No real-model");
    await p.selectOption("#model", "mock");
    await p.click('[data-arch="5"]');
    await expect(p.locator("#architecture article")).toContainText(
      "ThreadPoolExecutor",
    );
    await p.click("#lang");
    for (const width of [390, 320, 1024, 1366]) {
      await p.setViewportSize({ width, height: 850 });
      await p.evaluate(() => window.scrollTo(0, 0));
      if (width === 390)
        await p.screenshot({ path: out + "/showcase-mobile.png" });
      expect(await p.evaluate(() => document.documentElement.scrollWidth)).toBe(
        width,
      );
    }
    expect(errors).toEqual([]);
    console.log(
      "PASS",
      url.startsWith("file:") ? fileURLToPath(src).split(/[\\/]/).at(-2) : url,
    );
    await p.close();
  }
} finally {
  await browser.close();
  server.close();
}
