// Mock mode for testing the page without Elasticsearch: open index.html?mock
// Imitates the four routes and their shapes in AGENTS.md section 5, including the
// 422 error and warning cases. Rankings and filtered counts are fake.
"use strict";

(function () {
  const KNOWN_PLACES = ["brazil", "persian gulf", "tokyo", "london", "japan", "u.s.", "united states", "new york",
    "canada", "washington", "u.k.", "west germany", "kuwait", "saudi arabia", "jakarta", "houston"];
  const KNOWN_TIME = /\b(1987|1986|january|february|march|april|may|june|july|august|september|october|november|december|week|month|year|yesterday|today)\b/i;

  function respond(status, body) {
    return Promise.resolve(new Response(JSON.stringify(body), {
      status, headers: { "Content-Type": "application/json" },
    }));
  }

  // One-edit typo tolerance, like a fuzzy match with fuzziness 1.
  function closeEnough(word, prefix) {
    const head = word.slice(0, prefix.length);
    if (head === prefix) return true;
    if (head.length !== prefix.length || prefix.length < 4) return false;
    let diff = 0;
    for (let i = 0; i < prefix.length; i++) if (head[i] !== prefix[i]) diff++;
    if (diff <= 1) return true;
    // one adjacent swap, e.g. "cocao" for "cocoa"
    for (let i = 0; i < prefix.length - 1; i++) {
      const swapped = prefix.slice(0, i) + prefix[i + 1] + prefix[i] + prefix.slice(i + 2);
      if (head === swapped) return true;
    }
    return false;
  }

  function autocomplete(q) {
    const terms = q.toLowerCase().split(/\s+/).filter(Boolean);
    if (q.trim().length < 3) return [];
    return window.MOCK_DATA.titles.filter((title) => {
      const words = title.toLowerCase().split(/[^a-z0-9.]+/);
      return terms.every((t) => words.some((w) => closeEnough(w, t)));
    }).slice(0, 10);
  }

  // Returns {time, place, warnings} like the query analyzer: unresolved parts become warnings.
  function analyze(body) {
    const warnings = [];
    const time = body.time && KNOWN_TIME.test(body.time);
    const place = body.place && KNOWN_PLACES.includes(body.place.toLowerCase());
    if (body.time && !time) warnings.push(`Could not resolve time '${body.time}'; the time component was ignored.`);
    if (body.place && !place) warnings.push(`Could not resolve place '${body.place}'; the place component was ignored.`);
    return { text: Boolean(body.text), time, place, warnings };
  }

  // Produce contract-shaped sample results/warnings for UI development, with simple word overlap only.
  function search(body) {
    const q = analyze(body);
    if (!q.text && !q.time && !q.place) {
      return respond(422, { error: "No usable text, time or place component", warnings: q.warnings });
    }
    const variant = body.variant || "D";
    const usable = q.text || ((variant === "C" || variant === "D") && (q.time || q.place));
    if (!usable) {
      q.warnings.push(`Variant ${variant} has no usable signal: it needs query text.`);
      return respond(200, { total: 0, results: [], warnings: q.warnings });
    }
    const words = (body.text || "").toLowerCase().split(/\W+/).filter((w) => w.length > 2);
    let scored = window.MOCK_DATA.articles.map((a) => {
      const hay = `${a.title} ${a.snippet}`.toLowerCase();
      return { ...a, score: words.reduce((s, w) => s + (hay.includes(w) ? 1 : 0), 0) };
    });
    if (words.length) scored = scored.filter((a) => a.score > 0);
    scored.sort((a, b) => b.score - a.score || b.date.localeCompare(a.date) || Number(a.id) - Number(b.id));
    const top = scored[0] ? scored[0].score || 1 : 1;
    const results = scored.slice(0, body.limit || 10).map((a) => ({ ...a, score: (a.score || 0.5) / top }));
    return respond(200, { total: scored.length, results, warnings: q.warnings });
  }

  // Simulate a filtered view or an unresolved query with sample data; use the actual API for measured counts.
  function analytics(kind, body) {
    const filtered = Object.keys(body).length > 0;
    const q = analyze(body);
    if (filtered && !q.text && !q.time && !q.place) {
      return respond(422, { error: "No supplied analytics filter could be resolved", warnings: q.warnings });
    }
    const factor = filtered ? 0.05 : 1;   // fake filtering: scale the whole-collection counts
    if (kind === "places") {
      const places = window.MOCK_DATA.places.map((p) => ({ ...p, count: Math.max(1, Math.round(p.count * factor)) }));
      return respond(200, { places, warnings: q.warnings });
    }
    const buckets = window.MOCK_DATA.buckets.map((b) => ({ ...b, count: Math.round(b.count * factor) }));
    return respond(200, { buckets, warnings: q.warnings });
  }

  window.mockFetch = function (path, init) {
    const url = new URL(path, "http://mock.local");
    const body = init && init.body ? JSON.parse(init.body) : {};
    if (url.pathname === "/autocomplete") {
      return respond(200, { suggestions: autocomplete(url.searchParams.get("q") || ""), warnings: [] });
    }
    if (url.pathname === "/search") return search(body);
    if (url.pathname === "/georeferences") return analytics("places", body);
    if (url.pathname === "/timeline") return analytics("days", body);
    return respond(404, { error: "Not Found", warnings: [] });
  };
})();
