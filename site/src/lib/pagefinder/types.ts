// The page finder's shared shapes: what it knows (the word list) and what it answers.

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
