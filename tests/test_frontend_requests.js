// Run with node --test tests/test_frontend_requests.js.
// Execute the page script with minimal DOM elements and a delayed search response.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function element() {
  return {
    value: "", textContent: "", children: [], handlers: {},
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
  let finishSearch;
  const window = {
    addEventListener() {},
    fetch(route) {
      if (route === "/search") return new Promise((resolve) => { finishSearch = resolve; });
      // Analytics is independent of this test: leave those requests pending.
      return new Promise(() => {});
    },
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../frontend/app.js"), "utf8"), {
    window, location: { search: "" }, URLSearchParams,
    document: { getElementById: get, querySelectorAll: () => [], createElement: element, createElementNS: element },
  });
  return {
    get,
    submit() { get("search-form").handlers.submit({ preventDefault() {} }); },
    async reply() {
      finishSearch({ ok: true, json: async () => ({ total: 1, warnings: [], results: [
        { id: "1", title: "BAHIA COCOA REVIEW", date: "1987-02-26T15:01:01", score: 1, geopoint: { lat: -12.9, lon: -38.5 } },
      ] }) });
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
