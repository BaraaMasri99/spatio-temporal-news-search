// Port of geocode_query_place in src/extraction/geocoder.py, and of the analytics place filter.
// The rules come from data/places/core.json. Names are in small files, loaded only when needed.
const wordChar = String.raw`[\p{L}\p{N}_]`;

export function normalizeName(name) {
  name = name.replaceAll("\u2019", "'").normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replaceAll("ß", "ss").trim();
  name = name.replace(/'s?$/, "").replaceAll(".", "").replace(new RegExp(`[^\\p{L}\\p{N}_]+`, "gu"), " ").trim();
  return name.replace(/^the /, "");
}

export class Places {
  // loadJson(path) returns a parsed file from the data folder.
  constructor(core, loadJson) {
    Object.assign(this, core);
    this.loadJson = loadJson;
    this.shards = new Map();
    this.generic = new Set(core.generic);
  }

  // [score, place] pairs, in the same order as the Python lists.
  async candidates(key) {
    if (!key) return [];
    const shard = this.shardOf(key);
    if (!this.shardNames.includes(shard)) return [];
    if (!this.shards.has(shard)) {
      const loading = this.loadJson(`places/${shard}.json`);
      this.shards.set(shard, loading);
      loading.catch(() => this.shards.delete(shard));
    }
    const file = await this.shards.get(shard);
    return (Object.hasOwn(file, key) ? file[key] : []).map(([id, lat, lon, kind, country, admin, score, main]) =>
      ({ id, lat, lon, kind, country, admin, score, main: main === 1 }));
  }
  shardOf(key) {
    return [...key.padEnd(2, "_").slice(0, 2)].map((ch) => (/[a-z0-9]/.test(ch) ? ch : "_")).join("");
  }

  label(place) {
    if (place.country === "DE") return this.eastGermany.includes(place.admin) ? "east germany" : "west germany";
    return this.labels1987[place.country] || this.countries[place.country]?.label || null;
  }
  result(place) { return { lat: place.lat, lon: place.lon, country: this.label(place) }; }

  fixed(key) {
    if (Object.hasOwn(this.regionsFixed, key)) { const [lat, lon] = this.regionsFixed[key]; return [{ lat, lon, country: null }, []]; }
    if (Object.hasOwn(this.fixedPlaces, key)) { const [lat, lon, country] = this.fixedPlaces[key]; return [{ lat, lon, country }, []]; }
    const target = this.aliasTarget(key);
    if (target === null) return null;
    if (Object.hasOwn(this.historical, target)) { const [lat, lon, country, codes] = this.historical[target]; return [{ lat, lon, country }, codes]; }
    const place = typeof target === "number" ? this.aliasPlaces[target]
      : target.includes(".") ? this.regions[target] : { ...this.countries[target], country: target, admin: "" };
    return [this.result(place), [place.country, place.admin].filter(Boolean)];
  }
  aliasTarget(key) {
    if (Object.hasOwn(this.aliases, key)) return this.aliases[key];
    return Object.hasOwn(this.historical, key) ? key : null;
  }
  stateAbbreviation(name) {
    const key = normalizeName(name);
    return name.includes(".") && Object.hasOwn(this.states, key) ? `US.${this.states[key]}` : null;
  }

  async evidence(name) {
    const state = this.stateAbbreviation(name);
    if (state) return ["US", state];
    const key = normalizeName(name), fixed = this.fixed(key);
    if (fixed) return fixed[1];
    const ranked = (await this.candidates(key)).sort((a, b) => b.score - a.score);
    if (!ranked.length || ranked[0].score < 5 || !ranked[0].country) return [];
    const best = ranked[0];
    if (ranked.slice(1).some((p) => best.score - p.score < 1 && p.country !== best.country)) return [];
    return [best.country, best.admin].filter(Boolean);
  }
  async regionCode(name) {
    const key = normalizeName(name);
    if (Object.hasOwn(this.states, key)) return `US.${this.states[key]}`;
    const alias = Object.hasOwn(this.aliases, key) ? this.aliases[key] : null;
    if (typeof alias === "string" && !Object.hasOwn(this.historical, alias)) return alias;
    const ranked = (await this.candidates(key)).filter((p) => p.kind === "country" || p.kind === "region");
    if (!ranked.length) return null;
    const place = ranked.reduce((a, b) => (b.score > a.score ? b : a));
    return place.kind === "country" ? place.country : place.admin;
  }
  // The code of ", Texas" after the name, and whether it is a state abbreviation.
  async qualifier(name, text) {
    if (!text || !new RegExp(`^${wordChar}`, "u").test(name)) return [null, false];
    const rest = text.slice(name.length);
    const match = /^,\s+((?:[A-Z][\p{L}\p{N}_.'-]*[^\S\n]?){1,3})/u.exec(rest);
    if (!match) return [null, false];
    const words = match[1].trim().split(/\s+/);
    for (let count = words.length; count > 0; count--) {
      const part = words.slice(0, count).join(" "), code = await this.regionCode(part);
      if (code) return [code, Object.hasOwn(this.states, normalizeName(part))];
    }
    return [null, false];
  }

  async geocode(name, text = "", others = []) {
    const key = normalizeName(name), state = this.stateAbbreviation(name);
    if (state) return this.result(this.regions[state]);
    if (!key || this.generic.has(key) || /^\p{Nd}+$/u.test(key)) return null;
    const candidates = await this.candidates(key);
    const isCountry = candidates.some((p) => p.score === 10);
    let [within, certain] = isCountry || Object.hasOwn(this.regionsFixed, key) ? [null, false] : await this.qualifier(name, text);
    const relevant = new Set(candidates.flatMap((p) => [p.country, p.admin]));
    if (!relevant.has(within)) {
      if (certain && candidates.length) return null;
      within = null;
    }
    if (within === null) {
      const fixed = this.fixed(key);
      if (fixed) return fixed[0];
    }
    if ([...key].length <= 3 && name === name.toUpperCase() && name !== name.toLowerCase()) return null;
    const evidence = new Set();
    for (const other of others) {
      if (normalizeName(other) !== key) for (const code of await this.evidence(other)) if (relevant.has(code)) evidence.add(code);
    }
    let best = null;
    for (const p of candidates) {
      const inside = within !== null && (within === p.country || within === p.admin) && p.kind !== "country" && this.regions[within]?.id !== p.id;
      const local = p.main && evidence.has(p.admin);
      let score = p.score + (inside ? 20 : 0) + (local ? 1 : 0);
      if (evidence.has(p.country)) score += p.country === "US" ? 0.2 : 0.5;
      if (!best || score > best[0] || (score === best[0] && p.id < best[1].id)) best = [score, p];
    }
    return best ? this.result(best[1]) : null;
  }
  async geocodeQuery(place) {
    place = place.trim().split(/\s+/).join(" ");
    const comma = place.indexOf(",");
    let qualifier = comma < 0 ? "" : place.slice(comma + 1).trim();
    const name = comma < 0 ? place : place.slice(0, comma);
    if (!qualifier) return this.geocode(name);
    qualifier = qualifier[0].toUpperCase() + qualifier.slice(1);
    return this.geocode(name.trim(), `${name.trim()}, ${qualifier}`, [qualifier]);
  }

  // Port of _place_metadata in src/analytics/_filters.py: ["country" | "point", label] or null.
  async filterMode(name, point) {
    const key = normalizeName(name.split(",", 1)[0]), fixed = this.fixed(key);
    if (fixed && fixed[0].lat === point.lat && fixed[0].lon === point.lon) {
      const target = this.aliasTarget(key) ?? key, country = fixed[0].country;
      const isCountry = Object.hasOwn(this.historical, target) || (country && Object.hasOwn(this.countries, target));
      return [isCountry ? "country" : "point", country];
    }
    const matches = new Map();
    for (const p of await this.candidates(key)) {
      if (p.lat === point.lat && p.lon === point.lon) {
        const match = [p.kind === "country" ? "country" : "point", this.label(p)];
        matches.set(JSON.stringify(match), match);
      }
    }
    return matches.size === 1 ? [...matches.values()][0] : null;
  }
}
