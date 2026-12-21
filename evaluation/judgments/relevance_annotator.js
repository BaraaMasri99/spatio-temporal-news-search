"use strict";

// Fixed to the preserved scrumir25audit training assignment. The SHA-256 covers
// every immutable CSV field in original row order, independently of human labels.
const ASSIGNMENT = {
  runId: "06d362698e23627d4d1cddea2f2e24c89d3006c6ccad0c911236eea564483570",
  fingerprint: "578e138b256f1741142822ce2f9dcb3176ca95ceb272c3ada909221b136a719f",
  counts: {T1: 61, T2: 68, T3: 61, T4: 20}
};
const COLUMNS = ["run_id", "query_id", "article_id", "grade", "annotator", "reviewer", "notes",
  "query_text", "query_time", "query_place", "title", "date", "dateline", "content"];
const EDITABLE = ["grade", "annotator", "reviewer", "notes"];
const IMMUTABLE = COLUMNS.filter(c => !EDITABLE.includes(c));
const TOTAL = Object.values(ASSIGNMENT.counts).reduce((sum, count) => sum + count, 0);
const STORAGE_KEY = "scrumir-training-judgments-v1:" + ASSIGNMENT.fingerprint;
const FLAG = "[UNCERTAIN - REVIEW REQUESTED]\n";
const GRADES = ["", "0", "1", "2"];
const byId = id => document.getElementById(id);
const pairKey = row => row.query_id + ":" + row.article_id;
const isFlagged = row => row.notes.startsWith(FLAG);
const plainNotes = row => isFlagged(row) ? row.notes.slice(FLAG.length) : row.notes;
const hasWork = row => EDITABLE.some(column => row[column] !== "");
const emptyReview = () => ({name: "", grade: "", comment: ""});

let state = {rows: [], reviews: {}, current: 0, query: "all", status: "all", reviewerName: "", reviewMode: false};
let storageBlocked = false;

// Parse RFC 4180-style CSV, retaining newlines and all characters inside quotes.
// The assignment uses UTF-8 with a BOM, which is removed only at the start.
function parseCsv(text) {
  text = text.replace(/^\uFEFF/, "");
  const records = [];
  let record = [], field = "", quoted = false, closed = false;
  const finishField = () => { record.push(field); field = ""; closed = false; };
  const finishRecord = () => { finishField(); records.push(record); record = []; };
  for (let i = 0; i < text.length; i++) {
    const char = text[i];
    if (quoted) {
      if (char === '"') {
        if (text[i + 1] === '"') { field += '"'; i++; }
        else { quoted = false; closed = true; }
      } else field += char;
    } else if (char === ",") {
      finishField();
    } else if (char === "\r" || char === "\n") {
      finishRecord();
      if (char === "\r" && text[i + 1] === "\n") i++;
    } else if (char === '"' && !field && !closed) {
      quoted = true;
    } else {
      if (closed || char === '"') throw new Error("Invalid CSV quotation near row " + (records.length + 1));
      field += char;
    }
  }
  if (quoted) throw new Error("Unclosed quoted CSV field.");
  if (record.length || field || closed) finishRecord();
  return records;
}

function parseAssignment(text) {
  const [header, ...records] = parseCsv(text);
  if (!header || JSON.stringify(header) !== JSON.stringify(COLUMNS)) {
    throw new Error("The CSV must contain the original 14 columns in their original order.");
  }
  return records.map((record, i) => {
    if (record.length !== COLUMNS.length) throw new Error("Wrong column count in CSV row " + (i + 2));
    return Object.fromEntries(COLUMNS.map((column, j) => [column, record[j]]));
  });
}

async function validateRows(rows) {
  if (!Array.isArray(rows) || rows.length !== TOTAL) {
    throw new Error("Expected exactly " + TOTAL + " training pairs.");
  }
  const seen = new Set();
  const counts = {};
  for (const row of rows) {
    if (!row || Object.keys(row).length !== COLUMNS.length || COLUMNS.some(c => typeof row[c] !== "string")) {
      throw new Error("Invalid row structure.");
    }
    if (row.run_id !== ASSIGNMENT.runId) throw new Error("This CSV belongs to another evaluation run.");
    if (!Object.hasOwn(ASSIGNMENT.counts, row.query_id) || !/^[1-9][0-9]*$/.test(row.article_id)) {
      throw new Error("Invalid training query or article ID.");
    }
    const key = pairKey(row);
    if (seen.has(key)) throw new Error("Duplicate training pair " + key);
    seen.add(key);
    counts[row.query_id] = (counts[row.query_id] || 0) + 1;
    if (!GRADES.includes(row.grade) || (row.grade !== "" && !row.annotator.trim())) {
      throw new Error("Invalid grade or missing annotator for " + key);
    }
  }
  if (Object.keys(ASSIGNMENT.counts).some(q => counts[q] !== ASSIGNMENT.counts[q])) {
    throw new Error("Training query counts differ from the saved assignment.");
  }
  if (!window.crypto?.subtle) throw new Error("SHA-256 verification is unavailable. Open this local page in Chrome or Edge.");
  const original = JSON.stringify(rows.map(row => IMMUTABLE.map(c => row[c])));
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(original));
  const fingerprint = Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, "0")).join("");
  if (fingerprint !== ASSIGNMENT.fingerprint) {
    throw new Error("Assignment fingerprint differs. Keep original IDs, article/query fields and row order.");
  }
}

function encodeCsv(columns, rows) {
  const quote = value => '"' + value.replaceAll('"', '""') + '"';
  return "\uFEFF" + [columns, ...rows.map(row => columns.map(c => row[c]))]
    .map(record => record.map(quote).join(",")).join("\r\n") + "\r\n";
}

function downloadCsv(name, columns, rows) {
  const url = URL.createObjectURL(new Blob([encodeCsv(columns, rows)], {type: "text/csv;charset=utf-8"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function fileStatus(message, type = "") {
  byId("file-status").textContent = message;
  byId("file-status").className = "status " + type;
}

function storageStatus(message, type = "") {
  byId("storage-status").textContent = message;
  byId("storage-status").className = "muted " + type;
}

function save() {
  if (!state.rows.length || storageBlocked) return;
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    storageStatus("Saved in this browser. Browser storage is temporary; export a draft regularly.");
  } catch {
    storageBlocked = true;
    storageStatus("Automatic saving failed. Export a draft and review sheet before closing this page.", "error");
  }
}

async function restore() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (!saved) return;
    const restored = JSON.parse(saved);
    await validateRows(restored.rows);
    const keys = new Set(restored.rows.map(pairKey));
    for (const [key, review] of Object.entries(restored.reviews)) {
      if (!keys.has(key) || !review || typeof review.name !== "string" ||
          !GRADES.includes(review.grade) || typeof review.comment !== "string") {
        throw new Error("Invalid saved review data.");
      }
    }
    if (!Number.isInteger(restored.current) || restored.current < 0 || restored.current >= TOTAL ||
        !["all", ...Object.keys(ASSIGNMENT.counts)].includes(restored.query) ||
        !["all", "ungraded", "flagged"].includes(restored.status) ||
        typeof restored.reviewerName !== "string" || typeof restored.reviewMode !== "boolean") {
      throw new Error("Invalid saved navigation state.");
    }
    state = restored;
    byId("query-filter").value = state.query;
    byId("status-filter").value = state.status;
    byId("review-mode").checked = state.reviewMode;
    fileStatus("Restored your saved training assignment and progress.");
    storageStatus("Recovered browser progress. Download a draft regularly.");
  } catch {
    storageBlocked = true;
    storageStatus("Could not restore saved browser data. It has been preserved. Load a backup CSV and export drafts; automatic saving is paused in this tab.", "error");
  }
}

// Merge only rows without conflicting human work. A blank master can never
// erase a grade, note, flag, or reviewer already saved in the browser.
async function importFile(file) {
  const text = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
  const incoming = parseAssignment(text);
  await validateRows(incoming);
  if (!state.rows.length) {
    state.rows = incoming;
    state.current = 0;
    fileStatus("Loaded the verified " + TOTAL + "-pair assignment.");
  } else {
    const conflicts = incoming.filter((row, i) => hasWork(row) && hasWork(state.rows[i]) &&
      EDITABLE.some(c => row[c] !== state.rows[i][c]));
    if (conflicts.length && !confirm(conflicts.length + " imported rows conflict with browser progress. " +
        "Keep the existing conflicting judgments and merge only untouched rows? Choose Cancel to leave everything as it is.")) {
      fileStatus("Import cancelled. Browser progress was preserved.", "warning");
      return;
    }
    let added = 0;
    incoming.forEach((row, i) => {
      if (!hasWork(state.rows[i]) && hasWork(row)) { state.rows[i] = row; added++; }
    });
    fileStatus("Merged " + added + " new judgments or notes. " + conflicts.length +
      " conflicting rows kept locally. Existing judgments preserved.", conflicts.length ? "warning" : "");
  }
  render();
  save();
}

function filteredIndices() {
  return state.rows.flatMap((row, i) =>
    (state.query === "all" || row.query_id === state.query) &&
    (state.status === "all" || (state.status === "ungraded" && row.grade === "") ||
      (state.status === "flagged" && isFlagged(row))) ? [i] : []);
}

function renderProgress() {
  const graded = state.rows.filter(row => row.grade !== "").length;
  const flagged = state.rows.filter(isFlagged).length;
  byId("graded-count").textContent = graded;
  byId("total-count").textContent = TOTAL;
  byId("remaining-count").textContent = TOTAL - graded;
  byId("flagged-count").textContent = flagged;
  byId("overall-progress").max = TOTAL;
  byId("overall-progress").value = graded;
  const container = byId("query-progress");
  container.replaceChildren();
  for (const [query, total] of Object.entries(ASSIGNMENT.counts)) {
    const done = state.rows.filter(row => row.query_id === query && row.grade !== "").length;
    const line = document.createElement("div");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = query + " · " + done + "/" + total;
    button.disabled = !state.rows.length;
    button.onclick = () => {
      state.query = query;
      byId("query-filter").value = query;
      state.current = 0;
      render(); save(); scrollToPair();
    };
    const progress = document.createElement("progress");
    progress.max = total; progress.value = done;
    progress.setAttribute("aria-label", query + " graded pairs");
    line.append(button, progress);
    container.append(line);
  }
  byId("export-draft").disabled = !state.rows.length;
  byId("export-review").disabled = !state.rows.some(row => isFlagged(row) || reviewHasWork(pairKey(row)));
  byId("export-final").disabled = byId("review-mode").checked || graded !== TOTAL ||
    state.rows.some(row => !row.annotator.trim());
}

function render() {
  renderProgress();
  const indices = filteredIndices();
  const loaded = state.rows.length > 0;
  byId("status-filter").disabled = !loaded;
  byId("query-filter").disabled = !loaded;
  byId("pair-select").disabled = !indices.length;
  byId("filter-count").textContent = loaded ? indices.length + " matching pairs" : "No assignment loaded";
  if (indices.length && !indices.includes(state.current)) {
    state.current = indices.find(i => i >= state.current) ?? indices.at(-1);
  }
  const jump = byId("pair-select");
  jump.replaceChildren();
  for (const i of indices) {
    const row = state.rows[i];
    const option = document.createElement("option");
    option.value = i;
    option.textContent = (i + 1) + ". " + row.query_id + " · ID " + row.article_id +
      (byId("review-mode").checked || row.grade === "" ? "" : " · grade " + row.grade) +
      (isFlagged(row) ? " · flagged" : "");
    jump.append(option);
  }
  jump.value = String(state.current);
  byId("pair-view").hidden = !indices.length;
  byId("judgment-panel").hidden = !indices.length;
  byId("empty-state").hidden = !!indices.length;
  if (!indices.length) {
    if (loaded) {
      byId("empty-state").querySelector("h2").textContent = "No matching pairs";
      byId("empty-state").querySelector("p").textContent = "Select another query or status filter to continue.";
    }
    return;
  }
  renderPair(state.rows[state.current], indices);
}

function setQueryValue(id, value, absent) {
  byId(id).textContent = value === "" ? absent : value;
  byId(id).classList.toggle("empty", value === "");
}

function reviewHasWork(key) {
  const review = state.reviews[key];
  return !!review && (review.grade !== "" || review.comment !== "");
}

function renderPair(row, indices) {
  byId("query-id").textContent = "Query " + row.query_id;
  byId("pair-position").textContent = "Pair " + (state.current + 1) + " / " + TOTAL;
  setQueryValue("query-text", row.query_text, "No text constraint");
  setQueryValue("query-time", row.query_time, "No time constraint");
  setQueryValue("query-place", row.query_place, "No place constraint");
  byId("article-id").textContent = "Article " + row.article_id;
  byId("article-date").textContent = row.date || "Publication date unavailable";
  byId("article-title").textContent = row.title || "(No title in source)";
  byId("article-dateline").textContent = row.dateline ? "Dateline: " + row.dateline : "Dateline unavailable";
  byId("article-content").textContent = row.content || "(No article body in source)";
  const reviewing = byId("review-mode").checked;
  byId("primary-controls").hidden = reviewing;
  byId("review-controls").hidden = !reviewing;
  byId("grade-status").textContent = reviewing ? "Review only" : row.grade === "" ? "Ungraded" : "Grade " + row.grade;
  byId("annotator-label").textContent = "Annotator: " + (row.annotator || "Baraa");
  document.querySelectorAll("[data-grade]").forEach(button =>
    button.setAttribute("aria-pressed", String(button.dataset.grade === row.grade)));
  byId("clear-grade").disabled = row.grade === "";
  byId("flag").checked = isFlagged(row);
  byId("notes").value = plainNotes(row);
  byId("adjudicated-reviewer").value = row.reviewer;
  const review = state.reviews[pairKey(row)] || emptyReview();
  byId("reviewer-name").value = review.name || state.reviewerName;
  byId("proposed-grade").value = review.grade;
  byId("review-comment").value = review.comment;
  byId("original-judgment").open = false;
  byId("original-grade").textContent = row.grade === "" ? "Primary grade: undecided" : "Primary grade: " + row.grade;
  byId("original-notes").textContent = plainNotes(row);
  const position = indices.indexOf(state.current);
  byId("previous").disabled = position === 0;
  byId("next").disabled = position === indices.length - 1;
  byId("skip").disabled = byId("next").disabled;
}

function currentRow() {
  return state.rows.length && filteredIndices().includes(state.current) ? state.rows[state.current] : null;
}

function scrollToPair() {
  if (!byId("pair-view").hidden) {
    window.scrollTo({top: byId("pair-view").getBoundingClientRect().top + window.scrollY - 12, behavior: "instant"});
  }
}

function navigate(offset) {
  const indices = filteredIndices();
  const next = indices[indices.indexOf(state.current) + offset];
  if (next === undefined) return;
  state.current = next;
  render(); save(); scrollToPair();
}

function setGrade(grade) {
  const row = currentRow();
  if (!row || byId("review-mode").checked || !GRADES.includes(grade)) return;
  const before = state.current;
  row.grade = grade;
  if (grade !== "") row.annotator = "Baraa";
  render(); save();
  if (state.current !== before) scrollToPair();
}

function setFlag(flagged) {
  const row = currentRow();
  if (!row || byId("review-mode").checked) return;
  row.notes = (flagged ? FLAG : "") + plainNotes(row);
  render(); save();
}

function updateReview() {
  const row = currentRow();
  if (!row || !byId("review-mode").checked) return;
  const review = {
    name: byId("reviewer-name").value,
    grade: byId("proposed-grade").value,
    comment: byId("review-comment").value
  };
  state.reviewerName = review.name;
  state.reviews[pairKey(row)] = review;
  renderProgress(); save();
}

function exportReview() {
  const columns = ["run_id", "query_id", "article_id", "flagged", "original_grade", "original_annotator",
    "original_reviewer", "original_notes", "reviewer_name", "proposed_grade", "reviewer_comment",
    ...IMMUTABLE.slice(3)];
  const rows = state.rows.filter(row => isFlagged(row) || reviewHasWork(pairKey(row))).map(row => {
    const review = state.reviews[pairKey(row)] || emptyReview();
    return {...row, flagged: isFlagged(row) ? "yes" : "no", original_grade: row.grade,
      original_annotator: row.annotator, original_reviewer: row.reviewer, original_notes: plainNotes(row),
      reviewer_name: review.name, proposed_grade: review.grade, reviewer_comment: review.comment};
  });
  if (!rows.length) return;
  downloadCsv("Baraa-review.csv", columns, rows);
  fileStatus("Exported " + rows.length + " flagged or independently reviewed pairs in a separate review sheet.");
}

byId("import-csv").addEventListener("change", async event => {
  const input = event.target, file = input.files[0];
  if (!file) return;
  input.disabled = true;
  try { await importFile(file); }
  catch (error) { fileStatus("Import rejected: " + error.message, "error"); }
  finally { input.value = ""; input.disabled = false; }
});
byId("query-filter").onchange = event => { state.query = event.target.value; state.current = 0; render(); save(); scrollToPair(); };
byId("status-filter").onchange = event => { state.status = event.target.value; render(); save(); scrollToPair(); };
byId("pair-select").onchange = event => { state.current = Number(event.target.value); render(); save(); scrollToPair(); };
byId("previous").onclick = () => navigate(-1);
byId("next").onclick = byId("skip").onclick = () => navigate(1);
document.querySelectorAll("[data-grade]").forEach(button => { button.onclick = () => setGrade(button.dataset.grade); });
byId("clear-grade").onclick = () => setGrade("");
byId("flag").onchange = event => setFlag(event.target.checked);
byId("notes").oninput = event => {
  const row = currentRow();
  if (!row || byId("review-mode").checked) return;
  row.notes = (isFlagged(row) ? FLAG : "") + event.target.value;
  save();
};
byId("adjudicated-reviewer").oninput = event => {
  const row = currentRow();
  if (row && !byId("review-mode").checked) { row.reviewer = event.target.value; save(); }
};
byId("review-mode").onchange = event => { state.reviewMode = event.target.checked; render(); save(); };
for (const id of ["reviewer-name", "proposed-grade", "review-comment"]) {
  byId(id).addEventListener("input", updateReview);
}
byId("export-draft").onclick = () => {
  if (!state.rows.length) return;
  downloadCsv("Baraa-draft.csv", COLUMNS, state.rows);
  fileStatus("Draft exported with all " + TOTAL + " rows, including unfinished grades and flags.");
};
byId("export-review").onclick = exportReview;
byId("export-final").onclick = async () => {
  try {
    await validateRows(state.rows);
    if (state.rows.some(row => row.grade === "" || !row.annotator.trim())) throw new Error("Complete every grade first.");
    downloadCsv("Baraa-final.csv", COLUMNS, state.rows);
    fileStatus("Complete CSV exported. Preserve the first pass and finish Ali's independent review before scoring.");
  } catch (error) { fileStatus("Final export rejected: " + error.message, "error"); }
};

document.addEventListener("keydown", event => {
  if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey ||
      event.target.closest("input, textarea, select, [contenteditable=true]") || !currentRow()) return;
  if (event.key === "ArrowLeft") { event.preventDefault(); navigate(-1); }
  else if (event.key === "ArrowRight") { event.preventDefault(); navigate(1); }
  else if (!byId("review-mode").checked && ["0", "1", "2"].includes(event.key)) {
    event.preventDefault(); setGrade(event.key);
  } else if (!byId("review-mode").checked && event.key.toLowerCase() === "f") {
    event.preventDefault(); setFlag(!isFlagged(currentRow()));
  }
});

byId("theme").onchange = event => {
  document.documentElement.dataset.theme = event.target.value;
  try { localStorage.setItem(STORAGE_KEY + ":theme", event.target.value); } catch { /* Theme is optional. */ }
};
window.addEventListener("storage", event => {
  if (event.key === STORAGE_KEY) {
    storageBlocked = true;
    storageStatus("Another tab changed this assignment. Automatic saving is paused here. Export your draft before reloading to avoid losing work.", "warning");
  }
});

async function start() {
  byId("import-csv").disabled = true;
  try {
    const theme = localStorage.getItem(STORAGE_KEY + ":theme");
    if (["system", "light", "dark"].includes(theme)) {
      byId("theme").value = theme;
      document.documentElement.dataset.theme = theme;
    }
  } catch { /* Storage status is handled by restore. */ }
  await restore();
  render();
  byId("import-csv").disabled = false;
}
start();
