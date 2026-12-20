// Run with node --test tests/test_frontend_requests.js.
// Execute the page script with minimal DOM elements and a delayed search response.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function element() {
  return {
    value: "", textContent: "", children: [], handlers: {}, clientWidth: 500,
    classList: { toggle() {} },
    setAttribute() {},
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
    addEventListener(name, handler) { this.handlers[name] = handler; },
  };
}

function page() {
  const elements = new Map();
  const get = (id) => {
    if (!elements.has(id)) elements.set(id, element());
    return elements.get(id);
  };
  get("variant").value = "D";
  get("limit").value = "10";
  const requests = new Map();
  const timers = new Map();
  let timerId = 0;
  const window = {
    addEventListener() {},
    fetch(route) {
      return new Promise((resolve) => {
        if (!requests.has(route)) requests.set(route, []);
        requests.get(route).push(resolve);
      });
    },
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../frontend/app.js"), "utf8"), {
    window, location: { search: "" }, URLSearchParams,
    setTimeout(callback) { timers.set(++timerId, callback); return timerId; },
    clearTimeout(id) { timers.delete(id); },
    document: { getElementById: get, activeElement: get("text"), querySelectorAll: () => [],
      createElement: element, createElementNS: element },
  });
  return {
    get,
    submit() { get("search-form").handlers.submit({ preventDefault() {} }); },
    flushTimers() {
      const callbacks = [...timers.values()];
      timers.clear();
      callbacks.forEach((callback) => callback());
    },
    async reply(route = "/search", data = { total: 1, warnings: [], results: [
        { id: "1", title: "BAHIA COCOA REVIEW", date: "1987-02-26T15:01:01", score: 1, geopoint: { lat: -12.9, lon: -38.5 } },
      ] }, ok = true, index = 0) {
      const finish = requests.get(route).splice(index, 1)[0];
      finish({ ok, status: ok ? 200 : 422, json: async () => data });
      await new Promise(setImmediate);
    },
  };
}

for (const action of ["Clear", "empty search"]) {
  test(`a delayed search cannot repopulate results after ${action}`, async () => {
    const { get, submit, reply } = page();
    get("text").value = "cocoa";
    submit();
    if (action === "Clear") {
      get("clear").handlers.click();
    } else {
      get("text").value = "";
      submit();
    }
    await reply();
    assert.equal(get("results").children.length, 0);
    assert.equal(get("map-results").children.length, 0);
  });
}

test("a current search response still renders results and map markers", async () => {
  const { get, submit, reply } = page();
  get("text").value = "cocoa";
  submit();
  await reply();
  assert.equal(get("results").children.length, 1);
  assert.equal(get("map-results").children.length, 1);
});

test("a delayed response from a previous variant cannot reappear", async () => {
  const { get, submit, reply } = page();
  get("text").value = "cocoa";
  submit();
  get("variant").value = "A";
  get("variant").handlers.change();
  await reply();
  assert.equal(get("results").children.length, 0);
  assert.match(get("results-status").textContent, /Variant changed/);
});

test("a new search clears old results and markers while loading", async () => {
  const { get, submit, reply } = page();
  get("text").value = "cocoa";
  submit();
  await reply();
  get("text").value = "oil";
  submit();
  assert.equal(get("results").children.length, 0);
  assert.equal(get("map-results").children.length, 0);
  await reply();
  assert.equal(get("results").children.length, 1);
});

test("a failed timeline request clears previously successful table rows and chart", async () => {
  const { get, submit, reply } = page();
  await reply("/timeline", { buckets: [{ date: "1987-02-26", count: 229 }], warnings: [] });
  assert.equal(get("timeline-table").children.length, 1);
  get("place").value = "zzzznotarealplace";
  submit();
  await reply("/timeline", { error: "No usable filter", warnings: ["Unresolved place"] }, false);
  assert.equal(get("timeline-table").children.length, 0);
  assert.equal(get("timeline").children.length, 0);
  assert.match(get("timeline-status").textContent, /No usable filter/);
});

test("Escape invalidates a pending autocomplete request", async () => {
  const { get, flushTimers, reply } = page();
  get("text").value = "coc";
  get("text").handlers.input();
  flushTimers();
  get("text").handlers.keydown({ key: "Escape" });
  await reply("/autocomplete?q=coc", { suggestions: ["BAHIA COCOA REVIEW"], warnings: [] });
  assert.equal(get("suggestions").hidden, true);
  assert.equal(get("suggestions").children.length, 0);
});

test("an old autocomplete reply cannot reopen suggestions during the next debounce", async () => {
  const { get, flushTimers, reply } = page();
  get("text").value = "coc";
  get("text").handlers.input();
  flushTimers();
  get("text").value = "oil";
  get("text").handlers.input();
  await reply("/autocomplete?q=coc", { suggestions: ["BAHIA COCOA REVIEW"], warnings: [] });
  assert.equal(get("suggestions").hidden, true);
  flushTimers();
  await reply("/autocomplete?q=oil", { suggestions: ["OIL PRICES"], warnings: [] });
  assert.equal(get("suggestions").children[0].textContent, "OIL PRICES");
});
