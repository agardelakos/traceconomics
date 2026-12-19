// The page finder's word list: made from the built pages and the site's texts, so here from a few
// made-up pages and the real texts.

import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { describe, expect, it } from "vitest";
import en from "../../i18n/en.json";
import { SYNONYMS } from "./synonyms.mjs";
import { EXPLORE_FIXED, EXPLORE_GROUPS, listProblems, MENU, wordLists } from "./wordlist.mjs";

const SRC = resolve(__dirname, "../..");
const TOPIC = "gr/inflation-by-group/";

const groups = Object.keys(en)
  .map((k) => k.match(/^group\.(?!short\.|in\.)(.+)$/)?.[1])
  .filter((g) => g !== undefined);
const config = {
  values: {
    grouping: ["B", "A", "C"],
    spending: ["purchases", "all"],
    imputed_rent: ["excluded", "included"],
    price_source: ["cpi", "hicp"],
    weights_timing: ["N", "F", "U"],
    tutoring: ["priced", "excluded"],
  },
  defaults: { grouping: "B", spending: "purchases", price_source: "cpi" },
};
const page = (title: string, html = "") => ({ title, html });
const built = (more: Record<string, { title: string; html: string }> = {}) => ({
  ...Object.fromEntries(Object.values(MENU).map((id) => [id, page(`Title of ${id}`)])),
  "gr/": page("Greece"),
  "gr/official-figures-consistency/method/": page("How we check"),
  [`${TOPIC}explore/`]: page(
    "Explore",
    `<div data-config="${JSON.stringify(config).replaceAll('"', "&quot;")}">` +
      groups.map((g) => `<button data-group="${g}"></button>`).join(""),
  ),
  [`${TOPIC}calculator/`]: page(
    "Calculator",
    '<select data-role="preset"><option value="all/all" selected>All</option><option value="B/Q1">Q1</option></select>',
  ),
  ...more,
});
const make = (more = {}) =>
  wordLists(
    { en: built(more), el: built(more) },
    { first: 2009, last: 2026 },
    pathToFileURL(`${SRC}/`),
  );

describe("the page finder's word list", () => {
  it(
    "names only pages the build has",
    {
      meta: {
        id: "VT-FINDER-009",
        given: "a build without the glossary's entries, and the same build with one of them",
        when: "the word list is made for each",
        then: [
          "the first names no glossary entry, though the site's texts have them all",
          "the second names that one entry and no other",
          "neither list has a problem for the site check to report",
        ],
      },
    },
    () => {
      const entry = "glossary/quintile/";
      const without = make().en;
      const withOne = make({ [entry]: page("Income fifth (quintile)") }).en;
      expect(without.lexicon.glossary).toEqual([]);
      expect(new Set(withOne.lexicon.glossary.map(([, p]) => p))).toEqual(new Set([entry]));
      for (const list of [without, withOne])
        expect(listProblems(list, (p) => Object.hasOwn(list.titles, p))).toEqual([]);
    },
  );

  it(
    "is refused by the site check when it leads to a page that wasn't built",
    {
      meta: {
        id: "VT-FINDER-010",
        given: "a word list, changed to name a page and a setting that don't exist",
        when: "the site check looks at it",
        then: "both are reported, by name",
      },
    },
    () => {
      const { en: list } = make();
      list.lexicon.pages.push(["nowhere", "gr/nowhere/"]);
      list.lexicon.settings.push(["wekli", "m=weekly"]);
      const problems = listProblems(list, (p) => p !== "gr/nowhere/").join("\n");
      expect(problems).toContain("leads to gr/nowhere/, which was not built");
      expect(problems).toContain("sets m=weekly, which Explore doesn't offer");
    },
  );

  it(
    "says which country a page is about when two pages share a title",
    {
      meta: {
        id: "VT-FINDER-011",
        given: "a topic whose own page and whose page for Greece have the same title",
        when: "the word list is made",
        then: "the box's name for the page for Greece adds the country, in each language",
      },
    },
    () => {
      const two = { "topic/": page("Same title"), "gr/topic/": page("Same title") };
      const lists = make(two);
      expect(lists.en.titles["topic/"]).toBe("Same title");
      expect(lists.en.titles["gr/topic/"]).toBe("Same title, Greece");
      expect(lists.el.titles["gr/topic/"]).toBe("Same title, Ελλάδα");
    },
  );

  it(
    "has synonyms only for pages the site's sources can build",
    {
      meta: {
        id: "VT-FINDER-012",
        given: "every page named in the hand-written synonyms",
        when: "each is looked up in the site's sources (content files, checks, questions, menu)",
        then: "all are found: a renamed page can't quietly leave its synonyms behind",
      },
    },
    () => {
      const targets = [
        SYNONYMS.names,
        SYNONYMS.glossary,
        SYNONYMS.pages,
        SYNONYMS.method_options,
      ].flatMap((table) => Object.keys(table));
      const file = (path: string) => existsSync(resolve(SRC, path));
      const M5 = "gr/official-figures-consistency/";
      const plain = ["families", "gr/", "data/gr/", "inflation-by-group/", `${M5}method/`];
      plain.push("official-figures-consistency/", ...Object.values(MENU));
      const known = (id: string) => {
        const [last, parent] = id.split("/").filter(Boolean).reverse();
        if (plain.includes(id)) return true;
        if (id.startsWith("glossary/")) return file(`content/glossary/en/${last}.md`);
        if (id.startsWith(`${TOPIC}method/`)) return file(`content/method/en/${last}.md`);
        if (parent === "same-question") return `m5.question.gr-${last}.title` in en;
        if (parent === "checks") return `m5.check.gr-${last}.question` in en;
        return id.startsWith(`${M5}checks/`) && file(`content/findings/en/${last}.md`);
      };
      expect(targets.filter((id) => !known(id))).toEqual([]);
    },
  );

  it(
    "knows the same Explore settings as Explore's own script",
    {
      meta: {
        id: "VT-FINDER-013",
        given: "the measures, views, default groups and group limit the word list types in",
        when: "they are compared with the constants in Explore's script",
        then: "they are the same",
      },
    },
    () => {
      const script = readFileSync(resolve(SRC, "scripts/explore.ts"), "utf-8");
      expect(script).toContain(`const MAX_GROUPS = ${EXPLORE_GROUPS.max};`);
      const defaults = EXPLORE_GROUPS.default.map((g) => `"${g}"`).join(", ");
      expect(script).toContain(`const DEFAULT_GROUPS = [${defaults}];`);
      for (const value of [...EXPLORE_FIXED.m.values, ...EXPLORE_FIXED.view.values])
        expect(script, value).toContain(`"${value}"`);
    },
  );
});
