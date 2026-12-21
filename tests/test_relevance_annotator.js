// Offline browser tests. Set IR_PLAYWRIGHT_DIR to an existing playwright-core
// installation and IR_CHROME_EXE to a Chromium executable if needed.
// The real assignment test only imports and exports blank rows. All grade
// interactions and scorer checks use a separate synthetic assignment in TEMP.
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const {spawnSync} = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const test = require("node:test");

const root = path.resolve(__dirname, "..");
const ui = path.join(root, "evaluation/judgments");
const assignment = path.join(root, "data/processed/retrieval_training/scrumir25audit/Baraa-all.csv");
const python = process.env.IR_PYTHON || path.join(root, ".venv/Scripts/python.exe");
const chrome = process.env.IR_CHROME_EXE || path.join(process.env.ProgramFiles || "", "Google/Chrome/Application/chrome.exe");
let chromium;
try { ({chromium} = require(process.env.IR_PLAYWRIGHT_DIR || "playwright-core")); } catch {}
const skip = !chromium || !fs.existsSync(chrome) ? "Optional local Chromium/playwright-core required" : false;
const columns = ["run_id", "query_id", "article_id", "grade", "annotator", "reviewer", "notes",
  "query_text", "query_time", "query_place", "title", "date", "dateline", "content"];
const immutable = columns.filter(c => !["grade", "annotator", "reviewer", "notes"].includes(c));
const csv = rows => "\uFEFF" + [columns, ...rows.map(r => columns.map(c => r[c]))]
  .map(row => row.map(s => '"' + s.replaceAll('"', '""') + '"').join(",")).join("\r\n") + "\r\n";
const digest = value => createHash("sha256").update(value).digest("hex");

async function openPage(t, file) {
  const browser = await chromium.launch({executablePath: chrome, headless: true});
  t.after(() => browser.close());
  const context = await browser.newContext({offline: true, acceptDownloads: true, viewport: {width: 1440, height: 960}});
  const page = await context.newPage();
  const errors = [], network = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", request => { if (/^https?:/.test(request.url())) network.push(request.url()); });
  await page.goto(pathToFileURL(file).href);
  await page.locator("#import-csv").waitFor();
  await page.waitForFunction(() => !document.getElementById("import-csv").disabled);
  return {page, errors, network};
}

async function load(page, file, status) {
  await page.locator("#import-csv").setInputFiles(file);
  await page.waitForFunction(() => !document.getElementById("import-csv").disabled &&
    document.getElementById("import-csv").value === "");
  assert.match(await page.locator("#file-status").textContent(), status);
}

async function exportFile(page, id, filename) {
  const event = page.waitForEvent("download");
  await page.locator(id).click();
  const download = await event;
  assert.equal(download.suggestedFilename(), filename);
  return fs.readFileSync(await download.path(), "utf8");
}

async function readRows(page, text) {
  return page.evaluate(text => parseAssignment(text), text);
}

test("real, blank 210-pair assignment loads offline and round-trips exactly", {skip}, async t => {
  const hash = digest(fs.readFileSync(assignment));
  const {page, errors, network} = await openPage(t, path.join(ui, "relevance_annotator.html"));
  await load(page, assignment, /Loaded the verified 210-pair assignment/);
  assert.equal(await page.locator("#graded-count").textContent(), "0");
  assert.equal(await page.locator("#remaining-count").textContent(), "210");
  assert.equal(await page.locator("#pair-select option").count(), 210);
  assert.equal(await page.locator("#export-final").isDisabled(), true);
  const rows = await readRows(page, fs.readFileSync(assignment, "utf8"));
  assert.deepEqual(await readRows(page, await exportFile(page, "#export-draft", "Baraa-draft.csv")), rows);
  assert.ok(rows.every(row => !row.grade && !row.notes && !row.annotator && !row.reviewer));
  await page.locator("#query-filter").selectOption("T4");
  assert.equal(await page.locator("#query-text").textContent(), "No text constraint");
  assert.equal(await page.locator("#pair-select option").count(), 20);
  assert.equal(await page.locator("#article-content").textContent(), rows.find(row => row.query_id === "T4").content);
  await page.reload();
  await page.waitForFunction(() => document.getElementById("file-status").textContent.includes("Restored"));
  assert.equal(await page.locator("#query-filter").inputValue(), "T4");
  assert.equal(await page.locator("#graded-count").textContent(), "0");
  await page.locator("#theme").selectOption("dark");
  assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");
  await page.setViewportSize({width: 390, height: 844});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  assert.equal(digest(fs.readFileSync(assignment)), hash);
  assert.deepEqual(errors, []);
  assert.deepEqual(network, []);
});

test("isolated synthetic grading, safe import, review, refresh and scorer-compatible export", {skip}, async t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ir-relevance-fixture-"));
  // Only temporary, synthetic files are written by this test.
  t.after(() => {
    for (const file of fs.readdirSync(dir)) fs.unlinkSync(path.join(dir, file));
    fs.rmdirSync(dir);
  });
  const fixture = ["T1", "T2", "T3", "T4"].map((query_id, i) => ({
    run_id: "synthetic-review-test", query_id, article_id: String(910001 + i),
    grade: "", annotator: "", reviewer: "", notes: "",
    query_text: i === 3 ? "" : "Fictional subject " + i,
    query_time: "2000 January", query_place: "Fictional place",
    title: 'Synthetic "quoted", headline ' + i,
    date: "2000-01-02T03:04:05", dateline: "TEST CITY, Jan 2",
    content: 'First line, "quoted" café.\r\nSecond line.\n<b>Literal markup</b>'
  }));
  const identity = {runId: fixture[0].run_id,
    fingerprint: digest(JSON.stringify(fixture.map(row => immutable.map(c => row[c])))),
    counts: {T1: 1, T2: 1, T3: 1, T4: 1}};
  for (const name of ["relevance_annotator.html", "relevance_annotator.css"]) {
    fs.copyFileSync(path.join(ui, name), path.join(dir, name));
  }
  const script = fs.readFileSync(path.join(ui, "relevance_annotator.js"), "utf8");
  const syntheticScript = script.replace(/const ASSIGNMENT = \{[\s\S]*?\n\};/, "const ASSIGNMENT = " + JSON.stringify(identity) + ";");
  assert.notEqual(syntheticScript, script);
  fs.writeFileSync(path.join(dir, "relevance_annotator.js"), syntheticScript);
  function write(name, rows) {
    const file = path.join(dir, name);
    fs.writeFileSync(file, csv(rows), "utf8");
    return file;
  }
  const blank = write("synthetic-blank.csv", fixture);
  const {page, errors, network} = await openPage(t, path.join(dir, "relevance_annotator.html"));
  await load(page, blank, /Loaded the verified 4-pair assignment/);
  assert.equal(await page.locator("#article-title").textContent(), fixture[0].title);
  assert.equal(await page.locator("#article-content").textContent(), fixture[0].content);
  assert.equal(await page.locator("#article-content b").count(), 0);
  assert.equal(await page.locator("#export-final").isDisabled(), true);

  const notes = page.locator("#notes");
  await notes.fill('Human fixture note, "quoted" é\nSecond line: ');
  await notes.press("0");
  await notes.press("f");
  const firstNotes = await notes.inputValue();
  assert.equal(await page.locator("#graded-count").textContent(), "0");
  assert.equal(await page.locator("#flagged-count").textContent(), "0");
  await page.locator("h1").click();
  await page.keyboard.press("1");
  await page.locator('[data-grade="2"]').click();
  assert.equal(await page.locator("#grade-status").textContent(), "Grade 2");
  assert.equal(await notes.inputValue(), firstNotes);
  await page.locator("h1").click();
  await page.keyboard.press("f");
  await page.keyboard.press("ArrowRight");
  assert.equal(await page.locator("#article-id").textContent(), "Article 910002");
  await page.locator("#skip").click();
  assert.equal(await page.locator("#article-id").textContent(), "Article 910003");
  await page.locator("#query-filter").selectOption("T1");
  assert.equal(await page.locator("#grade-status").textContent(), "Grade 2");
  assert.equal(await page.locator("#flag").isChecked(), true);
  await page.reload();
  await page.waitForFunction(() => document.getElementById("file-status").textContent.includes("Restored"));
  assert.equal(await notes.inputValue(), firstNotes);
  assert.equal(await page.locator("#flagged-count").textContent(), "1");
  assert.equal(await page.locator("#graded-count").textContent(), "1");
  const draftText = await exportFile(page, "#export-draft", "Baraa-draft.csv");
  const draft = await readRows(page, draftText);
  assert.equal(draft[0].grade, "2");
  assert.ok(draft[0].notes.endsWith(firstNotes));
  assert.equal(draft[0].reviewer, "");
  assert.ok(draft.slice(1).every(row => row.grade === ""));

  // Recover the exported draft independently of local storage.
  const freshContext = await page.context().browser().newContext({offline: true});
  try {
    const fresh = await freshContext.newPage();
    await fresh.goto(pathToFileURL(path.join(dir, "relevance_annotator.html")).href);
    await fresh.waitForFunction(() => !document.getElementById("import-csv").disabled);
    const draftPath = path.join(dir, "synthetic-draft.csv");
    fs.writeFileSync(draftPath, draftText);
    await load(fresh, draftPath, /Loaded the verified 4-pair assignment/);
    assert.equal(await fresh.locator("#grade-status").textContent(), "Grade 2");
    assert.equal(await fresh.locator("#flag").isChecked(), true);
    assert.equal(await fresh.locator("#notes").inputValue(), firstNotes);
  } finally { await freshContext.close(); }

  // Blank re-import cannot clear completed work; conflicts are deliberately kept.
  await load(page, blank, /Existing judgments preserved/);
  const conflicting = fixture.map((r, i) => i ? r : {...r, grade: "0", annotator: "Synthetic annotator"});
  const conflictFile = write("synthetic-conflict.csv", conflicting);
  page.once("dialog", dialog => dialog.dismiss());
  await load(page, conflictFile, /Import cancelled/);
  page.once("dialog", dialog => dialog.accept());
  await load(page, conflictFile, /1 conflicting rows kept locally/);
  assert.equal(await page.locator("#grade-status").textContent(), "Grade 2");
  for (const [name, rows, reason] of [
    ["wrong-run.csv", fixture.map(r => ({...r, run_id: "other"})), /another evaluation run/],
    ["duplicate.csv", [...fixture.slice(0, 3), fixture[0]], /Duplicate training pair/],
    ["changed.csv", fixture.map((r, i) => i ? r : {...r, content: "Changed"}), /fingerprint differs/],
    ["short.csv", fixture.slice(0, 3), /exactly 4 training pairs/],
    ["bad-grade.csv", fixture.map((r, i) => i ? r : {...r, grade: "3", annotator: "Fixture"}), /Invalid grade/]
  ]) {
    await load(page, write(name, rows), reason);
    assert.equal(await page.locator("#grade-status").textContent(), "Grade 2");
  }

  await page.locator("#status-filter").selectOption("flagged");
  assert.equal(await page.locator("#pair-select option").count(), 1);
  await page.locator("#review-mode").check();
  assert.equal(await page.locator("#primary-controls").isHidden(), true);
  assert.ok(!(await page.locator("#pair-select option").first().textContent()).includes("grade 2"));
  await page.locator("#reviewer-name").fill("Synthetic reviewer");
  await page.locator("#proposed-grade").selectOption("0");
  await page.locator("#review-comment").fill('Independent fixture comment, "quoted"\nSecond line');
  await page.reload();
  await page.waitForFunction(() => document.getElementById("file-status").textContent.includes("Restored"));
  assert.equal(await page.locator("#review-mode").isChecked(), true);
  assert.match(await page.locator("#review-comment").inputValue(), /Independent fixture comment/);
  const reviewText = await exportFile(page, "#export-review", "Baraa-review.csv");
  const review = await page.evaluate(text => {
    const [header, row] = parseCsv(text);
    return Object.fromEntries(header.map((c, i) => [c, row[i]]));
  }, reviewText);
  assert.equal(review.flagged, "yes");
  assert.equal(review.original_grade, "2");
  assert.equal(review.proposed_grade, "0");
  assert.equal(review.original_notes, firstNotes);
  assert.match(review.reviewer_comment, /Independent fixture comment/);
  await page.locator("#review-mode").uncheck();
  assert.equal(await page.locator("#grade-status").textContent(), "Grade 2");
  await page.locator("#query-filter").selectOption("all");
  await page.locator("#status-filter").selectOption("ungraded");
  assert.equal(await page.locator("#pair-select option").count(), 3);
  for (let i = 0; i < 3; i++) await page.locator('[data-grade="1"]').click();
  assert.equal(await page.locator("#graded-count").textContent(), "4");
  assert.equal(await page.locator("#remaining-count").textContent(), "0");
  assert.equal(await page.locator("#export-final").isDisabled(), false);
  const finalText = await exportFile(page, "#export-final", "Baraa-final.csv");
  const completed = await readRows(page, finalText);
  assert.deepEqual(completed.map(r => immutable.map(c => r[c])), fixture.map(r => immutable.map(c => r[c])));
  assert.deepEqual(completed.map(r => r.grade), ["2", "1", "1", "1"]);
  assert.ok(completed.every(r => r.annotator === "Baraa" && r.reviewer === ""));

  // Actual Python importer, using only the fictional run and pool in TEMP.
  const final = path.join(dir, "Baraa-final.csv");
  const metadata = path.join(dir, "fixture.json");
  fs.writeFileSync(final, finalText, "utf8");
  fs.writeFileSync(metadata, JSON.stringify({
    run: {run_id: fixture[0].run_id, queries: fixture.map(row => ({
      id: row.query_id, text: row.query_text, time: row.query_time, place: row.query_place}))},
    pool: fixture.map(row => ({...row, id: row.article_id}))
  }));
  const result = spawnSync(python, ["-c", [
    "import json, sys",
    "from pathlib import Path",
    "from evaluation import training_tuning as t",
    "data = json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))",
    "grades = t.import_grades([Path(sys.argv[1])], data['run'], data['pool'])",
    "assert grades == {'T1': {'910001': 2}, 'T2': {'910002': 1}, 'T3': {'910003': 1}, 'T4': {'910004': 1}}"
  ].join("\n"), final, metadata], {cwd: root, encoding: "utf8", env: {...process.env, PYTHONDONTWRITEBYTECODE: "1"}});
  assert.equal(result.status, 0, result.stderr || String(result.error));
  assert.deepEqual(errors, []);
  assert.deepEqual(network, []);
});
