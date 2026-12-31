// Runs the search away from the page, so the page never freezes.
import { Engine, QueryError } from "./index.js";

const DATA = new URL("../data/", import.meta.url), VENDOR = new URL("../vendor/", import.meta.url);
const CACHE = "news-demo-v1";  // change this name when the data changes
const BIG = /\.(bin|gz|onnx|wasm)$/;

// Big files stay in the browser cache, so the second visit is fast.
async function get(url) {
  if (!BIG.test(new URL(url).pathname) || !self.caches) return check(await fetch(url));
  let cache = null;
  try { cache = await caches.open(CACHE); } catch (err) { /* private window */ }
  const saved = await cache?.match(url);
  if (saved) return saved;
  const response = check(await fetch(url));
  try { await cache?.put(url, response.clone()); } catch (err) { /* no space left */ }
  return response;
}
function check(response) {
  if (!response.ok) throw new Error(`Download failed: ${response.url} (${response.status})`);
  return response;
}
const load = {
  json: async (path) => (await get(new URL(path, DATA).href)).json(),
  binary: async (path) => {
    const response = await get(new URL(path, DATA).href);
    if (!path.endsWith(".gz")) return response.arrayBuffer();
    const bytes = await response.arrayBuffer(), head = new Uint8Array(bytes, 0, 2);
    // Some servers unpack .gz files on the way.
    if (head[0] !== 0x1f || head[1] !== 0x8b) return bytes;
    return new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
  },
};

let model = null;
function openModel() {
  model ??= (async () => {
    const { pipeline, env } = await import("../vendor/transformers.min.js");
    env.allowRemoteModels = false;
    env.useBrowserCache = true;
    env.localModelPath = new URL("models/", VENDOR).href;
    env.backends.onnx.wasm.wasmPaths = VENDOR.href;
    env.backends.onnx.wasm.numThreads = 1;
    return pipeline("feature-extraction", "all-MiniLM-L6-v2", { quantized: true });
  })().catch((err) => { model = null; throw err; });
  return model;
}
async function embed(text) {
  const run = await openModel();
  return (await run(text.normalize("NFKC"), { pooling: "mean", normalize: true })).data;
}

const engine = new Engine(load, embed);
const report = (status) => self.postMessage({ status });
report("words");
const ready = engine.open();
ready.then(() => { report("meaning"); return Promise.all([openModel(), engine.openVectors()]); })
  .then(() => report("ready"), (err) => { console.error(err); report("error"); });

const routes = {
  "/autocomplete": (body) => ({ suggestions: engine.autocomplete(body.q || ""), warnings: [] }),
  "/search": (body) => engine.search(body),
  "/georeferences": (body) => engine.georeferences(body),
  "/timeline": (body) => engine.timeline(body),
  "/article": (body) => engine.article(body.id),
};
self.onmessage = async ({ data: { id, path, body } }) => {
  try {
    await ready;
    self.postMessage({ id, code: 200, answer: await routes[path](body) });
  } catch (err) {
    if (err instanceof QueryError) self.postMessage({ id, code: 422, answer: { error: err.message, warnings: err.warnings } });
    else {
      console.error(err);
      self.postMessage({ id, code: 503, answer: { error: "The demo could not load its data. Check your connection and reload the page.", warnings: [] } });
    }
  }
};
