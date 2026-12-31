// Port of src/extraction/temporal.py for the query field only (is_query = True).
// Dates are whole days since 1970-01-01. tools/check_ports.py compares this file with the Python code.
export const DEFAULT_REFERENCE = "1987-10-20";

const MONTH_NAMES = ["january", "february", "march", "april", "may", "june", "july", "august",
  "september", "october", "november", "december"];
const MONTHS = { sept: 9 };
MONTH_NAMES.forEach((name, i) => { MONTHS[name] = i + 1; MONTHS[name.slice(0, 3)] = i + 1; });
const WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const NUMBER_WORDS = "one two three four five six seven eight nine ten eleven twelve".split(" ");
const NUMBERS = Object.fromEntries(NUMBER_WORDS.map((w, i) => [w, i + 1]));
const ORDINALS = { first: 1, "1st": 1, second: 2, "2nd": 2, third: 3, "3rd": 3, fourth: 4, "4th": 4, last: -1, final: -1 };
const SEASONS = { spring: 3, summer: 6, autumn: 9, winter: 12 };

const BLOCKS = {
  MONTH: String.raw`(?:(?:january|february|march|april|may|june|july|august|september|october|november|december)\b|(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b(?:\.(?=_\d))?)`,
  WEEKDAY: `(?:${WEEKDAYS.join("|")})`,
  YEAR: String.raw`(?:19|20)\d\d`,
  DAY: String.raw`(?:3[01]|[12]\d|0?[1-9])`,
  NUM: String.raw`(?:(?<![\d.,])\d{1,2}|${NUMBER_WORDS.join("|")})`,
  ORD: `(?:${Object.keys(ORDINALS).join("|")})`,
  SEASON: `(?:${Object.keys(SEASONS).join("|")})`,
  UNIT: "(?:day|week|month|mth|quarter|qtr|half|year|decade)",
  FISCAL: "(?:(?:fiscal|financial|calendar)_)?",
  NOTQTY: String.raw`(?![\d%]|[.,/-]\d|(?:_|-)?(?:pct|percent|mln|billion|bln|dlrs?|cts?|tonnes?|tons?|lots?|bags|bales|barrels|bpd|shares|stg|yen|marks|francs|points|stores|people|workers)\b)`,
};

function rx(pattern, flags = "gi") {
  for (let i = 0; i < 2; i++) pattern = pattern.replace(/<([A-Z]+)>/g, (_, name) => BLOCKS[name]);
  return new RegExp(pattern.replaceAll("(?P<", "(?<").replaceAll("_", String.raw`[^\S\n]+`), flags);
}

// ---------- calendar helpers ----------

const DAY_MS = 86400000;
const mod = (a, n) => ((a % n) + n) % n;
const parts = (day) => { const d = new Date(day * DAY_MS); return [d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate()]; };
function makeDate(y, m, d) {
  const time = new Date(Date.UTC(y, m - 1, d));
  if (time.getUTCMonth() !== m - 1 || time.getUTCDate() !== d) throw new RangeError("no such date");
  return time.getTime() / DAY_MS;
}
export const toIso = (day) => new Date(day * DAY_MS).toISOString().slice(0, 10);
export const fromIso = (text) => { const [y, m, d] = text.slice(0, 10).split("-").map(Number); return makeDate(y, m, d); };
const weekday = (day) => mod(day + 3, 7);  // Monday is 0; 1970-01-01 was a Thursday
const monthLength = (y, m) => new Date(Date.UTC(y, m, 0)).getUTCDate();

function addMonths(day, months) {
  const [y, m, d] = parts(day);
  const index = y * 12 + m - 1 + months;
  const year = Math.floor(index / 12), month = mod(index, 12) + 1;
  return makeDate(year, month, Math.min(d, monthLength(year, month)));
}
function add(day, count, unit) {
  if (unit === "day" || unit === "week") return day + count * (unit === "week" ? 7 : 1);
  return addMonths(day, count * { month: 1, quarter: 3, half: 6, year: 12, decade: 120 }[unit]);
}
const span = (start, end, unit) => ({ start, end, unit, pos: 0, stop: 0, implicitYear: false });
function period(day, unit) {
  if (unit === "day") return span(day, day, unit);
  const [y, m] = parts(day);
  let start;
  if (unit === "week") start = day - weekday(day);
  else if (unit === "month") start = makeDate(y, m, 1);
  else if (unit === "quarter" || unit === "half") {
    const size = unit === "quarter" ? 3 : 6;
    start = makeDate(y, Math.floor((m - 1) / size) * size + 1, 1);
  } else start = makeDate(unit === "decade" ? Math.floor(y / 10) * 10 : y, 1, 1);
  return span(start, add(start, 1, unit) - 1, unit);
}
function months(year, first, count, unit = "range") {
  const start = makeDate(year, first, 1);
  return span(start, addMonths(start, count) - 1, unit);
}
const unitName = (word) => ({ qtr: "quarter", mth: "month" }[word.toLowerCase()] || word.toLowerCase());
const number = (word) => (word ? NUMBERS[word.toLowerCase()] || parseInt(word, 10) : 1);
const monthNumber = (word) => MONTHS[word.toLowerCase().replace(/\.+$/, "")];

function pickYear(ref, make, direction = "", bias = 0) {
  const refYear = parts(ref)[0];
  let options = [];
  for (const year of [refYear - 1, refYear, refYear + 1]) {
    try { options.push(make(year)); } catch (err) { if (!(err instanceof RangeError)) throw err; }
  }
  if (direction === "this") options = options.filter((s) => parts(s.start)[0] === refYear);
  else if (direction === "next") options = options.filter((s) => s.start > ref).slice(0, 1);
  else if (direction) options = options.filter((s) => s.end < ref).slice(-1);
  if (!options.length) throw new RangeError("no valid year");
  const cost = (s) => Math.abs(s.start - ref - bias + (s.end - ref - bias));
  const best = options.reduce((a, b) => (cost(b) < cost(a) ? b : a));
  return { ...best, implicitYear: true };
}
const relativeYear = (word, ref) => parts(ref)[0] + { last: -1, this: 0, next: 1 }[word.toLowerCase()];

// ---------- base rules ----------

const SKIP = "skip";
const FUTURE_CUE = /\b(?:will|would|scheduled|expect(?:s|ed)?|plans?|planned|due|(?:is|are) to|by|until)\b[^.\n]*$/i;
const BIAS = 90;
const SHARED_YEAR = rx(String.raw`(?:[ ]?[-/][ ]?|_(?:to|and|or|through|until)_)(<MONTH>)(?:_<DAY>)?,?_(<YEAR>)\b`, "iy");
const futureCue = (ctx, pos) => FUTURE_CUE.test(ctx.text.slice(Math.max(0, pos - 60), pos));

function monthDate(ctx, m) {
  const g = m.groups;
  const month = monthNumber(g.month);
  const direction = (g.dir || "").toLowerCase();
  const dayWord = g.day || g.wordday;
  let first = dayWord ? number(dayWord) : null;
  const second = g.day2 ? parseInt(g.day2, 10) : first;
  if (g.wordday && /\bin\s+$/i.test(ctx.text.slice(Math.max(0, m.index - 5), m.index))) return SKIP;
  const make = (year) => {
    if (first === null) return months(year, month, 1, "month");
    const start = makeDate(year, month, first), end = makeDate(year, month, second);
    if (end < start) throw new RangeError("reversed range");
    return span(start, end, start === end ? "day" : "range");
  };
  if (g.year) return make(Number(g.year));
  if (g.rel) return make(relativeYear(g.rel, ctx.ref));
  SHARED_YEAR.lastIndex = m.index + m[0].length;
  const shared = SHARED_YEAR.exec(ctx.text);
  if (shared && !direction) {
    const year = Number(shared[2]);
    return make(month > monthNumber(shared[1]) ? year - 1 : year);
  }
  return pickYear(ctx.ref, make, direction, futureCue(ctx, m.index) ? BIAS : 0);
}
function dayFirst(ctx, m) {
  const g = m.groups;
  if (!g.day0) return monthDate(ctx, m);
  const make = (y) => span(makeDate(y, monthNumber(g.month), Number(g.day0)), makeDate(y, monthNumber(g.month), Number(g.day)), "range");
  return g.year ? make(Number(g.year)) : pickYear(ctx.ref, make);
}
function iso(ctx, m) {
  return m[3] ? period(makeDate(+m[1], +m[2], +m[3]), "day") : months(+m[1], +m[2], 1, "month");
}
function yearRule(ctx, m) {
  const g = m.groups, year = Number(g.year);
  if (g.decade) return year % 10 === 0 ? period(makeDate(year, 1, 1), "decade") : SKIP;
  if (g.year2) {
    let last = Number(g.year2);
    if (last < 100) last += Math.floor(year / 100) * 100 + (last < year % 100 ? 100 : 0);
    if (!(last - year > 0 && last - year <= (g.sep === "/" ? 2 : 20))) return SKIP;
    return months(year, 1, 12 * (last - year + 1));
  }
  return months(year, 1, 12, "year");
}
const relativeDay = (ctx, m) => period(ctx.ref + ({ yesterday: -1, tomorrow: 1 }[m[1].toLowerCase()] || 0), "day");
function weekdayRule(ctx, m) {
  const g = m.groups, name = g.name.toLowerCase();
  let direction = (g.dir || "").toLowerCase(), day;
  const target = name === "weekend" ? 5 : WEEKDAYS.indexOf(name);
  if (g.week) day = period(ctx.ref, "week").start + 7 * { last: -1, this: 0, next: 1 }[g.week.toLowerCase()] + target;
  else {
    if (!direction && futureCue(ctx, m.index)) direction = "this";
    if (["this", "next", "coming"].includes(direction)) day = ctx.ref + (mod(target - weekday(ctx.ref), 7) || (direction === "this" ? 0 : 7));
    else day = ctx.ref - (mod(weekday(ctx.ref) - target, 7) || (direction ? 7 : 0));
  }
  return name === "weekend" ? span(day, day + 1, "range") : period(day, "day");
}
function relativeUnit(ctx, m) {
  const unit = unitName(m.groups.unit);
  const shift = { this: 0, current: 0, next: 1, coming: 1 }[m.groups.dir.toLowerCase()] ?? -1;
  return period(add(period(ctx.ref, unit).start, shift, unit), unit);
}
function rolling(ctx, m) {
  const unit = unitName(m.groups.unit), count = number(m.groups.num);
  return ["next", "coming"].includes(m.groups.dir.toLowerCase())
    ? span(ctx.ref, add(ctx.ref, count, unit), "range") : span(add(ctx.ref, -count, unit), ctx.ref, "range");
}
const ago = (ctx, m) => { const unit = unitName(m.groups.unit); return period(add(ctx.ref, -number(m.groups.num), unit), unit); };
function partOfYear(ctx, m) {
  const g = m.groups, n = ORDINALS[g.ord.toLowerCase()], size = unitName(g.unit) === "quarter" ? 3 : 6;
  if (n * size > 12) return SKIP;
  const make = (year) => months(year, (n - 1) * size + 1, size, size === 3 ? "quarter" : "range");
  if (g.year) return make(Number(g.year));
  if (g.rel) return make(relativeYear(g.rel, ctx.ref));
  return pickYear(ctx.ref, make, "", futureCue(ctx, m.index) ? BIAS : -BIAS);
}
function firstMonths(ctx, m) {
  const count = number(m.groups.num), year = parts(ctx.ref)[0];
  if (count > 12) return SKIP;
  const found = months(year, 1, count);
  return found.end <= ctx.ref + 31 ? found : months(year - 1, 1, count);
}
function monthQuarter(ctx, m) {
  const month = monthNumber(m.groups.month);
  const make = (year) => {
    const end = months(year, month, 1).end, [y, mo] = parts(end);
    return span(addMonths(makeDate(y, mo, 1), -2), end, "quarter");
  };
  return m.groups.year ? make(Number(m.groups.year)) : pickYear(ctx.ref, make);
}
function season(ctx, m) {
  const make = (year) => months(year, SEASONS[m.groups.season.toLowerCase()], 3);
  return m.groups.year ? make(Number(m.groups.year)) : pickYear(ctx.ref, make, m.groups.dir.toLowerCase());
}
const edgeOfTheUnit = (ctx, m) => narrow(m.groups.edge, period(ctx.ref, unitName(m.groups.unit)), ctx.ref);
function yearEnd(ctx, m) {
  const make = (year) => period(makeDate(year, 12, 31), "day"), year = m.groups.before || m.groups.after;
  return year ? make(Number(year)) : pickYear(ctx.ref, make);
}

const EDGE = String.raw`(?:early|earlier|late|later|mid)(?=-|_(?!of_))|(?:mid|end)(?=-|_(?!in_))|(?:middle|beginning|start)(?=_of_)`;
const R = String.raw;
const RULES = [
  [rx(R`\b(?:<WEEKDAY>,?_)?(?:(?P<dir>last|next|this)_)?(?P<month><MONTH>)(?:_(?P<day><DAY>)(?:st|nd|rd|th)?(?:(?:-|/|_(?:to|through|and)_)(?P<day2><DAY>)(?:st|nd|rd|th)?)?<NOTQTY>\b)?(?:,?_(?:of_)?(?P<year><YEAR>)<NOTQTY>\b|_(?:of_)?(?P<rel>last|this|next)_year\b)?`), monthDate],
  [rx(R`\b(?P<month><MONTH>)_(?P<wordday>${NUMBER_WORDS.slice(0, 10).join("|")})\b<NOTQTY>(?:,?_(?P<year><YEAR>)\b)?`), monthDate],
  [rx(R`(?<![\w.,/-])(?:<WEEKDAY>,?_)?(?:(?P<day0><DAY>)(?:-|_to_))?(?P<day><DAY>)(?P<suffix>st|nd|rd|th)?_(?:of_)?(?P<month><MONTH>)(?:,?_(?P<year><YEAR>)<NOTQTY>\b|(?!_\d))`), dayFirst],
  [rx(R`(?<![\w.,/-])(<YEAR>)-(0[1-9]|1[0-2])(?:-(<DAY>))?(?![\w/-])`), iso],
  [rx(R`(?<![\d.,/$])(?<!\d-)\b(?P<fiscal>(?:fiscal|financial|calendar)_(?:year_)?)?(?P<year><YEAR>)(?:(?P<decade>s)\b|(?P<sep>[/-])(?P<year2><YEAR>|\d\d)\b|\b)<NOTQTY>`), yearRule],
  [rx(R`(?<!USA )\b(today|tonight|yesterday|tomorrow)\b`), relativeDay],
  [rx(R`\b(?:(?P<dir>last|this|next|coming)_)?(?P<name><WEEKDAY>|weekend)\b(?:_(?:of_)?(?P<week>last|this|next)_week\b)?`), weekdayRule],
  [rx(R`\b(?P<dir>last|previous|prior|preceding|this|current|next|coming)_<FISCAL>(?P<unit>week|month|quarter|qtr|year|decade)\b`), relativeUnit],
  [rx(R`\b(?P<dir>last|past|previous|preceding|next|coming)_(?P<num><NUM>)_(?P<unit><UNIT>)s?\b`), rolling],
  [rx(R`\b(?P<dir>past)_(?P<num>)(?P<unit>week|month|quarter|year|decade)\b`), rolling],
  [rx(R`\b(?P<num><NUM>)_(?P<unit>day|week|month|year|decade)s?_ago\b`), ago],
  [rx(R`\b(?:an?_)?(?P<num>)(?P<unit>week|month|year|decade)(?:_|-)(?:ago|earlier|before(?=[.,]))\b`), ago],
  [rx(R`\b(?:(?:(?P<rel>last|this|next)_year|(?P<year><YEAR>))(?:'s)?_)?(?P<ord>first|second|third|fourth|1st|2nd|3rd|4th)(?:_|-)(?P<unit>quarter|qtr|half)\b`), partOfYear],
  [rx(R`\bfirst_(?P<num><NUM>)_(?:month|mth)s\b`), firstMonths],
  [rx(R`\b(?P<month><MONTH>)_(?:quarter|qtr)\b(?:_(?:of_)?(?P<year><YEAR>)\b)?`), monthQuarter],
  [rx(R`\b(?P<dir>last|this|next)_(?P<season><SEASON>)\b(?P<year>)`), season],
  [rx(R`\b(?P<season><SEASON>)_(?:of_)?(?P<year><YEAR>)\b`), season],
  [rx(R`\b(?P<edge>${EDGE})_(?:of|in)_the_<FISCAL>(?P<unit>week|month|quarter|year|decade)\b`), edgeOfTheUnit],
  [rx(R`\b(?:(?P<before><YEAR>)_)?year-end\b(?:_(?P<after><YEAR>)\b)?`), yearEnd],
];

// ---------- prefix rules ----------

const ENDED_PREFIX = rx(R`\b(?:the_)?(?:<ORD>_)?<FISCAL>(?:(?P<num><NUM>)_)?(?P<unit><UNIT>)(?P<plural>s)?_(?P<verb>ended|ending|ends|to)_(?:on_)?$`, "i");
const PART_PREFIX = rx(R`\b(?:the_)?(?P<ord><ORD>)(?:_|-)(?:(?P<num><NUM>)_)?(?P<unit><UNIT>)s?_(?P<of>(?:of|in)_)?(?:the_)?$`, "i");
const EDGE_PREFIX = rx(R`\b(?P<edge>${EDGE})(?:-|_(?:(?:of|in)_)?(?:the_)?)$`, "i");

function narrow(word, s, ref) {
  word = word.toLowerCase();
  const edge = { beginning: "early", start: "early", middle: "mid" }[word] || word;
  if (edge === "end") return span(s.end, s.end, "day");
  if ((edge === "earlier" || edge === "later") && s.start <= ref && ref <= s.end) {
    return edge === "earlier" ? span(s.start, ref, "range") : span(ref, s.end, "range");
  }
  const third = { early: 0, earlier: 0, mid: 1, late: 2, later: 2 }[edge], year = parts(s.start)[0];
  if (s.unit === "year") return months(year, third * 4 + 1, 4);
  if (s.unit === "decade") { const [first, count] = [[0, 3], [3, 4], [7, 3]][third]; return months(year + first, 1, count * 12); }
  const size = s.unit === "month" ? 10 : Math.floor((s.end - s.start + 1) / 3);
  const start = s.start + third * size;
  return span(start, third === 2 ? s.end : start + size - 1, "range");
}
function ended(m, s, ref) {
  const g = m.groups, unit = unitName(g.unit);
  if (!["day", "month"].includes(s.unit) || (g.plural && !g.num)) return null;
  if (s.unit === "month" && (unit === "day" || unit === "week")) return null;
  let end = s.end;
  if (g.verb.toLowerCase() === "ending" && unit === "year" && s.implicitYear && ref - end > 31) end = addMonths(end + 1, 12) - 1;
  return span(add(end + 1, -number(g.num), unit), end, "range");
}
function part(m, s) {
  const g = m.groups, original = unitName(g.unit), n = ORDINALS[g.ord.toLowerCase()];
  let unit = original, count = number(g.num), start, end;
  if (!["month", "quarter", "year"].includes(s.unit) || unit === "year" || unit === "decade") return null;
  if (!g.of && unit !== "quarter" && unit !== "half") return null;
  if (unit === "half" && s.unit === "month") { unit = "day"; count = 15; }
  if (n === -1) { start = add(s.end + 1, -count, unit); end = s.end; }
  else {
    start = add(s.start, (n - 1) * count, unit);
    end = add(start, count, unit) - 1;
    if (n === 2 && original === "half") end = s.end;
  }
  if (start < s.start || end > s.end) return null;
  return span(start, end, ["week", "month", "quarter"].includes(unit) && count === 1 ? unit : "range");
}
function extend(ctx, s) {
  for (;;) {
    const offset = Math.max(0, s.pos - 60), before = ctx.text.slice(offset, s.pos);
    let wider = null, match;
    if ((match = ENDED_PREFIX.exec(before))) wider = ended(match, s, ctx.ref);
    if (!wider && (match = PART_PREFIX.exec(before))) wider = part(match, s);
    if (!wider && (match = EDGE_PREFIX.exec(before))) wider = s.unit === "day" ? null : narrow(match.groups.edge, s, ctx.ref);
    if (!wider) return s;
    s = { ...wider, pos: offset + match.index, stop: s.stop };
  }
}

// Returns {start, end} as ISO days, or null when the time cannot be resolved.
export function normalizeQueryTime(text, reference) {
  const yearFirst = rx(R`^(?P<year><YEAR>)_(?P<month><MONTH>)$`, "i").exec(text.trim());
  if (yearFirst) text = `${yearFirst.groups.month} ${yearFirst.groups.year}`;
  const ctx = { text, ref: fromIso(reference || DEFAULT_REFERENCE) };
  const found = [];
  for (const [pattern, rule] of RULES) {
    for (const m of text.matchAll(pattern)) {
      let result;
      try {
        result = rule(ctx, m);
        if (result !== SKIP) result = extend(ctx, { ...result, pos: m.index, stop: m.index + m[0].length });
      } catch (err) {
        if (!(err instanceof RangeError)) throw err;
        result = null;
      }
      if (result === SKIP) continue;
      found.push(result ? [result.pos, result.stop, result] : [m.index, m.index + m[0].length, null]);
    }
  }
  found.sort((a, b) => a[0] - b[0] || b[1] - a[1] || (a[2] === null) - (b[2] === null));
  const spans = [];
  let covered = 0;
  for (const [pos, stop, s] of found) {
    if (pos < covered) continue;
    covered = stop;
    if (!s) return null;
    spans.push(s);
  }
  if (!spans.length) return null;
  return { start: toIso(Math.min(...spans.map((s) => s.start))), end: toIso(Math.max(...spans.map((s) => s.end))) };
}
