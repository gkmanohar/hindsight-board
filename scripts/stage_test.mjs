// Clicks through the stage demo in a real browser, in offline mode, and fails on any broken step.
// Run with the backend in DEMO_MODE=saved on :8000 and the frontend on :3000:
//   node scripts/stage_test.mjs [http://localhost:3000] [screenshot-dir]
// CI runs it on every push, so a demo that breaks offline never reaches the stage.
import { createRequire } from "node:module";

// require() also finds a globally installed Playwright (NODE_PATH); import does not.
const { chromium } = createRequire(import.meta.url)("playwright");

const BASE = process.argv[2] ?? "http://localhost:3000";
const SHOTS = process.argv[3];
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
const problems = [];
page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
page.on("response", (r) => {
  if (r.url().includes("/api/") && r.status() >= 500) problems.push(`${r.status()} from ${new URL(r.url()).pathname}`);
});

let n = 0;
async function step(name, fn) {
  const t = Date.now();
  try {
    await fn();
    console.log(`ok    ${name} (${Date.now() - t} ms)`);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/${String(++n).padStart(2, "0")}.png` });
  } catch (e) {
    problems.push(`${name}: ${e.message.split("\n")[0]}`);
    console.log(`FAIL  ${name}`);
  }
}
const click = async (label, apiPath) => {
  const wait = page.waitForResponse((r) => r.url().includes(apiPath) && r.ok(), { timeout: 30_000 });
  await page.getByRole("button", { name: label }).first().click();
  await wait;
};

await step("page loads in offline mode", async () => {
  await page.goto(BASE, { waitUntil: "networkidle", timeout: 120_000 });
  await page.getByText("Offline mode", { exact: true }).waitFor({ timeout: 30_000 });
});

// Proposal buttons only (the Large text toggle in the section bar also has aria-pressed).
const proposals = await page.locator('main > div > button[aria-pressed]').allInnerTexts();
if (proposals.length < 2) problems.push(`found ${proposals.length} proposals`);
for (const [i, title] of proposals.filter((t) => t !== "Write your own").entries()) {
  await step(`ask the board: ${title}`, async () => {
    await page.getByRole("button", { name: title, exact: true }).click();
    await click("Ask the board", "/api/advise");
    await page.getByText("chance of landing within plan").first().waitFor();
  });
  if (i === 0) {
    await step("post-mortem", () => click("Write the post-mortem now", "/api/premortem"));
    await step("rewrite", () => click("Rewrite it the way that works", "/api/improve"));
  }
}

await step("teach a note: the overlap is shown with its working", async () => {
  await page.getByRole("button", { name: proposals[0], exact: true }).click();
  await click("Ask the board", "/api/advise");
  await page.getByPlaceholder(/parental leave/).fill("Dmitri Volkov is on leave Jan 5 to Apr 1.");
  await click("Remember and ask again", "/api/reconsider");
  await page.getByText("87 days ÷ 7 = 12.4 weeks").waitFor({ timeout: 10_000 });
  await page.getByText("25% × 18 ÷ 30.4 = 14.8%").waitFor({ timeout: 5_000 });
  // A nervous second click must still show a forecast, not an error.
  await page.getByPlaceholder(/parental leave/).fill("Dmitri Volkov is on leave Jan 5 to Apr 1.");
  await click("Remember and ask again", "/api/reconsider");
  await page.getByText("87 days ÷ 7 = 12.4 weeks").first().waitFor({ timeout: 10_000 });
});
await step("write your own: type and estimate read from the words", async () => {
  await page.getByRole("button", { name: "Write your own", exact: true }).click();
  const box = page.getByPlaceholder(/payouts service in Rust/);
  const type = page.getByLabel("Type");
  const weeks = page.getByLabel("Estimate (weeks)");
  await box.fill("Buy a managed feature-flag service. The Growth team owns it. 5 weeks.");
  if ((await type.inputValue()) !== "buy" || (await weeks.inputValue()) !== "5") throw new Error(`read ${await type.inputValue()}, ${await weeks.inputValue()}`);
  await type.selectOption("build");
  await box.fill("Buy a managed feature-flag service. The Growth team owns it. 6 weeks.");
  if ((await type.inputValue()) !== "build" || (await weeks.inputValue()) !== "6") throw new Error("a type picked by hand was overwritten");
});
await step("write your own: odd input gets one plain sentence", async () => {
  await page.getByRole("button", { name: "Write your own", exact: true }).click();
  const box = page.getByPlaceholder(/payouts service in Rust/);
  const ask = page.getByRole("button", { name: "Ask the board" }).first();
  await box.fill("hi");
  if (!(await ask.isDisabled())) throw new Error("Ask is clickable with two letters");
  await page.getByText("Write a sentence or two first").waitFor({ timeout: 5_000 });
  const answer = async (text) => {
    const wait = page.waitForResponse((r) => r.url().includes("/api/advise"), { timeout: 10_000 });
    await ask.click();
    if ((await wait).status() !== 422) throw new Error("odd input was not refused with 422");
    await page.getByRole("alert").filter({ hasText: text }).waitFor({ timeout: 5_000 });
  };
  await box.fill("🚀🔥💯🤖🚀🔥💯🤖🚀🔥💯🤖");
  await answer("sentence or two");
  await box.fill("Move search to OpenSearch. The Platform team owns it. A spike first.");
  await page.getByLabel("Estimate (weeks)").fill("0");
  await answer("between 0.5 and 104");
  if ((await box.getAttribute("maxlength")) !== "4000") throw new Error("no length limit on the box");
});
await step("proposals lock while an answer loads", async () => {
  // Hold the answer for 2 s, as a slow live call would, then try to switch proposals.
  await page.route("**/api/advise", async (r) => { await new Promise((ok) => setTimeout(ok, 2000)); await r.continue(); });
  await page.getByRole("button", { name: proposals[0], exact: true }).click();
  const done = page.waitForResponse((r) => r.url().includes("/api/advise"), { timeout: 30_000 });
  await page.getByRole("button", { name: "Ask the board" }).first().click();
  if (!(await page.getByRole("button", { name: proposals[1], exact: true }).isDisabled())) throw new Error("another proposal can be picked mid-answer");
  await done;
  await page.unroute("**/api/advise");
  await page.getByText("chance of landing within plan").first().waitFor();
  if (await page.getByRole("button", { name: proposals[1], exact: true }).isDisabled()) throw new Error("proposals stay locked");
});
await step("saved replay and learning curve", async () => {
  await click("Play saved run", "/api/replay/cached");
  await page.locator(".recharts-line").first().waitFor({ timeout: 60_000 });
});
await step("failure patterns", () => click("Show failure patterns", "/api/patterns"));
await step("real company result", async () => {
  await page.getByRole("link", { name: "Real company" }).click();
  await page.getByText(/865 tasks it never saw/).waitFor({ timeout: 30_000 });
  await page.getByText("Average miss so far, in date order").waitFor();
});
await step("real company task + reveal", async () => {
  await page.getByRole("button", { name: /T-14247/ }).click();
  await page.getByText("Medium evidence:").waitFor({ timeout: 30_000 });
  await page.getByRole("button", { name: "Reveal what happened" }).click({ timeout: 30_000 });
  await page.getByText("Memory was closer").waitFor({ timeout: 30_000 });
});
await step("ask the memory directly", async () => {
  await page.getByRole("button", { name: "server installs and upgrades" }).click();
  await page.getByText("Saved answer from the live rehearsal.", { exact: true }).waitFor({ timeout: 30_000 });
});
await step("own team file, tested offline", async () => {
  const rows = Array.from({ length: 12 }, (_, i) => `P-${i + 1},Task ${i + 1},Story,Asha,4,${6 + (i % 3)},2024-01-${String(i + 1).padStart(2, "0")},2024-01-${String(i + 2).padStart(2, "0")}`);
  const csv = "id,title,type,assignee,estimate,actual,created,resolved\n" + rows.join("\n");
  await page.getByText("Load your team's own history (CSV)").click();
  await page.locator('input[type=file]').setInputFiles({ name: "team.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
  await page.getByRole("button", { name: "Load into memory" }).click();
  await page.getByText("Tested on your own past tasks").waitFor({ timeout: 30_000 });
});
await step("own team file: an Excel file gets a plain message", async () => {
  const xlsx = Buffer.concat([Buffer.from("PK\x03\x04\x14\x00\x06\x00", "latin1"), Buffer.alloc(300, 7)]);
  await page.locator('input[type=file]').setInputFiles({ name: "team.xlsx", mimeType: "application/octet-stream", buffer: xlsx });
  const wait = page.waitForResponse((r) => r.url().includes("/api/history/upload"), { timeout: 10_000 });
  await page.getByRole("button", { name: "Load into memory" }).click();
  if ((await wait).status() !== 422) throw new Error("an Excel file was not refused");
  await page.getByText("Save As, CSV").first().waitFor({ timeout: 5_000 });
});
await step("stage check", async () => {
  await page.getByRole("button", { name: "Stage check" }).click();
  await page.getByText(/Ready|Not ready/).first().waitFor();
});
await step("large text mode", async () => {
  await page.getByRole("button", { name: "Large text" }).click();
  if ((await page.evaluate(() => document.documentElement.style.fontSize)) !== "125%") throw new Error("font size not changed");
  await page.getByRole("button", { name: "Normal text" }).click();
});

await browser.close();
if (problems.length) {
  console.log(`\n${problems.length} problem(s):\n- ${problems.join("\n- ")}`);
  process.exit(1);
}
console.log("\nStage demo works offline.");
