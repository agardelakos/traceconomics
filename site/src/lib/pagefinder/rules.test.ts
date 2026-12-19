// The site's page finder against the Python rules it was copied from (tests/pagefinder/rules.py):
// the same words, the same matches, the same answer to every saved question. The saved file carries
// its own word list, so a new word on the site changes nothing here; `tests/pagefinder/parity.py`
// writes it, and only a change to the rules themselves needs a new one.
// PAGEFINDER_PARITY=<file> runs the same comparison on another, larger file.

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { Finder, sameWord, skeleton } from "./rules";
import type { Answer, FinderData } from "./types";

interface Saved extends FinderData {
  rules_version: string;
  skeletons: [string, string][];
  same_word: [string, string, boolean][];
  answers: [string, Answer][];
}

const file = process.env.PAGEFINDER_PARITY ?? resolve(__dirname, "parity.json");
const saved = JSON.parse(readFileSync(file, "utf-8")) as Saved;

describe("the page finder's rules", () => {
  it(
    "reduce a question to the same simplified words as the Python rules",
    {
      meta: {
        id: "VT-FINDER-001",
        given: "questions in Greek, English and Greeklish, with the simplified words Python gave",
        when: "each question is simplified in TypeScript",
        then: ["every question gives the same words"],
      },
    },
    () => {
      expect(saved.skeletons.length).toBeGreaterThan(300);
      const got = saved.skeletons.map(([q]) => [q, skeleton(q).join(" ")]);
      expect(got).toEqual(saved.skeletons);
    },
  );

  it(
    "match the same pairs of words as the Python rules",
    {
      meta: {
        id: "VT-FINDER-002",
        given: "pairs of words that start alike, and whether Python takes them for the same word",
        when: "each pair is compared in TypeScript",
        then: ["every pair gets the same verdict, matches and refusals alike"],
      },
    },
    () => {
      expect(new Set(saved.same_word.map(([, , same]) => same)).size).toBe(2);
      const got = saved.same_word.map(([a, b]) => [a, b, sameWord(a, b)]);
      expect(got).toEqual(saved.same_word);
    },
  );

  it(
    "answer every saved question as the Python rules do",
    {
      // Nearly a thousand searches: seconds on a slow machine, past Vitest's default limit.
      timeout: 30_000,
      meta: {
        id: "VT-FINDER-003",
        given: "the Python rules' word list and their answers to the saved questions",
        when: "the same questions are asked in TypeScript, with the same word list",
        then: ["every answer is the same: outcome, page, settings and reason"],
      },
    },
    () => {
      expect(saved.answers.length).toBeGreaterThan(900);
      const finder = new Finder(saved);
      const different = saved.answers
        .map(([q, want]) => ({ q, want, got: finder.find(q) }))
        .filter(({ want, got }) => !isSame(want, got));
      expect(different).toEqual([]);
    },
  );
});

/** Equal whatever the order of the keys; the order of the groups counts (it is the charts' order). */
function isSame(a: Answer, b: Answer): boolean {
  const flat = (x: Answer) =>
    JSON.stringify([
      x.status,
      x.page ?? null,
      x.reason ?? null,
      Object.entries(x.params ?? {}).sort(([k], [l]) => (k < l ? -1 : 1)),
    ]);
  return flat(a) === flat(b);
}
