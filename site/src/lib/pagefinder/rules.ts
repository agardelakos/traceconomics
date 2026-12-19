// The site's copy of the rule-based page finder, tests/pagefinder/rules.py: the same words, the
// same matches, the same answer to every question. `rules.test.ts` holds the two together,
// comparing them on a saved word list (parity.json), so a change here needs one there.
// Loading the words is not part of it: the site builds its own list (wordlist.mjs).

// ---- what the finder knows (the word list) and what it answers

/** A phrase's words, already in skeleton form and joined by spaces (a leading "=" on a word: match
 *  it exactly), and what a match means: a page, a group, or a setting as "key=value". */
export type PhraseRow = [words: string, target: string];

export interface Lexicon {
  first_year: number;
  this_year: number;
  prices: PhraseRow[];
  products: PhraseRow[];
  inequality: PhraseRow[];
  groups: PhraseRow[];
  settings: PhraseRow[];
  cues: Record<string, PhraseRow[]>;
  glossary: PhraseRow[];
  options: PhraseRow[];
  pages: PhraseRow[];
  topic_pages: PhraseRow[];
  /** Whole searches (menu labels, page titles), as skeleton words joined by spaces. */
  names: Record<string, string>;
  outside: Record<string, PhraseRow[]>;
  calculator_from: string[];
}

/** One of Explore's settings: what it may be, and what it is when the address doesn't say. */
export interface Setting {
  values: string[];
  default: string | string[];
  max?: number;
}

export interface FinderData {
  lexicon: Lexicon;
  explore: Record<string, Setting>;
  calculator_default: string;
}

export type Reason = "topic" | "country" | "period" | "region" | "group" | "not_a_question";

export interface Answer {
  status: "found" | "closest" | "not_available";
  page?: string;
  params?: Record<string, string | string[]>;
  reason?: Reason;
}

/** The word list the site serves for one language (/search/en.json, /search/el.json). */
export interface WordList extends FinderData {
  /** Each page's name in the box. */
  titles: Record<string, string>;
  /** Groups ("Q1"), settings ("m=rch_m") and the two pages that take them ("explore"). */
  labels: Record<string, string>;
}

// ---- the pages the finder can answer with

const EXPLORE = "gr/inflation-by-group/explore/";
const CALCULATOR = "gr/inflation-by-group/calculator/";
const GROUPS = "gr/inflation-by-group/groups/";
const METHOD = "gr/inflation-by-group/method/";
const CONSISTENCY = "gr/official-figures-consistency/";

// ---- the skeleton

// Digraphs mapped before the single letters, so Greeklish spellings meet Greek ones.
const GREEK_PAIRS: [string, string][] = [
  ["ου", "u"],
  ["ει", "i"],
  ["οι", "i"],
  ["υι", "i"],
  ["αι", "e"],
  ["μπ", "b"],
  ["γκ", "g"],
  ["γγ", "ng"],
];
// Greek letters to Latin, one letter at a time.
const GREEK: Record<string, string> = {
  α: "a",
  β: "v",
  γ: "g",
  δ: "d",
  ε: "e",
  ζ: "z",
  η: "i",
  θ: "8",
  ι: "i",
  κ: "k",
  λ: "l",
  μ: "m",
  ν: "n",
  ξ: "x",
  ο: "o",
  π: "p",
  ρ: "r",
  σ: "s",
  ς: "s",
  τ: "t",
  υ: "i",
  φ: "f",
  χ: "x",
  ψ: "ps",
  ω: "o",
};
// Applied in order to the Latin text (Greek already mapped): Greeklish spellings meet Greek ones.
const LATIN_PAIRS: [string, string][] = [
  ["th", "8"],
  ["ch", "x"],
  ["kh", "x"],
  ["ks", "x"],
  ["ph", "f"],
  ["ou", "u"],
  ["ei", "i"],
  ["oi", "i"],
  ["ai", "e"],
  ["y", "i"],
  ["h", ""],
  ["c", "k"],
  ["q", "k"],
];

const skeletonCache = new Map<string, string[]>();

/** The text's words in the shared simplified Latin form. */
export function skeleton(text: string): string[] {
  const cached = skeletonCache.get(text);
  if (cached) return [...cached];
  const words = skeletonWords(text);
  if (skeletonCache.size >= 4096) skeletonCache.clear();
  skeletonCache.set(text, words);
  return [...words];
}

function skeletonWords(text: string): string[] {
  // Lower, split accents (NFD, then drop the marks), fold the Greek digraphs, map the letters.
  let t = text.toLowerCase().normalize("NFD");
  t = t.replace(/\p{Mn}/gu, "");
  for (const [a, b] of GREEK_PAIRS) t = t.replaceAll(a, b);
  t = [...t].map((ch) => GREEK[ch] ?? ch).join("");
  const words: string[] = [];
  for (const m of t.matchAll(/[a-z0-9]+/g)) {
    let w = m[0];
    if (!/^[0-9]+$/.test(w)) {
      for (const [a, b] of LATIN_PAIRS) w = w.replaceAll(a, b);
      w = w.replace(/(.)\1+/g, "$1"); // doubled letters become single
    }
    if (w) words.push(w);
  }
  return words;
}

// ---- words that count as the same

// A typo changes a letter or two, never the length by more than one: «πληθυσμός» is not
// «πληθωρισμός». Called thousands of times per keystroke, so each verdict is kept.
const sameWordCache = new Map<string, boolean>();

/** Equal; or, for longer words, the same start with another ending, or a typo apart. */
export function sameWord(a: string, b: string): boolean {
  const key = `${a}\u0000${b}`; // a separator no word can hold
  const cached = sameWordCache.get(key);
  if (cached !== undefined) return cached;
  const verdict = sameWordInner(a, b);
  if (sameWordCache.size >= 65536) sameWordCache.clear();
  sameWordCache.set(key, verdict);
  return verdict;
}

function sameWordInner(a: string, b: string): boolean {
  if (a === b) return true;
  if (isDigits(a) || isDigits(b)) return false;
  const x = [...a]; // code points, as Python compares them
  const y = [...b];
  if (sameWithoutEndings(x, y) && Math.min(x.length, y.length) >= 4) return true;
  const shorter = Math.min(x.length, y.length);
  if (shorter < 5) return false;
  let prefix = 0;
  while (prefix < shorter && x[prefix] === y[prefix]) prefix++;
  if (prefix >= Math.max(5, shorter - 3)) return true;
  return shorter >= 6 && Math.abs(x.length - y.length) <= 1 && matchRatio(x, y) >= 0.85;
}

function isDigits(w: string): boolean {
  return /^[0-9]+$/.test(w);
}

/** The same word once trailing "s" (either word's) are gone; rstrip removes all of them. */
function sameWithoutEndings(x: string[], y: string[]): boolean {
  let n = x.length;
  while (n > 0 && x[n - 1] === "s") n--;
  let m = y.length;
  while (m > 0 && y[m - 1] === "s") m--;
  if (n !== m) return false;
  for (let i = 0; i < n; i++) if (x[i] !== y[i]) return false;
  return true;
}

/** difflib's SequenceMatcher(None, a, b).ratio(): 2 * M / T, M the total of the recursive
 * longest matching blocks, ties to the earliest in a then the earliest in b. Words are short,
 * so difflib's junk heuristics (only for sequences over 200 long) never apply here. */
function matchRatio(a: string[], b: string[]): number {
  const total = a.length + b.length;
  if (total === 0) return 1;
  return (2 * matchingSize(a, 0, a.length, b, 0, b.length)) / total;
}

function matchingSize(
  a: string[],
  alo: number,
  ahi: number,
  b: string[],
  blo: number,
  bhi: number,
): number {
  let size = 0;
  let bi = alo;
  let bj = blo;
  for (let i = alo; i < ahi; i++) {
    for (let j = blo; j < bhi; j++) {
      let k = 0;
      while (i + k < ahi && j + k < bhi && a[i + k] === b[j + k]) k++;
      if (k > size) {
        size = k;
        bi = i;
        bj = j;
      }
    }
  }
  if (size === 0) return 0;
  return (
    size + matchingSize(a, alo, bi, b, blo, bj) + matchingSize(a, bi + size, ahi, b, bj + size, bhi)
  );
}

// ---- matching a phrase

// Words that turn a phrase around: "without children", "χωρίς ενοίκιο".
const NEGATORS = new Set(
  skeleton("no not without excluding except leave leaving out χωρίς όχι εκτός xoris"),
);
const MAX_GAP = 3;
// Words that add nothing to a name on this site: "rents in Greece" is "rents" (`Finder.bareName`).
const FILLERS = new Set(
  skeleton(
    "a an the in of for at on greece greek ellada σε στη στην στο στα της του των η ο οι τα το για ελλάδα ελλάδας",
  ),
);
/** Whether a word only joins others: "the", "in", «για». */
export const isFiller = (word: string) => FILLERS.has(word);
// Words before a group that make it a comparison: "than the average household", «από το μέσο
// νοικοκυριό».
const COMPARE = new Set(skeleton("than compared vs versus apo"));

interface Phrase {
  words: string[]; // a leading "=" on a word: match it only exactly (or plural)
  target: string; // what a match means: a group, a setting "key=value", a page, a cue name
  weight: number;
}

/** A phrase's words from text, in skeleton form; a leading "=" makes each match only exactly (or
 * plural): "=calculator" is not "calculate". */
export function phrase(text: string): string[] {
  const exact = text.startsWith("=");
  return skeleton(exact ? text.slice(1) : text).map((w) => (exact ? `=${w}` : w));
}

/** A phrase row (its words already in skeleton form, joined by spaces) as a Phrase. */
function phraseOf(row: PhraseRow): Phrase {
  const words = row[0] === "" ? [] : row[0].split(" ");
  return {
    words,
    target: row[1],
    weight: words.reduce((sum, w) => sum + w.replace(/^=+/g, "").length, 0),
  };
}

function wordMatches(pattern: string, word: string): boolean {
  if (pattern.startsWith("="))
    return pattern.slice(1).replace(/s+$/g, "") === word.replace(/s+$/g, "");
  return sameWord(pattern, word);
}

/** The positions in `q` where the phrase's words appear in order, or null. A word may be at most
 * MAX_GAP words after the one before it, and no word skipped between them may be a negator unless
 * the phrase itself has one ("couples with children" must not match "couples without children"). */
export function match(p: Phrase, q: string[]): number[] | null {
  const allowNeg = p.words.some((w) => NEGATORS.has(w.replace(/^=+/g, "")));
  for (let start = 0; start < q.length; start++) {
    if (!wordMatches(p.words[0], q[start])) continue;
    const found = [start];
    for (const w of p.words.slice(1)) {
      const last = found[found.length - 1];
      let nxt: number | null = null;
      for (let j = last + 1; j < Math.min(q.length, last + 2 + MAX_GAP); j++) {
        if (wordMatches(w, q[j])) {
          nxt = j;
          break;
        }
        if (NEGATORS.has(q[j]) && !allowNeg) break;
      }
      if (nxt === null) break;
      found.push(nxt);
    }
    if (found.length === p.words.length) return found;
  }
  return null;
}

interface Hit {
  phrase: Phrase;
  at: number[];
}

/** The heaviest matching phrase (most letters matched), ties to the first listed. */
export function best(phrases: Phrase[], q: string[]): Hit | null {
  let out: Hit | null = null;
  for (const p of phrases) {
    const pos = match(p, q);
    if (pos !== null && (out === null || p.weight > out.phrase.weight))
      out = { phrase: p, at: pos };
  }
  return out;
}

/** Every matching phrase that doesn't overlap a heavier one, in the question's order. */
export function disjoint(phrases: Phrase[], q: string[]): Hit[] {
  const found: Hit[] = [];
  for (const p of phrases) {
    const pos = match(p, q);
    if (pos !== null) found.push({ phrase: p, at: pos });
  }
  // Heaviest first; among equals, by the positions as tuples (element by element, then by length).
  found.sort((m, n) => n.phrase.weight - m.phrase.weight || cmpPositions(m.at, n.at));
  const used = new Set<number>();
  const kept: Hit[] = [];
  for (const h of found) {
    if (h.at.every((i) => !used.has(i))) {
      kept.push(h);
      for (const i of h.at) used.add(i);
    }
  }
  kept.sort((m, n) => cmpPositions(m.at, n.at));
  return kept;
}

/** Python's tuple order: element by element, a prefix before a longer tuple. */
function cmpPositions(x: number[], y: number[]): number {
  for (let i = 0; i < Math.min(x.length, y.length); i++) {
    if (x[i] !== y[i]) return x[i] - y[i];
  }
  return x.length - y.length;
}

/** Whether a record (from JSON, so it has Object.prototype) really has this key: a search like
 * "constructor" must not find the inherited one. */
function has(own: Record<string, unknown>, key: string): boolean {
  return Object.hasOwn(own, key);
}

/** Phrases stored for one name, [] when the name is absent. */
function phrasesUnder(byName: Record<string, Phrase[]>, name: string): Phrase[] {
  return has(byName, name) ? byName[name] : [];
}

/** A name's page, null when absent. */
function nameUnder(names: Record<string, string>, key: string): string | null {
  return has(names, key) ? names[key] : null;
}

// ---- the finder

const FIFTHS = ["Q1", "Q2", "Q3", "Q4", "Q5"];
// "Families with children", with no word on the adults: every household type with children.
const FAMILIES = ["hhtype/A2_DCH", "hhtype/A1_DCH", "hhtype/A_GE3_DCH"];
const SEVERAL: Record<string, string[]> = { fifths: FIFTHS, families: FAMILIES };

/** One target, expanded when it stands for several groups. */
function several(target: string): string[] {
  return has(SEVERAL, target) ? SEVERAL[target] : [target];
}

interface LexiconWords {
  firstYear: number;
  thisYear: number;
  prices: Phrase[];
  products: Phrase[];
  inequality: Phrase[];
  groups: Phrase[];
  settings: Phrase[];
  cues: Record<string, Phrase[]>;
  glossary: Phrase[];
  options: Phrase[];
  pages: Phrase[];
  topicPages: Phrase[];
  names: Record<string, string>;
  outside: Record<string, Phrase[]>;
  calculatorFrom: string[];
}

export class Finder {
  private readonly lex: LexiconWords;
  private readonly explore: Record<string, Setting>;
  private readonly calcDefault: string;

  constructor(data: FinderData) {
    this.lex = convertLexicon(data.lexicon);
    this.explore = data.explore;
    this.calcDefault = data.calculator_default;
  }

  private cue(name: string, q: string[]): boolean {
    return best(phrasesUnder(this.lex.cues, name), q) !== null;
  }

  private outside(name: string, q: string[]): boolean {
    return best(phrasesUnder(this.lex.outside, name), q) !== null;
  }

  /** The groups named (in the question's order) and the settings asked for, phrases never
   * overlapping.
   * With `starts`, a group compared against ("more than the average household") is left out: the
   * calculator starts from a group the reader is in, not one they compare with. */
  private groupsAndSettings(q: string[], starts = false): [string[], Record<string, string>] {
    const groups: string[] = [];
    const params: Record<string, string> = {};
    // "Families with children" is every type with children only when the question names no type
    // itself.
    let named = disjoint(
      [...this.lex.groups.filter((p) => p.target !== "families"), ...this.lex.settings],
      q,
    );
    if (!named.some((h) => h.phrase.target.startsWith("hhtype/"))) {
      named = disjoint([...this.lex.groups, ...this.lex.settings], q);
    }
    for (const { phrase: p, at: pos } of named) {
      const eq = p.target.indexOf("=");
      if (eq >= 0) {
        const key = p.target.slice(0, eq);
        const value = p.target.slice(eq + 1);
        // "without imputed rent" asks for the default: a negator just before leaves it unset.
        if (negatedBefore(q, pos[0]) && value !== "excluded") continue;
        const spec = has(this.explore, key) ? this.explore[key] : undefined;
        if (spec && spec.values.includes(value) && value !== spec.default) {
          if (!has(params, key)) params[key] = value;
        }
      } else if (starts && negatedBefore(q, pos[0], COMPARE)) {
        continue;
      } else {
        // The calculator starts from one household, and "families" doesn't say which.
        if (starts && p.target === "families") continue;
        for (const g of several(p.target)) {
          if (!groups.includes(g)) groups.push(g);
        }
      }
    }
    return [groups.slice(0, this.explore.groups.max), params];
  }

  /** The page on Greece a question names once its place and small words are gone: "rent in Athens". */
  private bareName(q: string[]): string | null {
    const places = new Set<number>();
    for (const p of phrasesUnder(this.lex.outside, "regions")) {
      const pos = match(p, q);
      if (pos) for (const i of pos) places.add(i);
    }
    const rest: string[] = [];
    for (let i = 0; i < q.length; i++) {
      if (!places.has(i) && !FILLERS.has(q[i])) rest.push(q[i]);
    }
    if (places.size > 0 && rest.length === 0) return "gr/"; // only a place: "Athens"
    // The names are keyed by the skeleton words joined by a space; the key comes from the
    // question, so it must be checked with Object.hasOwn.
    const target = nameUnder(this.lex.names, rest.join(" "));
    return target && target.startsWith("gr/") ? target : null;
  }

  /** Whether the question names a year before the data starts, and one after this year. */
  private years(q: string[]): [boolean, boolean] {
    const years: number[] = [];
    for (const w of q) {
      if (isDigits(w) && w.length === 4) {
        const y = Number(w);
        if (1900 <= y && y <= 2100) years.push(y);
      }
    }
    return [years.some((y) => y < this.lex.firstYear), years.some((y) => y > this.lex.thisYear)];
  }

  /** One answer to a question as typed. */
  find(question: string): Answer {
    return this.answer(skeleton(question));
  }

  /** The two-letter code of the country a question names, from the site's word list. */
  country(q: string[]): string | undefined {
    return best(phrasesUnder(this.lex.outside, "countries"), q)?.phrase.target;
  }

  /** Whether a question is about income inequality, which the site only comes near. */
  isInequality(q: string[]): boolean {
    return best(this.lex.inequality, q) !== null;
  }

  /** One answer to a question already in skeleton form. */
  answer(q: string[]): Answer {
    if (!q.some((w) => !isDigits(w))) return { status: "not_available", reason: "not_a_question" };
    const named = nameUnder(this.lex.names, q.join(" "));
    if (named) {
      if (has(SEVERAL, named) || this.explore.groups.values.includes(named)) {
        return this.exploreAnswer(several(named), {}, false, false);
      }
      return { status: "found", page: named };
    }
    const [past, future] = this.years(q);
    if (this.outside("countries", q)) return { status: "not_available", reason: "country" };
    if (future || this.outside("future", q)) return { status: "not_available", reason: "period" };
    if (this.outside("topics", q)) return { status: "not_available", reason: "topic" };
    const region = this.outside("regions", q);
    const bare = this.bareName(q);
    if (bare) return this.maybeClosest({ status: "found", page: bare }, region, past);
    const [groups, params] = this.groupsAndSettings(q);
    // One product's price isn't on the site, but what made up the rate, by category, is.
    const product = best(this.lex.products, q) !== null && params.view !== "parts";

    if (this.cue("calculator", q)) {
      const answer: Answer = { status: "found", page: CALCULATOR };
      const [starts] = this.groupsAndSettings(q, true);
      let start: string | null = null;
      for (const x of starts) {
        const g = FIFTHS.includes(x) ? `B/${x}` : x;
        if (this.lex.calculatorFrom.includes(g)) {
          start = g;
          break;
        }
      }
      if (start && start !== this.calcDefault) answer.params = { from: start };
      return answer;
    }
    if (this.cue("groups_page", q)) return { status: "found", page: GROUPS };
    if (this.outside("groups", q)) return { status: "closest", page: GROUPS, reason: "group" };
    const term = best(this.lex.glossary, q);
    if (this.cue("glossary", q) && term) return { status: "found", page: term.phrase.target };
    // The consistency topic's method page answers only a how/why question (rule 5).
    const cmethod = `${CONSISTENCY}method/`;
    const page = best(
      this.lex.pages.filter((p) => p.target !== cmethod),
      q,
    );
    const consistency = page && page.phrase.target.startsWith(CONSISTENCY) ? page : null;
    if (this.cue("method", q)) {
      if (
        best(
          this.lex.pages.filter((p) => p.target === cmethod),
          q,
        )
      ) {
        return { status: "found", page: cmethod };
      }
      const option = best(this.lex.options, q);
      if (option) return { status: "found", page: option.phrase.target };
      if (!consistency && this.cue("method_overview", q)) return { status: "found", page: METHOD };
    }
    if (consistency) {
      return this.maybeClosest({ status: "found", page: consistency.phrase.target }, region, false);
    }
    if (groups.length === 0) {
      const topic = best(this.lex.topicPages, q);
      if (topic) return { status: "found", page: topic.phrase.target };
    }
    if (best(this.lex.inequality, q) !== null && !this.cue("chatter", q)) {
      return this.exploreAnswer(["Q1", "Q5"], params, region, past, true);
    }
    if (groups.length > 0) return this.exploreAnswer(groups, params, region, past, product);
    if (this.cue("chatter", q) && Object.keys(params).length === 0) {
      return { status: "not_available", reason: "not_a_question" };
    }
    if (page) return { status: "found", page: page.phrase.target };
    if (
      (Object.keys(params).length > 0 || product || best(this.lex.prices, q) !== null) &&
      !this.cue("chatter", q)
    ) {
      return this.exploreAnswer(groups, params, region, past, product);
    }
    const sole = this.lex.glossary.find((p) => wordsEqual(p.words, q));
    if (sole) return { status: "found", page: sole.target };
    return { status: "not_available", reason: "not_a_question" };
  }

  private exploreAnswer(
    groups: string[],
    params: Record<string, string>,
    region: boolean,
    past: boolean,
    topic = false,
  ): Answer {
    const out: Record<string, string | string[]> = {};
    if (groups.length > 0 && !sameSet(groups, this.explore.groups.default)) out.groups = groups;
    for (const key of Object.keys(params)) out[key] = params[key];
    const answer: Answer = { status: "found", page: EXPLORE };
    if (Object.keys(out).length > 0) answer.params = out;
    return this.maybeClosest(answer, region, past, topic);
  }

  /** A Greek region, a year before the data, or a subject the site only comes near (`topic`:
   * one product's price, income inequality) gets the page as the closest answer, never as the
   * answer. */
  private maybeClosest(answer: Answer, region: boolean, past: boolean, topic = false): Answer {
    if (!region && !past && !topic) return answer;
    return {
      ...answer,
      status: "closest",
      reason: region ? "region" : past ? "period" : "topic",
    };
  }
}

/** A negator (by default) or another given set of words just before the phrase's first word. */
function negatedBefore(q: string[], at: number, words: Set<string> = NEGATORS): boolean {
  for (let i = Math.max(0, at - 2); i < at; i++) {
    if (words.has(q[i])) return true;
  }
  return false;
}

/** The same set of groups, whatever the order and repeats. */
function sameSet(groups: string[], def: string | string[]): boolean {
  const wanted = new Set(groups);
  const defaults = Array.isArray(def) ? def : [def];
  const defSet = new Set(defaults);
  return wanted.size === defSet.size && wanted.size === new Set([...wanted, ...defSet]).size;
}

function wordsEqual(x: string[], y: string[]): boolean {
  return x.length === y.length && x.every((w, i) => w === y[i]);
}

function convertLexicon(lexicon: Lexicon): LexiconWords {
  return {
    firstYear: lexicon.first_year,
    thisYear: lexicon.this_year,
    prices: lexicon.prices.map(phraseOf),
    products: lexicon.products.map(phraseOf),
    inequality: lexicon.inequality.map(phraseOf),
    groups: lexicon.groups.map(phraseOf),
    settings: lexicon.settings.map(phraseOf),
    cues: mapPhraseRows(lexicon.cues),
    glossary: lexicon.glossary.map(phraseOf),
    options: lexicon.options.map(phraseOf),
    pages: lexicon.pages.map(phraseOf),
    topicPages: lexicon.topic_pages.map(phraseOf),
    names: lexicon.names,
    outside: mapPhraseRows(lexicon.outside),
    calculatorFrom: lexicon.calculator_from,
  };
}

function mapPhraseRows(rows: Record<string, PhraseRow[]>): Record<string, Phrase[]> {
  const out: Record<string, Phrase[]> = {};
  for (const key of Object.keys(rows)) out[key] = rows[key].map(phraseOf);
  return out;
}
