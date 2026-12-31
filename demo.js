// The page (app.js) is the same as in the full project. It calls four API addresses with fetch;
// here a worker in the browser answers them instead of FastAPI and Elasticsearch.
"use strict";
(function () {
  const PATHS = ["/autocomplete", "/search", "/georeferences", "/timeline", "/article"];
  const waiting = new Map();
  let next = 0;
  const worker = new Worker("engine/worker.js", { type: "module" });
  const line = document.getElementById("demo-status");
  const TEXT = {
    words: "Loading 21,578 articles…",
    meaning: "Keyword, time and place search is ready. Loading the language model for semantic search (about 40 MB, first visit only)…",
    ready: "Ready. Everything runs in your browser.",
    error: "A part of the demo did not load. Variants A and C may still work. Reload the page to try again.",
  };
  worker.onmessage = ({ data }) => {
    if (data.status) { line.textContent = TEXT[data.status]; line.dataset.state = data.status; return; }
    const resolve = waiting.get(data.id);
    waiting.delete(data.id);
    resolve(new Response(JSON.stringify(data.answer), { status: data.code, headers: { "Content-Type": "application/json" } }));
  };
  worker.onerror = () => {
    line.textContent = "This browser cannot run the demo. Please use a recent version of Chrome, Edge, Firefox or Safari.";
    line.dataset.state = "error";
    for (const resolve of waiting.values()) resolve(new Response(JSON.stringify({ error: line.textContent, warnings: [] }), { status: 503 }));
    waiting.clear();
  };
  const realFetch = window.fetch.bind(window);
  window.fetch = (input, init) => {
    const url = typeof input === "string" && input.startsWith("/") ? new URL(input, location.origin) : null;
    if (!url || !PATHS.includes(url.pathname)) return realFetch(input, init);
    const body = init && init.body ? JSON.parse(init.body) : Object.fromEntries(url.searchParams);
    return new Promise((resolve) => { waiting.set(++next, resolve); worker.postMessage({ id: next, path: url.pathname, body }); });
  };
})();
