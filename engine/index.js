// Port of src/retrieval and src/analytics. It has no page code, so another part
// (for example an LLM that answers from the articles) can use it too.
import { titleTerms, contentTerms, tokenize } from "./text.js";
import { normalizeQueryTime, fromIso } from "./time.js";
import { Places } from "./places.js";

const WEIGHTS = { bm25: 0.3, semantic: 0.3, temporal: 0.2, spatial: 0.2 };
const TEMPORAL_SCALE = 7, SPATIAL_SCALE = 500, EARTH_RADIUS_KM = 6371.0088;
const CANDIDATES = 500, DIMENSION = 384, POINT_STEP = 360 / 2 ** 32;
const K1 = 1.2, B = 0.75;
const FIRST_DAY = "1987-02-26", LAST_DAY = "1987-10-20";

export class QueryError extends Error {
  constructor(message, warnings) { super(message); this.warnings = warnings; }
}

function unpack(buffer) {
  const size = new DataView(buffer).getUint32(0, true);
  const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, size)));
  let offset = 4 + size;
  const blobs = header.blobs.map((length) => { const blob = new Uint8Array(buffer, offset, length); offset += length; return blob; });
  return [header, blobs];
}
function readVarints(bytes, each) {
  let value = 0, shift = 0;
  for (const byte of bytes) {
    value += (byte & 127) * 2 ** shift;
    if (byte & 128) shift += 7; else { each(value); value = 0; shift = 0; }
  }
}

class Field {
  constructor(info, [sizes, postings, lengths]) {
    this.postings = postings;
    this.lengths = new Uint16Array(lengths.slice().buffer);
    this.docCount = info.docCount;
    this.average = info.average;
    this.terms = new Map();
    let i = 0, start = 0;
    readVarints(sizes, (size) => { this.terms.set(info.terms[i], [start, size, info.counts[i]]); start += size; i++; });
  }
  each(term, use) {
    const entry = this.terms.get(term);
    if (!entry) return;
    let doc = 0, isDoc = true;
    readVarints(this.postings.subarray(entry[0], entry[0] + entry[1]), (n) => {
      if (isDoc) doc += n; else use(doc, n);
      isDoc = !isDoc;
    });
  }
  // Same formula as Elasticsearch, without its constant factor, which normalization removes anyway.
  score(terms, total) {
    const scores = new Float64Array(total);
    for (const term of terms) {
      const df = this.terms.get(term)?.[2];
      if (!df) continue;
      const idf = Math.log(1 + (this.docCount - df + 0.5) / (df + 0.5));
      this.each(term, (doc, tf) => { scores[doc] += idf * tf / (tf + K1 * (1 - B + B * this.lengths[doc] / this.average)); });
    }
    return scores;
  }
}

export class Engine {
  // load.binary(path), load.json(path) read the data folder. embed(text) returns the query vector.
  constructor(load, embed) { this.load = load; this.embed = embed; }

  async open() {
    const [docs, terms, core] = await Promise.all([
      this.load.binary("docs.bin.gz"), this.load.binary("terms.bin.gz"), this.load.json("places/core.json")]);
    Object.assign(this, unpack(docs)[0]);
    this.total = this.ids.length;
    this.days = Int32Array.from(this.dates, (d) => fromIso(d));
    const [info, blobs] = unpack(terms);
    this.title = new Field(info.title, blobs.slice(0, 3));
    this.content = new Field(info.content, blobs.slice(3, 6));
    this.gazetteer = new Places(core, this.load.json);
  }
  // The vectors are only needed for variants B and D, so they load separately.
  openVectors() {
    this.vectorsReady ??= this.load.binary("vectors.bin").then((buffer) => {
      this.vectors = new Int8Array(buffer);
      this.norms = new Float64Array(this.total);
      for (let doc = 0; doc < this.total; doc++) {
        let sum = 0;
        for (let i = doc * DIMENSION, end = i + DIMENSION; i < end; i++) sum += this.vectors[i] ** 2;
        this.norms[doc] = Math.sqrt(sum);
      }
    }).catch((err) => { this.vectorsReady = null; throw err; });
    return this.vectorsReady;
  }

  async analyze(query) {
    const clean = (value) => (value || "").trim().split(/\s+/).join(" ");
    const result = { text: clean(query.text), time: clean(query.time), place: clean(query.place), range: null, location: null, warnings: [] };
    if (result.time) {
      result.range = normalizeQueryTime(result.time, query.reference_date);
      if (!result.range) result.warnings.push(`Unresolved time: ${result.time}`);
    }
    if (result.place) {
      const found = await this.gazetteer.geocodeQuery(result.place);
      if (found) result.location = { lat: found.lat, lon: found.lon };
      else result.warnings.push(`Unresolved place: ${result.place}`);
    }
    return result;
  }

  // ---------- search ----------

  signals(query, variant) {
    const signals = [];
    if (query.text) { signals.push("bm25"); if ("BD".includes(variant)) signals.push("semantic"); }
    if ("CD".includes(variant)) { if (query.range) signals.push("temporal"); if (query.location) signals.push("spatial"); }
    return signals;
  }
  lexicalScores(text) {
    const title = this.title.score(titleTerms(text), this.total), content = this.content.score(contentTerms(text), this.total);
    return title.map((score, doc) => Math.max(3 * score, content[doc]));
  }
  async semanticScores(text) {
    const [vector] = await Promise.all([this.embed(text), this.openVectors()]);
    const norm = Math.hypot(...vector);
    const scores = new Float64Array(this.total);
    for (let doc = 0; doc < this.total; doc++) {
      if (!this.norms[doc]) continue;
      let dot = 0;
      for (let i = 0, base = doc * DIMENSION; i < DIMENSION; i++) dot += vector[i] * this.vectors[base + i];
      scores[doc] = (Math.max(-1, Math.min(1, dot / (norm * this.norms[doc]))) + 1) / 2;
    }
    return scores;
  }
  distanceDays(doc, range) { return Math.max(0, range.first - this.days[doc], this.days[doc] - range.last); }
  distanceKm(doc, location) {
    const point = this.points[doc];
    if (!point) return Infinity;
    const rad = Math.PI / 180, lat1 = point[0] * rad, lat2 = location.lat * rad;
    const a = Math.sin((lat2 - lat1) / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin((location.lon - point[1]) * rad / 2) ** 2;
    return 2 * EARTH_RADIUS_KM * Math.asin(Math.sqrt(Math.max(0, Math.min(1, a))));
  }
  // The best 500 documents for one signal; ties go to newer articles, then to smaller IDs.
  best(values, sign, usable) {
    const docs = [];
    for (let doc = 0; doc < this.total; doc++) if (usable(doc)) docs.push(doc);
    return docs.sort((a, b) => sign * (values[a] - values[b]) || this.byDate(a, b)).slice(0, CANDIDATES);
  }
  byDate(a, b) {
    return this.dates[a] === this.dates[b] ? this.ids[a] - this.ids[b] : this.dates[a] < this.dates[b] ? 1 : -1;
  }

  async search({ variant = "D", limit = 10, ...raw }) {
    const query = await this.analyze(raw);
    const { warnings } = query;
    if (!this.signals(query, "D").length) throw new QueryError("No usable text, time or place component", warnings);
    const signals = this.signals(query, variant);
    if (!signals.length) {
      warnings.push("AB".includes(variant) ? `Variant ${variant} has no usable text; its permitted signals are unavailable`
        : `Variant ${variant} has no usable query signals`);
      return { total: 0, results: [], warnings };
    }
    const scores = {}, union = new Set();
    const collect = (docs) => docs.forEach((doc) => union.add(doc));
    if (signals.includes("bm25")) {
      scores.bm25 = this.lexicalScores(query.text);
      collect(this.best(scores.bm25, -1, (doc) => scores.bm25[doc] > 0));
    }
    if (signals.includes("semantic")) {
      scores.semantic = await this.semanticScores(query.text);
      collect(this.best(scores.semantic, -1, (doc) => this.norms[doc] > 0));
    }
    const gauss = (distance, scale) => Math.exp(-0.5 * (distance / scale) ** 2);
    if (signals.includes("temporal")) {
      const range = { first: fromIso(query.range.start), last: fromIso(query.range.end) };
      const distance = Float64Array.from(this.ids, (_, doc) => this.distanceDays(doc, range));
      collect(this.best(distance, 1, () => true));
      scores.temporal = distance.map((d) => gauss(d, TEMPORAL_SCALE));
    }
    if (signals.includes("spatial")) {
      const distance = Float64Array.from(this.ids, (_, doc) => this.distanceKm(doc, query.location));
      collect(this.best(distance, 1, (doc) => distance[doc] !== Infinity));
      scores.spatial = distance.map((d) => gauss(d, SPATIAL_SCALE));
    }
    const docs = [...union];
    if (scores.bm25) {
      let low = Infinity, high = -Infinity;
      for (const doc of docs) { low = Math.min(low, scores.bm25[doc]); high = Math.max(high, scores.bm25[doc]); }
      scores.bm25 = scores.bm25.map((s) => (high === low ? (high > 0 ? 1 : 0) : (s - low) / (high - low)));
    }
    const weight = signals.reduce((sum, s) => sum + WEIGHTS[s], 0);
    const final = new Float64Array(this.total);
    for (const doc of docs) {
      final[doc] = signals.length === 1 ? scores[signals[0]][doc] : signals.reduce((sum, s) => sum + WEIGHTS[s] * scores[s][doc], 0) / weight;
    }
    docs.sort((a, b) => final[b] - final[a] || this.byDate(a, b));
    return { total: docs.length, results: docs.slice(0, limit).map((doc) => this.result(doc, final[doc])), warnings };
  }
  result(doc, score) {
    const point = this.points[doc];
    return { id: String(this.ids[doc]), title: this.titles[doc], date: this.dates[doc], snippet: this.snippets[doc], score,
      geopoint: point ? { lat: point[0], lon: point[1] } : null };
  }
  // The full text of one article.
  async article(id) {
    const doc = this.ids.indexOf(Number(id));
    if (doc < 0) return null;
    const [title, dateline, content] = (await this.load.json(`articles/${Math.floor(doc / 100)}.json`))[doc % 100];
    return { id: String(id), title, date: this.dates[doc], dateline, content };
  }

  // ---------- autocomplete ----------

  openTitles() {
    if (this.grams) return;
    this.grams = new Map();                       // word start -> Map(document -> count)
    this.gramLengths = new Uint16Array(this.total);
    let sum = 0, used = 0;
    this.titles.forEach((title, doc) => {
      const words = tokenize(title).map((w) => [...w]).filter((w) => w.length >= 3);
      if (words.length) used++;
      this.gramLengths[doc] = words.length;
      for (const word of words) {
        for (let size = 3; size <= Math.min(15, word.length); size++) {
          const gram = word.slice(0, size).join("");
          if (!this.grams.has(gram)) this.grams.set(gram, new Map());
          const docs = this.grams.get(gram);
          docs.set(doc, (docs.get(doc) || 0) + 1);
          sum++;
        }
      }
    });
    this.gramAverage = sum / used;
    this.gramDocs = used;
  }
  autocomplete(prefix) {
    prefix = prefix.trim();
    if ([...prefix].length < 3) return [];
    this.openTitles();
    const words = tokenize(prefix);
    for (const fuzzy of [false, true]) {
      let scores = null;
      for (const word of words) {
        const grams = fuzzy ? this.similarGrams(word) : this.grams.has(word) ? [[word, 1]] : [];
        const df = Math.max(0, ...grams.map(([gram]) => this.grams.get(gram).size));
        const idf = Math.log(1 + (this.gramDocs - df + 0.5) / (df + 0.5)), found = new Map();
        for (const [gram, boost] of grams) {
          for (const [doc, tf] of this.grams.get(gram)) {
            if (scores && !scores.has(doc)) continue;
            const score = boost * idf * tf / (tf + K1 * (1 - B + B * this.gramLengths[doc] / this.gramAverage));
            found.set(doc, (found.get(doc) ?? scores?.get(doc) ?? 0) + score);
          }
        }
        scores = found;
      }
      const best = new Map();
      for (const [doc, score] of scores || []) {
        const title = this.titles[doc];
        if (title.trim() && !(best.get(title) >= score)) best.set(title, score);
      }
      if (best.size) {
        return [...best].map(([title, score]) => [title, Math.fround(score)])
          .sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1)).slice(0, 10).map(([title]) => title);
      }
    }
    return [];
  }
  // Word starts with one or two typing mistakes; the first letter must be right.
  similarGrams(word) {
    const letters = [...word], allowed = letters.length < 3 ? 0 : letters.length <= 5 ? 1 : 2, found = [];
    for (const gram of this.grams.keys()) {
      if (gram[0] !== word[0] || Math.abs(gram.length - word.length) > allowed) continue;
      const other = [...gram], distance = editDistance(letters, other);
      if (distance <= allowed) found.push([gram, 1 - distance / Math.min(letters.length, other.length)]);
    }
    return found.sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1)).slice(0, 50);
  }

  // ---------- map and timeline ----------

  // The articles that match every usable filter.
  async filter(raw) {
    const query = await this.analyze(raw), { warnings } = query, filters = [];
    if (query.text) {
      const matched = new Set(), use = (doc) => matched.add(doc);
      titleTerms(query.text).forEach((t) => this.title.each(t, use));
      contentTerms(query.text).forEach((t) => this.content.each(t, use));
      filters.push((doc) => matched.has(doc));
    }
    if (query.range) {
      const first = fromIso(query.range.start), last = fromIso(query.range.end);
      filters.push((doc) => this.days[doc] >= first && this.days[doc] <= last);
    }
    if (query.location) {
      const mode = await this.gazetteer.filterMode(query.place, query.location);
      if (!mode || (mode[0] === "country" && !mode[1])) warnings.push(`Unsupported analytics place: ${query.place}`);
      else {
        const { lat, lon } = query.location, near = (a, b) => Math.abs(a - b) <= POINT_STEP * 1.5;
        const same = this.places.map(([, y, x, country]) => (country ?? null) === mode[1] && (mode[0] === "country" || (near(y, lat) && near(x, lon))));
        filters.push((doc) => this.mentions[doc].some((place) => same[place]));
      }
    }
    if (!filters.length && warnings.length) throw new QueryError("No supplied analytics filter could be resolved", warnings);
    const docs = [];
    for (let doc = 0; doc < this.total; doc++) if (filters.every((f) => f(doc))) docs.push(doc);
    return { docs, warnings };
  }
  async georeferences(raw) {
    const { docs, warnings } = await this.filter(raw), names = new Map();
    for (const doc of docs) {
      for (const place of this.mentions[doc]) {
        const [name, lat, lon] = this.places[place];
        if (!names.has(name)) names.set(name, { name, count: 0, last: -1, lat: 0, lon: 0, mentions: 0 });
        const entry = names.get(name);
        if (entry.last !== doc) { entry.count++; entry.last = doc; }
        entry.lat += lat; entry.lon += lon; entry.mentions++;
      }
    }
    const places = [...names.values()].sort((a, b) => b.count - a.count || (a.name < b.name ? -1 : 1)).slice(0, 10)
      .map((e) => ({ name: e.name, count: e.count, location: { lat: e.lat / e.mentions, lon: e.lon / e.mentions } }));
    return { places, warnings };
  }
  async timeline(raw) {
    const { docs, warnings } = await this.filter(raw), first = fromIso(FIRST_DAY), last = fromIso(LAST_DAY);
    const counts = new Array(last - first + 1).fill(0);
    for (const doc of docs) counts[this.days[doc] - first]++;
    return { buckets: counts.map((count, i) => ({ date: new Date((first + i) * 86400000).toISOString().slice(0, 10), count })), warnings };
  }
}

function editDistance(a, b) {
  let before = [], row = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const next = [i];
    for (let j = 1; j <= b.length; j++) {
      next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) next[j] = Math.min(next[j], before[j - 2] + 1);
    }
    [before, row] = [row, next];
  }
  return row[b.length];
}
