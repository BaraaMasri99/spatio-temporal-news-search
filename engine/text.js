// The text analysis that Elasticsearch does with src/indexing/mapping.json, for queries.
const STOP = new Set(("a an and are as at be but by for if in into is it no not of on or such that the their then "
  + "there these they this to was will with").split(" "));

// The "standard" tokenizer: words, with inner marks such as U.S or 12.5 kept together.
const WORD = /[\p{L}\p{N}_](?:[\p{L}\p{N}\p{M}_]|(?<=\p{L}\p{M}*)[.:'\u2019\u00b7](?=\p{L})|(?<=\p{N})[.,;'\u2019](?=\p{N}))*/gu;
export const tokenize = (text) => (text.match(WORD) || []).filter((t) => /[\p{L}\p{N}]/u.test(t)).map((t) => t.toLowerCase());

export function titleTerms(text) {        // the "english" analyzer
  return tokenize(text).map((t) => t.replace(/['\u2019\uff07]s$/, "")).filter((t) => !STOP.has(t)).map(stem);
}
export function contentTerms(text) {      // "content_analyzer"
  return tokenize(text.replace(/<[^>]*>/g, " ")).filter((t) => !STOP.has(t) && [...t].length >= 3).map(stem);
}

// Porter's stemmer, with the two small changes that Lucene's version also has.
const C = "[^aeiou][^aeiouy]*", V = "[aeiouy][aeiou]*";
const M0 = new RegExp(`^(?:${C})?${V}${C}`), M1 = new RegExp(`^(?:${C})?${V}${C}(?:${V})?$`);
const M2 = new RegExp(`^(?:${C})?${V}${C}${V}${C}`), HAS_VOWEL = new RegExp(`^(?:${C})?[aeiouy]`);
const CVC = new RegExp(`^${C}[aeiouy][^aeiouwxy]$`), DOUBLE = /([^aeiouy])\1$/;
const STEP2 = { ational: "ate", tional: "tion", enci: "ence", anci: "ance", izer: "ize", bli: "ble", alli: "al", entli: "ent",
  eli: "e", ousli: "ous", ization: "ize", ation: "ate", ator: "ate", alism: "al", iveness: "ive", fulness: "ful",
  ousness: "ous", aliti: "al", iviti: "ive", biliti: "ble", logi: "log" };
const STEP3 = { icate: "ic", ative: "", alize: "al", iciti: "ic", ical: "ic", ful: "", ness: "" };
const RE2 = /^(.+?)(ational|tional|enci|anci|izer|bli|alli|entli|eli|ousli|ization|ation|ator|alism|iveness|fulness|ousness|aliti|iviti|biliti|logi)$/;
const RE3 = /^(.+?)(icate|ative|alize|iciti|ical|ful|ness)$/;
const RE4 = /^(.+?)(al|ance|ence|er|ic|able|ible|ant|ement|ment|ent|ou|ism|ate|iti|ous|ive|ize)$/;

export function stem(word) {
  if (word.length < 3) return word;
  let w = word, m;
  const y = w[0] === "y";
  if (y) w = "Y" + w.slice(1);
  if (/(ss|i)es$/.test(w)) w = w.slice(0, -2);
  else if (/[^s]s$/.test(w)) w = w.slice(0, -1);
  if ((m = /^(.+?)eed$/.exec(w))) { if (M0.test(m[1])) w = w.slice(0, -1); }
  else if ((m = /^(.+?)(ed|ing)$/.exec(w)) && HAS_VOWEL.test(m[1])) {
    w = m[1];
    if (/(at|bl|iz)$/.test(w)) w += "e";
    else if (DOUBLE.test(w) && !/[lsz]$/.test(w)) w = w.slice(0, -1);
    else if (M1.test(w) && CVC.test(w)) w += "e";
  }
  if ((m = /^(.+?)y$/.exec(w)) && HAS_VOWEL.test(m[1])) w = m[1] + "i";
  if ((m = RE2.exec(w)) && M0.test(m[1])) w = m[1] + STEP2[m[2]];
  if ((m = RE3.exec(w)) && M0.test(m[1])) w = m[1] + STEP3[m[2]];
  if ((m = RE4.exec(w))) { if (M2.test(m[1])) w = m[1]; }
  else if ((m = /^(.+?[st])ion$/.exec(w)) && M2.test(m[1])) w = m[1];
  if ((m = /^(.+?)e$/.exec(w)) && (M2.test(m[1]) || (M1.test(m[1]) && !CVC.test(m[1])))) w = m[1];
  if (/ll$/.test(w) && M2.test(w)) w = w.slice(0, -1);
  return y ? "y" + w.slice(1) : w;
}
