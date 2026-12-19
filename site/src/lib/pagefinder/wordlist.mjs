// The page finder's word list (/search/en.json and /search/el.json), written after the build from
// the pages Astro built, as the sitemap is: it can only name a page this build has. The phrases come
// from the site's own texts (group names, menu labels, glossary terms, method and page titles) and
// from synonyms.mjs. Both files know the words of both languages, so a Greek search works on an
// English page; they differ in the titles and labels the box shows. The box fetches one when the
// reader first uses it, never before.

import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import yaml from "js-yaml";
import { phrase, skeleton } from "./rules.ts";
import { SYNONYMS } from "./synonyms.mjs";

/** @typedef {import("./rules").PhraseRow} PhraseRow */
/** @typedef {import("./rules").Setting} Setting */
/** @typedef {import("./rules").WordList} WordList */
/** @typedef {"en" | "el"} Lang */
/** @typedef {{ title: string, html: string }} BuiltPage */

/** @type {Lang[]} */
const LANGS = ["en", "el"];
const TOPIC = "gr/inflation-by-group/";
const EXPLORE = `${TOPIC}explore/`;
const CALCULATOR = `${TOPIC}calculator/`;

// Which page each menu label leads to (the header's menu and a topic's own): a reader types what
// they see there. Two topics have an "Overview" and a "Method"; typed alone they mean the figures'
// own topic, inflation by household.
/** @type {Record<string, string>} */
export const MENU = {
  home: "/",
  topics: "topics/",
  countries: "countries/",
  glossary: "glossary/",
  data: "data/",
  about: "about/",
  overview: TOPIC,
  explore: EXPLORE,
  calculator: CALCULATOR,
  groups: `${TOPIC}groups/`,
  method: `${TOPIC}method/`,
  checks: "gr/official-figures-consistency/checks/",
  "same-question": "gr/official-figures-consistency/same-question/",
};

// What Explore reads from the address besides the groups and options its page lists. They are
// constants in scripts/explore.ts; a test holds the two together.
export const EXPLORE_FIXED = {
  m: { values: ["rch_a", "rch_m", "index"], default: "rch_a" },
  view: { values: ["time", "parts"], default: "time" },
  gap: { values: ["1", "0"], default: "1" },
};
export const EXPLORE_GROUPS = { default: ["Q1", "Q5", "all/all"], max: 6 };

/**
 * A JSON file's content, of the type its caller declares (JSON.parse can't know it).
 * @template T
 * @param {string | URL} file
 * @returns {T}
 */
function readJson(file) {
  /** @type {unknown} */
  const value = JSON.parse(readFileSync(file, "utf-8"));
  return /** @type {T} */ (value);
}

/** @type {Record<string, string | undefined>} */
const ENTITIES = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'" };
/** @param {string} s */
const unescape = (s) =>
  s.replace(/&(?:#x([0-9a-f]+)|#(\d+)|(\w+));/gi, (all, hex, dec, name) =>
    hex || dec
      ? String.fromCodePoint(hex ? parseInt(String(hex), 16) : Number(dec))
      : (ENTITIES[String(name)] ?? String(all)),
  );

/**
 * The phrases of these texts that mean `target`; a text with no letters or digits gives none.
 * @param {string[]} texts
 * @param {string} target
 * @returns {PhraseRow[]}
 */
const rows = (texts, target) =>
  texts.flatMap((text) => {
    const words = phrase(text);
    return words.length ? [/** @type {PhraseRow} */ ([words.join(" "), target])] : [];
  });

/**
 * A table of phrases by target, as rows.
 * @param {Record<string, string[]>} table
 * @returns {PhraseRow[]}
 */
const table = (table) => Object.entries(table).flatMap(([target, texts]) => rows(texts, target));

/**
 * The frontmatter of every Markdown file in a folder, by file name.
 * @param {URL} dir
 * @returns {[string, { term?: string, other?: string, title?: string, forms?: string[] }][]}
 */
function frontmatter(dir) {
  return readdirSync(dir)
    .filter((f) => f.endsWith(".md"))
    .sort()
    .map((f) => {
      const front = readFileSync(new URL(f, dir), "utf-8").match(/^---\r?\n([\s\S]*?)\r?\n---/);
      if (!front) throw new Error(`${f}: no frontmatter`);
      return [f.slice(0, -3), /** @type {{ term?: string }} */ (yaml.load(front[1]))];
    });
}

/**
 * A glossary term and its parts: "Consumer price index (CPI)" gives the whole, the name without the
 * brackets, its first two words (readers shorten long terms) and "CPI".
 * @param {string} term
 */
function termParts(term) {
  const bare = term.replace(/\s*\(.*?\)/g, "");
  const words = bare.split(/\s+/).filter(Boolean);
  const inside = [...term.matchAll(/\(([^)]*)\)/g)].map((m) => m[1]);
  return [term, bare, ...(words.length >= 3 ? [words.slice(0, 2).join(" ")] : []), ...inside]
    .flatMap((p) => p.split(","))
    .filter((p) => p.trim());
}

/**
 * The word lists of both languages.
 * @param {Record<Lang, Record<string, BuiltPage>>} built each language's pages by ID: the path
 *   without the language, "/" for the language's home
 * @param {{ first: number, last: number }} years the first year with an annual rate, and the last
 *   year with data
 * @param {URL} src the site's src/ folder
 * @returns {Record<Lang, WordList>}
 */
export function wordLists(built, years, src) {
  const ids = Object.keys(built.en).sort();
  const has = (/** @type {string} */ id) => Object.hasOwn(built.en, id);
  for (const id of [EXPLORE, CALCULATOR])
    if (!has(id)) throw new Error(`page finder: the build has no ${id}`);
  const title = (/** @type {string} */ id) => LANGS.map((lang) => built[lang][id].title);
  /** @type {(list: PhraseRow[]) => PhraseRow[]} */
  const onlyBuilt = (list) => list.filter(([, page]) => has(page));

  /** @type {Record<Lang, Record<string, string>>} */
  const texts = {
    en: readJson(new URL("i18n/en.json", src)),
    el: readJson(new URL("i18n/el.json", src)),
  };

  /** @type {PhraseRow[]} */
  const groups = [];
  /** @type {PhraseRow[]} */
  const named = [];
  for (const lang of LANGS)
    for (const [key, text] of Object.entries(texts[lang])) {
      const group = key.match(/^group\.(?:short\.|in\.)?(.+)$/);
      const words = skeleton(text);
      // A one-word label of three letters or fewer ("Q2", "All") would match too much.
      if (group && !(words.length === 1 && words[0].length <= 3))
        groups.push(...rows([text], group[1]));
      const page = key.startsWith("nav.") ? MENU[key.slice(4)] : undefined;
      if (page) named.push(...rows([text], page));
    }
  groups.push(...table(SYNONYMS.groups));

  /** @type {PhraseRow[]} */
  const glossary = [];
  for (const lang of LANGS)
    for (const [slug, data] of frontmatter(new URL(`content/glossary/${lang}/`, src)))
      glossary.push(
        ...rows(
          [...termParts(data.term ?? ""), ...termParts(data.other ?? ""), ...(data.forms ?? [])],
          `glossary/${slug}/`,
        ),
      );
  glossary.push(...table(SYNONYMS.glossary));

  /** @type {PhraseRow[]} */
  const options = [];
  for (const lang of LANGS)
    for (const [slug, data] of frontmatter(new URL(`content/method/${lang}/`, src)))
      if (slug !== "overview") options.push(...rows([data.title ?? ""], `${TOPIC}method/${slug}/`));
  options.push(...table(SYNONYMS.method_options));

  /** @type {PhraseRow[]} */
  const glossaryTitles = [];
  /** @type {PhraseRow[]} */
  const topics = [];
  for (const id of ids) {
    const titles = title(id);
    // A topic's own page (its country pages sit under gr/) is found by its full title anywhere in
    // the search; every other page by its title too, but only as the whole search: "about" inside a
    // sentence is not a request for that page.
    if (has(`gr/${id}`)) topics.push(...rows(titles, id));
    if (id === "glossary/" || !id.startsWith("glossary/")) named.push(...rows(titles, id));
    else {
      const bare = titles.map((t) => t.replace(/\s*\(.*?\)/g, ""));
      glossaryTitles.push(...rows([...titles, ...bare], id));
    }
  }
  named.push(...table(SYNONYMS.names));

  const prices = rows(SYNONYMS.prices, "prices");
  const settings = table(SYNONYMS.settings);
  // A topic's country page can have the topic's own title: the topic's page is the answer. A
  // glossary title gives way to a page of that name, and to a word that asks for figures.
  const figures = new Set([...prices, ...groups, ...settings].map(([words]) => words));
  /** @type {Record<string, string>} */
  const names = {};
  const rest = glossaryTitles.filter(([words]) => !figures.has(words));
  for (const [words, target] of [...topics, ...named, ...rest])
    if (!Object.hasOwn(names, words) && (has(target) || target === "families"))
      names[words] = target;

  const explore = exploreSettings(built.en[EXPLORE].html);
  const calculator = calculatorGroups(built.en[CALCULATOR].html);
  const data = {
    lexicon: {
      first_year: years.first,
      this_year: years.last,
      prices,
      products: rows(SYNONYMS.products, "products"),
      inequality: rows(SYNONYMS.inequality, "inequality"),
      groups,
      settings,
      cues: Object.fromEntries(Object.entries(SYNONYMS.cues).map(([k, v]) => [k, rows(v, k)])),
      glossary: onlyBuilt(glossary),
      options: onlyBuilt(options),
      pages: onlyBuilt(table(SYNONYMS.pages)),
      topic_pages: topics,
      names,
      outside: {
        countries: table(SYNONYMS.outside.countries),
        regions: rows(SYNONYMS.outside.regions, "regions"),
        topics: rows(SYNONYMS.outside.topics, "topics"),
        groups: rows(SYNONYMS.outside.groups, "groups"),
        future: rows(SYNONYMS.outside.future, "future"),
      },
      calculator_from: calculator.values,
    },
    explore,
    calculator_default: calculator.default,
  };

  const one = (/** @type {Lang} */ lang) => ({
    ...data,
    titles: titlesFor(built[lang], texts[lang]),
    labels: labelsFor(explore, texts[lang]),
  });
  return { en: one("en"), el: one("el") };
}

/**
 * Explore's groups (its buttons) and options (its configuration), read from its page.
 * @param {string} html
 * @returns {Record<string, Setting>}
 */
function exploreSettings(html) {
  const config = html.match(/data-config="([^"]*)"/);
  const groups = [...new Set([...html.matchAll(/data-group="([^"]+)"/g)].map((m) => m[1]))].sort();
  if (!config || !groups.length) throw new Error("page finder: Explore lists no options or groups");
  for (const g of EXPLORE_GROUPS.default)
    if (!groups.includes(g)) throw new Error(`page finder: Explore has no group ${g}`);
  /** @type {unknown} */
  const parsed = JSON.parse(unescape(config[1]));
  const { values, defaults } =
    /** @type {{ values: Record<string, string[]>, defaults: Record<string, string> }} */ (parsed);
  return {
    groups: { values: groups, ...EXPLORE_GROUPS },
    ...EXPLORE_FIXED,
    ...Object.fromEntries(
      Object.keys(values).map((k) => [k, { values: values[k], default: defaults[k] }]),
    ),
  };
}

/**
 * The calculator's starting groups and the one it starts from, read from its page's menu.
 * @param {string} html
 */
function calculatorGroups(html) {
  const menu = html.match(/<select[^>]*data-role="preset"[^>]*>([\s\S]*?)<\/select>/);
  const options = [...(menu?.[1] ?? "").matchAll(/<option([^>]*)>/g)].map((m) => m[1]);
  const value = (/** @type {string} */ o) => o.match(/value="([^"]*)"/)?.[1] ?? "";
  const chosen = options.find((o) => /\sselected\b/.test(o));
  if (!chosen) throw new Error("page finder: the calculator has no starting group chosen");
  return { values: options.map(value), default: value(chosen) };
}

/**
 * Each page's name in the box: its title; a page about Greece that shares its title with another
 * page says so.
 * @param {Record<string, BuiltPage>} pages
 * @param {Record<string, string>} texts
 * @returns {Record<string, string>}
 */
function titlesFor(pages, texts) {
  /** @type {Map<string, number>} */
  const count = new Map();
  for (const { title } of Object.values(pages)) count.set(title, (count.get(title) ?? 0) + 1);
  return Object.fromEntries(
    Object.keys(pages)
      .sort()
      .map((id) => {
        const { title } = pages[id];
        if (id === "/") return [id, texts["nav.home"]];
        const shared = id.startsWith("gr/") && (count.get(title) ?? 0) > 1;
        return [id, shared ? `${title}, ${texts["country.gr"]}` : title];
      }),
  );
}

/**
 * What the box calls each group and setting: "Pensioner households", "Monthly rate", "Price source (HICP)".
 * @param {Record<string, Setting>} explore
 * @param {Record<string, string>} texts
 * @returns {Record<string, string>}
 */
function labelsFor(explore, texts) {
  const text = (/** @type {string} */ key) => {
    if (!Object.hasOwn(texts, key)) throw new Error(`page finder: no text "${key}"`);
    return texts[key];
  };
  /** @type {Record<string, string>} */
  const out = { explore: text("nav.explore"), calculator: text("nav.calculator") };
  for (const g of explore.groups.values) out[g] = text(`group.${g}`);
  for (const v of explore.m.values) out[`m=${v}`] = text(`explore.measure.${v}`);
  for (const v of explore.view.values) out[`view=${v}`] = text(`explore.view.${v}`);
  for (const [k, setting] of Object.entries(explore))
    if (!["groups", "m", "view", "gap"].includes(k))
      for (const v of setting.values)
        out[`${k}=${v}`] = `${text(`option.${k}`)} (${text(`option.${k}.${v}`)})`;
  return out;
}

/**
 * What is wrong with a word list, for site check 14: a page it can send a reader to that wasn't
 * built or has no name, a setting Explore doesn't offer, a group or setting without a label.
 * @param {WordList} list
 * @param {(page: string) => boolean} isBuilt
 * @returns {string[]}
 */
export function listProblems(list, isBuilt) {
  const { lexicon: lex, explore, titles, labels } = list;
  const pages = new Set([
    ...[...lex.glossary, ...lex.options, ...lex.pages, ...lex.topic_pages].map(([, page]) => page),
    ...Object.values(lex.names).filter((target) => target !== "families"),
    ...[EXPLORE, CALCULATOR, MENU.groups, MENU.method, "gr/"],
    "gr/official-figures-consistency/method/",
  ]);
  const groups = lex.groups
    .map(([, group]) => group)
    .filter((group) => group !== "families" && group !== "fifths");
  const unknown = [
    ...groups.filter((g) => !explore.groups.values.includes(g)),
    ...lex.settings
      .map(([, setting]) => setting)
      .filter((setting) => {
        const [key, value] = setting.split("=");
        return !explore[key]?.values.includes(value);
      }),
  ];
  const shown = [...groups, ...lex.settings.map(([, setting]) => setting)];
  return [
    ...[...pages].filter((p) => !isBuilt(p)).map((p) => `leads to ${p}, which was not built`),
    ...[...pages].filter((p) => !titles[p]).map((p) => `has no name for ${p}`),
    ...[...new Set(unknown)].map((u) => `sets ${u}, which Explore doesn't offer`),
    ...[...new Set(shown)].filter((u) => !labels[u]).map((u) => `has no label for ${u}`),
  ];
}

/** @param {URL} dir the build's folder; @param {string} pathname "en/data/gr/" and so on */
function readPage(dir, pathname) {
  const html = readFileSync(new URL(`${pathname}index.html`, dir), "utf-8");
  const title = unescape(html.match(/<title>([\s\S]*?)<\/title>/)?.[1] ?? "").trim();
  if (!title) throw new Error(`page finder: ${pathname} has no title`);
  return { title: title.replace(/ · TracEconomics$/, ""), html };
}

export function pageFinder() {
  return {
    name: "traceconomics-page-finder",
    hooks: {
      "astro:build:done": (
        /** @type {{ pages: { pathname: string }[], dir: URL }} */ { pages, dir },
      ) => {
        /** @type {Record<Lang, Record<string, BuiltPage>>} */
        const built = { en: {}, el: {} };
        for (const { pathname } of pages) {
          const path = `${pathname.replace(/^\/+|\/+$/g, "")}/`;
          const lang = LANGS.find((l) => path.startsWith(`${l}/`));
          if (lang) built[lang][path.slice(3) || "/"] = readPage(dir, path);
        }
        const src = new URL("../../", import.meta.url);
        const lists = wordLists(built, dataYears(new URL("../public/data/v1/", src)), src);
        mkdirSync(new URL("search/", dir), { recursive: true });
        for (const lang of LANGS)
          writeFileSync(
            fileURLToPath(new URL(`search/${lang}.json`, dir)),
            `${JSON.stringify(lists[lang])}\n`,
          );
      },
    },
  };
}

/**
 * The first year with an annual rate and the last year with data, from the default series: the
 * years come from the published data, never from a clock.
 * @param {URL} data
 */
function dataYears(data) {
  const latest = new URL("gr/m1/latest/", data);
  /** @type {{ default: string }} */
  const settings = readJson(new URL("settings.json", latest));
  /** @type {{ start: string, end: string, groups: Record<string, { rch_a: (number | null)[] }> }} */
  const series = readJson(new URL(`series/${settings.default}.json`, latest));
  const before = series.groups["all/all"].rch_a.findIndex((v) => v !== null);
  const [year, month] = series.start.split("-").map(Number);
  return {
    first: year + Math.floor((month - 1 + before) / 12),
    last: Number(series.end.slice(0, 4)),
  };
}
