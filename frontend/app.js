// Search and analytics page for the four API services in AGENTS.md section 5.
// Open it from the API server (http://localhost:8000/). Add ?mock to the URL to use
// the sample responses in mock.js instead of the real API.
"use strict";

(function () {
  // Short helper to find an HTML element by its ID.
  const $ = (id) => document.getElementById(id);
  const SVG = "http://www.w3.org/2000/svg";
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MOCK = new URLSearchParams(location.search).has("mock");
  const latest = { search: 0, map: 0, timeline: 0, suggest: 0 };  // ignore out-of-date responses
  let lastResults = [];
  let lastBuckets = [];

  // ---------- API ----------

  // Returns {ok: true, data} or {ok: false, error, warnings}; never throws.
  async function api(path, body) {
    const fetcher = MOCK ? window.mockFetch : window.fetch.bind(window);
    // Use GET if there is no request body, or POST with JSON data.
    const init = body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    };
    let response;
    try {
      response = await fetcher(path, init);
    } catch (err) {
      return { ok: false, error: "Cannot reach the API. Start it with: uvicorn src.api.main:app, then open http://localhost:8000/", warnings: [] };
    }
    let data = null;
    try { data = await response.json(); } catch (err) { /* not JSON */ }
    if (!response.ok) {
      return {
        ok: false,
        error: (data && data.error) || `The API answered HTTP ${response.status}`,
        warnings: (data && Array.isArray(data.warnings)) ? data.warnings : [],
      };
    }
    return { ok: true, data };
  }

  // Read the three optional query components from the form; the backend handles their meaning.
  function queryTuple() {
    return { text: $("text").value.trim(), time: $("time").value.trim(), place: $("place").value.trim() };
  }

  // Analytics accepts any subset of the tuple; {} means the whole collection.
  function analyticsFilters(tuple) {
    const filters = {};
    for (const key of ["text", "time", "place"]) if (tuple[key]) filters[key] = tuple[key];
    return filters;
  }

  // ---------- Small helpers ----------

  // Use textContent for Reuters/user text so markup in article content cannot become HTML.
  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    return node;
  }

  // Dates have no timezone in the source, so format the text as is (no Date conversion).
  function formatDate(value) {
    const m = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/.exec(value || "");
    if (!m) return value || "";
    return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}` + (m[4] ? `, ${m[4]}:${m[5]}` : "");
  }

  function weekday(isoDay) {
    // Split the date into three numbers to find its weekday.
    const [y, mo, d] = isoDay.split("-").map(Number);
    return WEEKDAYS[new Date(Date.UTC(y, mo - 1, d)).getUTCDay()];
  }

  function setStatus(id, message, isError) {
    const node = $(id);
    node.textContent = message;
    node.classList.toggle("error", Boolean(isError));
  }

  function showWarnings(id, warnings) {
    const list = $(id);
    // Turn each warning string into a list item.
    list.replaceChildren(...(warnings || []).map((w) => el("li", {}, w)));
    list.hidden = !warnings || warnings.length === 0;
  }

  function describeScope(filters) {
    const parts = [];
    if (filters.text) parts.push(`text “${filters.text}”`);
    if (filters.time) parts.push(`time “${filters.time}”`);
    if (filters.place) parts.push(`place “${filters.place}”`);
    return parts.length ? "Filtered by " + parts.join(", ") : "Whole collection";
  }

  // ---------- Tooltip ----------

  const tip = $("tooltip");
  function showTip(event, lines) {
    tip.replaceChildren(...lines.map((line) => {
      const div = el("div");
      if (Array.isArray(line)) {
        div.append(line[0]);
        div.append(el("b", {}, line[1]));
      } else {
        div.textContent = line;
      }
      return div;
    }));
    tip.hidden = false;
    const pad = 12;
    const box = tip.getBoundingClientRect();
    let x = event.clientX + pad;
    let y = event.clientY + pad;
    if (x + box.width > window.innerWidth - 4) x = event.clientX - box.width - pad;
    if (y + box.height > window.innerHeight - 4) y = event.clientY - box.height - pad;
    tip.style.left = `${Math.max(4, x)}px`;
    tip.style.top = `${Math.max(4, y)}px`;
  }
  function hideTip() { tip.hidden = true; }

  // ---------- Autocomplete (GET /autocomplete) ----------

  const textInput = $("text");
  const suggestList = $("suggestions");
  let suggestTimer = null;
  let activeSuggestion = -1;

  function closeSuggestions() {
    // Closing or editing invalidates both a delayed request and its pending debounce.
    latest.suggest++;
    clearTimeout(suggestTimer);
    suggestList.hidden = true;
    suggestList.replaceChildren();
    textInput.setAttribute("aria-expanded", "false");
    activeSuggestion = -1;
  }

  function highlightSuggestion(index) {
    const items = [...suggestList.querySelectorAll("li[role=option]")];
    // Wrap around when the user moves past the first or last suggestion.
    activeSuggestion = items.length ? (index + items.length) % items.length : -1;
    items.forEach((li, i) => li.setAttribute("aria-selected", String(i === activeSuggestion)));
    if (activeSuggestion >= 0) items[activeSuggestion].scrollIntoView({ block: "nearest" });
  }

  // Request title suggestions for the current prefix and ignore late responses or lost focus.
  async function updateSuggestions() {
    const prefix = textInput.value.trim();
    const id = ++latest.suggest;
    if (prefix.length < 3) { closeSuggestions(); return; }   // the service starts at 3 characters
    const answer = await api(`/autocomplete?q=${encodeURIComponent(prefix)}`);
    if (id !== latest.suggest || document.activeElement !== textInput || textInput.value.trim() !== prefix) return;
    const items = [];
    if (!answer.ok) {
      items.push(el("li", { class: "none" }, `Autocomplete failed: ${answer.error}`));
    } else {
      for (const title of answer.data.suggestions) {
        const li = el("li", { role: "option", "aria-selected": "false" }, title);
        li.addEventListener("mousedown", (event) => { event.preventDefault(); chooseSuggestion(title); });
        items.push(li);
      }
      if (!items.length) items.push(el("li", { class: "none" }, "No matching titles"));
    }
    for (const w of (answer.ok ? answer.data.warnings : answer.warnings) || []) items.push(el("li", { class: "none" }, w));
    suggestList.replaceChildren(...items);
    suggestList.hidden = false;
    textInput.setAttribute("aria-expanded", "true");
    activeSuggestion = -1;
  }

  function chooseSuggestion(title) {
    textInput.value = title;
    closeSuggestions();
  }

  // Debounce input so rapid typing makes one request after a brief pause.
  textInput.addEventListener("input", () => {
    closeSuggestions();
    suggestTimer = setTimeout(updateSuggestions, 200);
  });
  textInput.addEventListener("keydown", (event) => {
    if (event.key === "Escape") { closeSuggestions(); return; }
    if (suggestList.hidden) return;
    if (event.key === "ArrowDown") { event.preventDefault(); highlightSuggestion(activeSuggestion + 1); }
    else if (event.key === "ArrowUp") { event.preventDefault(); highlightSuggestion(activeSuggestion - 1); }
    else if (event.key === "Enter" && activeSuggestion >= 0) {
      event.preventDefault();
      chooseSuggestion(suggestList.querySelectorAll("li[role=option]")[activeSuggestion].textContent);
    } else if (event.key === "Enter") { closeSuggestions(); }
  });
  textInput.addEventListener("blur", closeSuggestions);

  // ---------- Search (POST /search) ----------

  function clearResults() {
    lastResults = [];
    $("results").replaceChildren();
    showWarnings("warnings-search", []);
    drawResultMarks();
  }

  // Submit the raw tuple and controls to ranked retrieval, while loading both analytic views independently.
  async function runSearch() {
    // Every submit invalidates older search replies, including submits that clear the search.
    const id = ++latest.search;
    closeSuggestions();
    clearResults();
    const tuple = queryTuple();
    const filters = analyticsFilters(tuple);
    loadAnalytics(filters);
    if (!tuple.text && !tuple.time && !tuple.place) {
      setStatus("results-status", "Enter a text, a time or a place to search.");
      return;
    }
    // Copy the query fields and add the selected variant and result limit.
    const body = { ...tuple, variant: $("variant").value, limit: Math.min(100, Math.max(1, Number($("limit").value) || 10)) };
    if ($("reference_date").value) body.reference_date = $("reference_date").value;
    setStatus("results-status", "Searching…");
    const answer = await api("/search", body);
    if (id !== latest.search) return;
    if (!answer.ok) {
      showWarnings("warnings-search", answer.warnings);
      setStatus("results-status", answer.error, true);
      return;
    }
    const { total, results, warnings } = answer.data;
    lastResults = results;
    showWarnings("warnings-search", warnings);
    const located = results.filter((r) => r.geopoint).length;
    setStatus("results-status", results.length
      ? `${total} candidate articles, showing the top ${results.length} (variant ${body.variant}). ${located} of them have a location on the map.`
      : `No results for variant ${body.variant}.`);
    // Replace the result list with one row for each returned article.
    $("results").replaceChildren(...results.map(renderResult));
    drawResultMarks();
  }

  // Build a plain-text article row from one API result, preserving Reuters ID, score and optional point.
  function renderResult(result) {
    const li = el("li");
    li.append(el("div", { class: "title" }, result.title || "(no title)"));
    const place = result.geopoint
      ? `${result.geopoint.lat.toFixed(2)}, ${result.geopoint.lon.toFixed(2)}`
      : "no location";
    li.append(el("div", { class: "meta" },
      `${formatDate(result.date)} · id ${result.id} · score ${result.score.toFixed(3)} · ${place}`));
    if (result.snippet) li.append(el("div", { class: "snippet" }, result.snippet));
    return li;
  }

  // ---------- Map (POST /georeferences) ----------

  // Equirectangular projection: longitude shifts to x in [0, 360]; north is at the top of SVG y.
  const project = (point) => [point.lon + 180, 90 - point.lat];

  function drawBaseMap() {
    $("land").setAttribute("d", window.WORLD_LAND_PATH || "");
    const grid = $("graticule");
    for (let lon = -150; lon <= 150; lon += 30) grid.append(svgEl("line", { x1: lon + 180, x2: lon + 180, y1: 0, y2: 180 }));
    for (let lat = -60; lat <= 60; lat += 30) grid.append(svgEl("line", { x1: 0, x2: 360, y1: 90 - lat, y2: 90 - lat }));
  }

  // Request all matching parent-document place counts, independent of the limited search results.
  async function loadMap(filters) {
    const id = ++latest.map;
    showWarnings("warnings-map", []);
    drawPlaces([]);
    setStatus("map-status", "Loading places…");
    const answer = await api("/georeferences", filters);
    if (id !== latest.map) return;
    if (!answer.ok) {
      showWarnings("warnings-map", answer.warnings);
      setStatus("map-status", answer.error, true);
      drawPlaces([]);
      return;
    }
    showWarnings("warnings-map", answer.data.warnings);
    const places = answer.data.places;
    setStatus("map-status", places.length
      ? `${describeScope(filters)}. Counts are articles mentioning each name.`
      : `${describeScope(filters)}: no places found.`);
    drawPlaces(places);
  }

  // Render the top-place table and combine coincident coordinates visually without merging their counts.
  function drawPlaces(places) {
    const layer = $("map-places");
    const labels = $("map-labels");
    layer.replaceChildren();
    labels.replaceChildren();
    const rows = places.map((place, i) => {
      const tr = el("tr");
      tr.append(el("td", { class: "num" }, String(i + 1)), el("td", {}, place.name), el("td", { class: "num" }, place.count.toLocaleString("en")));
      return tr;
    });
    $("places-table").replaceChildren(...rows);
    if (!places.length) return;

    // Names such as "U.S." and "United States" can share one point: draw one mark for them.
    const groups = new Map();
    places.forEach((place, i) => {
      // Group places that have the same rounded coordinates.
      const key = `${place.location.lat.toFixed(4)},${place.location.lon.toFixed(4)}`;
      if (!groups.has(key)) groups.set(key, { location: place.location, members: [] });
      groups.get(key).members.push({ ...place, row: rows[i] });
    });
    // Find the largest count to scale the marker sizes.
    const maxCount = Math.max(...places.map((p) => p.count), 1);
    // Sort marker groups from largest count to smallest.
    const ordered = [...groups.values()]
      .map((g) => ({ ...g, top: Math.max(...g.members.map((m) => m.count)) }))
      .sort((a, b) => b.top - a.top);
    const placedLabels = [];

    ordered.forEach((group, rank) => {
      const [x, y] = project(group.location);
      // Square-root scaling makes marker area roughly proportional to frequency, with a visible minimum radius.
      const r = 1.6 + 6.5 * Math.sqrt(group.top / maxCount);
      const mark = svgEl("circle", { cx: x, cy: y, r, class: "place-mark", tabindex: "0" });
      const lines = group.members.flatMap((m) => [[`${m.name}: `, `${m.count.toLocaleString("en")} articles`]]);
      lines.push(`${group.location.lat.toFixed(2)}, ${group.location.lon.toFixed(2)}`);
      const on = (event) => {
        mark.classList.add("active");
        group.members.forEach((m) => m.row.style.background = "var(--grid)");
        showTip(event, lines);
      };
      const off = () => {
        mark.classList.remove("active");
        group.members.forEach((m) => m.row.style.background = "");
        hideTip();
      };
      mark.addEventListener("mousemove", on);
      mark.addEventListener("mouseleave", off);
      group.members.forEach((m) => {
        m.row.addEventListener("mouseenter", () => mark.classList.add("active"));
        m.row.addEventListener("mouseleave", () => mark.classList.remove("active"));
      });
      layer.append(mark);
      // Label the largest marks unless the label would overlap another; the table lists all ten.
      if (rank < 6) {
        const right = x < 300;
        const label = svgEl("text", { x: right ? x + r + 1 : x - r - 1, y: y + 2, class: "place-label", "text-anchor": right ? "start" : "end" });
        label.textContent = group.members.map((m) => m.name).join(", ");
        labels.append(label);
        const box = label.getBBox();
        const hit = placedLabels.some((b) => box.x < b.x + b.width && b.x < box.x + box.width
          && box.y < b.y + b.height && b.y < box.y + box.height);
        if (hit) label.remove(); else placedLabels.push(box);
      }
    });
  }

  // Overlay article representative points separately from the nested georeference count markers.
  function drawResultMarks() {
    const layer = $("map-results");
    layer.replaceChildren();
    lastResults.forEach((result, i) => {
      if (!result.geopoint) return;
      const [x, y] = project(result.geopoint);
      const mark = svgEl("circle", { cx: x, cy: y, r: 1.3, class: "result-mark" });
      mark.addEventListener("mousemove", (event) => showTip(event, [
        `#${i + 1} ${result.title || "(no title)"}`, formatDate(result.date),
      ]));
      mark.addEventListener("mouseleave", hideTip);
      layer.append(mark);
    });
  }

  // ---------- Timeline (POST /timeline) ----------

  // Store the returned daily buckets for drawing/resizing; the backend supplies missing zero days.
  async function loadTimeline(filters) {
    const id = ++latest.timeline;
    // Clear both representations before loading so a failed request cannot keep old table rows.
    lastBuckets = [];
    $("timeline-table").replaceChildren();
    showWarnings("warnings-timeline", []);
    drawTimeline();
    setStatus("timeline-status", "Loading daily counts…");
    const answer = await api("/timeline", filters);
    if (id !== latest.timeline) return;
    if (!answer.ok) {
      showWarnings("warnings-timeline", answer.warnings);
      setStatus("timeline-status", answer.error, true);
      return;
    }
    showWarnings("warnings-timeline", answer.data.warnings);
    lastBuckets = answer.data.buckets;
    // Add all daily counts to get the total number of articles.
    const total = lastBuckets.reduce((sum, b) => sum + b.count, 0);
    if (!lastBuckets.length || total === 0) {
      setStatus("timeline-status", `${describeScope(filters)}: no articles.`);
    } else {
      // Find the day with the most articles.
      const peak = lastBuckets.reduce((best, b) => (b.count > best.count ? b : best));
      setStatus("timeline-status",
        `${describeScope(filters)}. ${total.toLocaleString("en")} article${total === 1 ? "" : "s"} from ${formatDate(lastBuckets[0].date)} to ` +
        `${formatDate(lastBuckets[lastBuckets.length - 1].date)}; busiest day ${formatDate(peak.date)} (${peak.count.toLocaleString("en")}).`);
    }
    $("timeline-table").replaceChildren(...lastBuckets.map((b) => {
      const tr = el("tr");
      tr.append(el("td", {}, `${weekday(b.date)} ${formatDate(b.date)}`), el("td", { class: "num" }, b.count.toLocaleString("en")));
      return tr;
    }));
    drawTimeline();
  }

  // Select readable axis spacing using powers of ten and 1/2/5 steps.
  function niceStep(raw) {
    const power = 10 ** Math.floor(Math.log10(raw));
    const scaled = raw / power;
    return (scaled <= 1 ? 1 : scaled <= 2 ? 2 : scaled <= 5 ? 5 : 10) * power;
  }

  // Draw the date histogram as SVG bars, translating article counts into pixel heights.
  function drawTimeline() {
    const box = $("timeline");
    box.replaceChildren();
    const buckets = lastBuckets;
    if (!buckets.length) return;
    const width = box.clientWidth;
    if (width <= 54) return;
    const height = 220;
    const m = { left: 44, right: 10, top: 10, bottom: 26 };
    const plotW = width - m.left - m.right;
    const plotH = height - m.top - m.bottom;
    const maxCount = Math.max(...buckets.map((b) => b.count));
    const step = niceStep(Math.max(1, maxCount) / 4);
    // Round the top of the chart up to a readable axis value.
    const yMax = Math.max(step, Math.ceil(maxCount / step) * step);
    // Give each daily bucket the same width on the chart.
    const band = plotW / buckets.length;
    const barW = Math.max(1, band > 3 ? band - 1 : band);
    // Convert a document count to its vertical position on the chart.
    const y = (count) => m.top + plotH - (count / yMax) * plotH;

    const svg = svgEl("svg", { width, height, role: "img", "aria-label": "Daily article counts" });
    const axis = svgEl("g", { class: "axis" });
    for (let v = 0; v <= yMax; v += step) {
      svg.append(svgEl("line", { x1: m.left, x2: width - m.right, y1: y(v), y2: y(v), class: v ? "gridline" : "baseline" }));
      const t = svgEl("text", { x: m.left - 6, y: y(v) + 4, "text-anchor": "end" });
      t.textContent = v.toLocaleString("en");
      axis.append(t);
    }
    // Month starts, plus the first day when it is not too close to the first month start.
    const ticks = buckets.map((b, i) => [b, i]).filter(([b, i]) => b.date.endsWith("-01"));
    if (buckets[0] && !buckets[0].date.endsWith("-01") && (!ticks.length || ticks[0][1] * band > 70)) ticks.unshift([buckets[0], 0]);
    let lastTickX = -Infinity;
    ticks.forEach(([b, i], k) => {
      const x = m.left + i * band;
      if (x - lastTickX < 54 || x + 26 > width) return;
      lastTickX = x;
      const [yy, mm, dd] = b.date.split("-").map(Number);
      const t = svgEl("text", { x, y: height - 8 });
      const name = dd === 1 ? MONTHS[mm - 1] : `${dd} ${MONTHS[mm - 1]}`;
      t.textContent = k === 0 || mm === 1 ? `${name} ${yy}` : name;
      axis.append(t);
    });
    svg.append(axis);

    const bars = buckets.map((b, i) => {
      const top = y(b.count);
      const bar = svgEl("rect", { x: m.left + i * band, y: top, width: barW, height: m.top + plotH - top, class: "bar" });
      svg.append(bar);
      return bar;
    });

    // One hit area for the whole plot: hover anywhere above a day to read it.
    const hit = svgEl("rect", { x: m.left, y: m.top, width: plotW, height: plotH, fill: "transparent" });
    let active = -1;
    hit.addEventListener("mousemove", (event) => {
      // Convert the mouse position to a valid daily bucket index.
      const i = Math.min(buckets.length - 1, Math.max(0, Math.floor((event.offsetX - m.left) / band)));
      if (i !== active) {
        if (active >= 0) bars[active].classList.remove("active");
        bars[i].classList.add("active");
        active = i;
      }
      const b = buckets[i];
      showTip(event, [`${weekday(b.date)} ${formatDate(b.date)}`, ["", `${b.count.toLocaleString("en")} articles`]]);
    });
    hit.addEventListener("mouseleave", () => {
      if (active >= 0) bars[active].classList.remove("active");
      active = -1;
      hideTip();
    });
    svg.append(hit);
    box.append(svg);
  }

  let resizeTimer = null;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(drawTimeline, 150);
  });

  // ---------- Wiring ----------

  function loadAnalytics(filters) {
    loadMap(filters);
    loadTimeline(filters);
  }

  $("search-form").addEventListener("submit", (event) => { event.preventDefault(); runSearch(); });
  $("variant").addEventListener("change", () => {
    // A variant selection ends the previous search. The Search button applies the new selection.
    latest.search++;
    clearResults();
    setStatus("results-status", "Variant changed. Press Search to apply.");
  });
  // Invalidating this request counter prevents a delayed response from restoring a cleared result list.
  $("clear").addEventListener("click", () => {
    latest.search++;
    for (const id of ["text", "time", "place", "reference_date"]) $(id).value = "";
    closeSuggestions();
    clearResults();
    setStatus("results-status", "Enter a query and press Search.");
    loadAnalytics({});
  });
  document.querySelectorAll(".examples button").forEach((button) => {
    button.addEventListener("click", () => {
      // Split the handout example into its three query fields.
      const [text, time, place] = button.dataset.q.split("|");
      $("text").value = text;
      $("time").value = time;
      $("place").value = place;
      runSearch();
    });
  });

  async function start() {
    if (MOCK) {
      for (const src of ["mock_data.js", "mock.js"]) {
        await new Promise((resolve, reject) => {
          const script = el("script", { src });
          script.onload = resolve;
          script.onerror = reject;
          document.head.append(script);
        });
      }
      $("mock-banner").hidden = false;
    }
    drawBaseMap();
    loadAnalytics({});
  }

  start();
})();
