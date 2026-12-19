// What the search box shows for a text, as plain data: the rules themselves are held to the Python
// ones in rules.test.ts; here it is the half-typed word, the years, the reasons and the links.

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { PageSearch } from "./search";
import type { FinderData, WordList } from "./types";

// The saved word list, with made-up names: a page is called by its address, a group by its key.
const saved = JSON.parse(readFileSync(resolve(__dirname, "parity.json"), "utf-8")) as FinderData;
const { lexicon, explore } = saved;
const pages = new Set([
  ...[...lexicon.glossary, ...lexicon.pages, ...lexicon.options, ...lexicon.topic_pages].map(
    ([, page]) => page,
  ),
  ...Object.values(lexicon.names),
  "gr/inflation-by-group/groups/",
  "gr/inflation-by-group/explore/",
  "gr/inflation-by-group/calculator/",
]);
const settings = Object.entries(explore).flatMap(([k, s]) => s.values.map((v) => `${k}=${v}`));
const list: WordList = {
  ...saved,
  lexicon: {
    ...lexicon,
    outside: {
      ...lexicon.outside,
      countries: [
        ["kipros", "CY"],
        ["kiprus", "CY"],
      ],
    },
  },
  titles: Object.fromEntries([...pages].map((p) => [p, `page ${p}`])),
  labels: {
    ...Object.fromEntries([...explore.groups.values, ...settings].map((k) => [k, k])),
    explore: "Explore",
    calculator: "Calculator",
  },
};
const en = new PageSearch(list, "en");
const el = new PageSearch(list, "el");
const EXPLORE = "gr/inflation-by-group/explore/";

describe("what the search box shows", () => {
  it(
    "completes the word being typed",
    {
      meta: {
        id: "VT-FINDER-004",
        given: "the first letters of a word the finder knows, in English and Greek",
        when: "the search is asked what to show",
        then: [
          "it shows what the whole word shows",
          "fewer than three letters show no page",
          "a word with a space after it is finished, and is not completed",
        ],
      },
    },
    () => {
      for (const [part, whole] of [
        ["pens", "pensioners"],
        ["calc", "calculator"],
        ["cost of liv", "cost of living"],
        ["cyp", "cyprus"],
      ])
        expect(en.show(part), part).toEqual(en.show(whole));
      expect(el.show("συντ")).toEqual(el.show("συνταξιούχοι"));
      expect(en.show("pens")?.link).toBeDefined();
      expect(en.show("pe")).toEqual({ why: "nothing", unused: [] });
      expect(en.show("pens ")).toEqual({ why: "nothing", unused: [] });
    },
  );

  it(
    "never takes a whole small word for the start of another",
    {
      meta: {
        id: "VT-FINDER-005",
        given: "a search that is only a small word: how, the, what",
        when: "the search is asked what to show",
        then: "it shows that nothing was found, not a page whose word starts alike",
      },
    },
    () => {
      for (const word of ["how", "the", "what", "για"])
        expect(en.show(word), word).toEqual({ why: "nothing", unused: [] });
    },
  );

  it(
    "says which year it didn't use",
    {
      meta: {
        id: "VT-FINDER-006",
        given: "searches that name a year",
        when: "the search is asked what to show",
        then: [
          "a year within the data changes nothing, so it is given back as not used",
          "that holds for a page's name with a year added too",
          "a year before the data is the reason the page is only the closest, so it was used",
          "a year in the name of the page found was used",
        ],
      },
    },
    () => {
      expect(en.show("inflation 2022")).toMatchObject({ unused: ["2022"] });
      expect(en.show("price of bread 2022")).toMatchObject({ why: "product", unused: ["2022"] });
      expect(en.show("families 2022")).toEqual({ ...en.show("families"), unused: ["2022"] });
      expect(en.show("families 1995")).toEqual({ ...en.show("families"), why: "period" });
      expect(en.show("zebra 2022")).toEqual({ why: "nothing", unused: [] });
      expect(en.show("inflation 1995")).toMatchObject({ why: "period", unused: [] });
      const june = "gr/official-figures-consistency/checks/cpi-rates-own-index/june-2001/";
      const named = { ...list, titles: { ...list.titles, [june]: "June 2001" } };
      expect(new PageSearch(named, "en").show("june 2001 index")).toMatchObject({ unused: [] });
    },
  );

  for (const [text, why, page] of [
    ["price of bread", "product", EXPLORE],
    ["poverty", "near", EXPLORE],
    ["inflation in Crete", "region", EXPLORE],
    ["inflation 1995", "period", EXPLORE],
    ["inflation 2090", "period", undefined],
    ["inflation for students", "group", "gr/inflation-by-group/groups/"],
    ["inflation in Cyprus", "country", undefined],
    ["gdp", "nothing", undefined],
    ["asdfgh", "nothing", undefined],
  ] as const)
    it(
      `gives the reason: ${text}`,
      {
        meta: {
          id: "VT-FINDER-007",
          title: "gives the reason when there is no page, or only one that comes near",
          given: "a search the site can't answer, or can only come near to",
          when: "the search is asked what to show",
          then: [
            "it names the reason",
            "it links the closest page, or none for another country, a future year or an uncovered subject",
          ],
        },
      },
      () => {
        const shown = en.show(text);
        expect(shown?.why).toBe(why);
        if (page) expect(shown?.link?.href.split("?")[0]).toBe(`/en/${page}`);
        else expect(shown?.link).toBeUndefined();
      },
    );

  it(
    "links a page in the reader's language, with its settings in the address and in the name",
    {
      meta: {
        id: "VT-FINDER-008",
        given: "searches that name groups and settings, and one that names none",
        when: "the search is asked what to show",
        then: [
          "the address carries the groups and settings as Explore and the calculator read them",
          "the name lists them; with none, it is the page's own name",
        ],
      },
    },
    () => {
      expect(en.show("monthly inflation for renters")?.link).toEqual({
        href: `/en/${EXPLORE}?groups=tenure%2Frenter&m=rch_m`,
        label: "Explore: tenure/renter, m=rch_m",
      });
      expect(en.show("my own inflation for pensioners")?.link).toEqual({
        href: "/en/gr/inflation-by-group/calculator/?from=pensioners%2Fpensioners",
        label: "Calculator: pensioners/pensioners",
      });
      expect(el.show("πληθωρισμός")?.link).toEqual({
        href: `/el/${EXPLORE}`,
        label: `page ${EXPLORE}`,
      });
      expect(en.show("home")?.link?.href).toBe("/en/");
      expect(en.show("  ")).toBeNull();
    },
  );
});
