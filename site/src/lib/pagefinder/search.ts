// What the search box shows for what has been typed: the finder's answer (rules.ts) turned into a
// link with a name, a reason, and anything that wasn't used. No page element is touched here
// (scripts/page-search.ts does that), so every case can be tested as plain data.

import type { Lang } from "../format";
import { Finder, isFiller, skeleton } from "./rules";
import type { Answer, Lexicon, WordList } from "./types";

/** Why the page offered is only near what was asked, or why there is none. */
export type Why = "product" | "near" | "region" | "period" | "group" | "country" | "nothing";

export interface Shown {
  why?: Why;
  /** The page to go to; none for a country or period we have nothing on, and when nothing matched. */
  link?: { href: string; label: string };
  /** The country asked about, as its two-letter code. */
  country?: string;
  /** Years typed that changed nothing: the page opens as it always does. */
  unused: string[];
}

// A word still being typed is completed from three letters on: fewer fit too many words.
const MIN_LETTERS = 3;
const YEAR = /^(?:19|20)\d\d$/;

/** Every word the finder knows, shortest first: the closest completion of a half-typed one. */
function vocabulary(lex: Lexicon): string[] {
  const phrases = [
    ...Object.keys(lex.names),
    ...[lex.prices, lex.products, lex.inequality, lex.groups, lex.settings, lex.glossary]
      .concat([lex.options, lex.pages, lex.topic_pages, ...Object.values(lex.cues)])
      .concat([lex.outside.countries, lex.outside.regions, lex.outside.groups])
      .flat()
      .map(([words]) => words),
  ];
  const words = new Set(phrases.flatMap((p) => p.split(" ")).map((w) => w.replace(/^=/, "")));
  return [...words].sort((a, b) => a.length - b.length || (a < b ? -1 : 1));
}

export class PageSearch {
  private readonly finder: Finder;
  private readonly words: string[];
  private readonly known: Set<string>;
  private readonly list: WordList;
  private readonly lang: Lang;

  constructor(list: WordList, lang: Lang) {
    this.list = list;
    this.lang = lang;
    this.finder = new Finder(list);
    this.words = vocabulary(list.lexicon);
    this.known = new Set(this.words);
  }

  /** What to show for this text; null for an empty box. */
  show(text: string): Shown | null {
    if (!text.trim()) return null;
    let q = skeleton(text);
    let answer = this.finder.answer(q);
    if (answer.reason === "not_a_question") {
      const completed = this.complete(text, q);
      if (completed) [q, answer] = completed;
      else {
        const undated = this.withoutYears(q);
        if (undated) return undated;
      }
    }
    const why = this.why(answer, q);
    if (why === "country") return { why, country: this.finder.country(q), unused: [] };
    const page = answer.page;
    if (page === undefined) return { why, unused: [] };
    const link = { href: this.href(page, answer), label: this.label(page, answer) };
    return { ...(why && { why }), link, unused: this.unused(page, answer, q) };
  }

  /** A name found only as the whole search ("families"), typed with a year: the page, and what
   *  became of the year. */
  private withoutYears(q: string[]): Shown | null {
    const { first_year: first, this_year: last } = this.list.lexicon;
    const years = q.filter((w) => YEAR.test(w) && Number(w) <= last);
    const answer = this.finder.answer(q.filter((w) => !years.includes(w)));
    if (!years.length || answer.status !== "found" || answer.page === undefined) return null;
    const link = { href: this.href(answer.page, answer), label: this.label(answer.page, answer) };
    const early = years.some((y) => Number(y) < first);
    return early ? { why: "period", link, unused: [] } : { link, unused: [...new Set(years)] };
  }

  /** The search with its last word completed, if that leads anywhere: "pens" → "pensioners". A page
   *  that answers comes before one that is only near, and both before a country we don't cover. */
  private complete(text: string, q: string[]): [string[], Answer] | null {
    const typed = text.match(/[\p{L}\d]*\p{L}[\p{L}\d]*$/u)?.[0] ?? ""; // a space after it: finished
    const stem = q.at(-1);
    if (typed.length < MIN_LETTERS || stem === undefined || stem.length < 2) return null;
    // Already a whole word ("how", "the"), not the start of another.
    if (this.known.has(stem) || isFiller(stem)) return null;
    let near: [string[], Answer] | null = null;
    let country: [string[], Answer] | null = null;
    for (const word of this.words) {
      if (!word.startsWith(stem) || word === stem) continue;
      const whole = [...q.slice(0, -1), word];
      const answer = this.finder.answer(whole);
      if (answer.status === "found") return [whole, answer];
      if (answer.status === "closest") near ??= [whole, answer];
      if (answer.reason === "country") country ??= [whole, answer];
    }
    return near ?? country;
  }

  private why(answer: Answer, q: string[]): Why | undefined {
    if (answer.status === "found") return undefined;
    switch (answer.reason) {
      case "country":
      case "region":
      case "group":
      case "period":
        return answer.reason;
      case "topic":
        if (answer.status === "closest") return this.finder.isInequality(q) ? "near" : "product";
    }
    return "nothing";
  }

  /** The years typed that the answer doesn't depend on, unless the page itself is about that year. */
  private unused(page: string, answer: Answer, q: string[]): string[] {
    const title = this.list.titles[page] ?? "";
    const same = JSON.stringify(answer);
    return [...new Set(q.filter((w) => YEAR.test(w)))].filter((year) => {
      const without = this.finder.answer(q.filter((w) => w !== year));
      return !title.includes(year) && JSON.stringify(without) === same;
    });
  }

  private href(page: string, answer: Answer): string {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(answer.params ?? {}))
      query.set(key, Array.isArray(value) ? value.join(",") : value);
    const path = `/${this.lang}/${page === "/" ? "" : page}`;
    return query.size ? `${path}?${query}` : path;
  }

  /** The page's name, with what will be set on it: "Explore: Renters, Monthly rate". */
  private label(page: string, answer: Answer): string {
    const { labels, titles } = this.list;
    const parts: string[] = [];
    let on = labels.explore;
    for (const [key, value] of Object.entries(answer.params ?? {})) {
      if (key === "from") {
        on = labels.calculator;
        // The calculator's income fifths carry their ranking: "B/Q1" is the poorest fifth.
        parts.push(labels[String(value).replace(/^B\//, "")]);
      } else if (Array.isArray(value)) parts.push(...value.map((g) => labels[g]));
      else parts.push(labels[`${key}=${value}`]);
    }
    return parts.length ? `${on}: ${parts.join(", ")}` : titles[page];
  }
}
