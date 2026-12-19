// The header's search box: it names the page that answers while the reader types, says why when a
// page only comes near, and admits when there is none. What each search finds is tested as plain
// data (src/lib/pagefinder/*.test.ts); here it is the box itself, in the browser.
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, gwt, LANGS, m1, t, test, type Lang } from "./helpers";

const PHONE = { width: 390, height: 844 };

const box = (page: Page, lang: Lang = "en") =>
  page.getByRole("searchbox", { name: t(lang, "search.label"), exact: true });
const answer = (page: Page) => page.locator('[data-search="panel"]');
const result = (page: Page) => page.locator('[data-search="link"]');

/** Types as a reader does, letter by letter. */
const type = (page: Page, text: string, lang: Lang = "en") =>
  box(page, lang).pressSequentially(text, { delay: 15 });

for (const [lang, text, group] of [
  ["en", "pensioners", "pensioners/pensioners"],
  ["el", "συνταξιούχοι", "pensioners/pensioners"],
  ["en", "synta3iouxoi enoikiastes", "tenure/renter"],
  ["en", "rente", "tenure/renter"],
] as const)
  test(
    `${lang}: "${text}" finds Explore with its group`,
    gwt({
      id: "PW-SEARCH-001",
      title: "typing names the page that answers, with nothing to press",
      given: "a page with the header's search box",
      when: "a group is typed in English, Greek or Greeklish, whole or in part",
      then: [
        "a link to Explore with that group chosen shows below the box",
        "the link is in the page's language and names the group",
      ],
    }),
    async ({ page }) => {
      await page.goto(`/${lang}/about/`);
      await type(page, text, lang);
      await expect(result(page)).toBeVisible();
      await expect(result(page)).toContainText(`${t(lang, "nav.explore")}: `);
      await expect(result(page)).toContainText(t(lang, `group.${group}`));
      const href = new URL((await result(page).getAttribute("href"))!, page.url());
      expect(href.pathname).toBe(m1(lang, "explore/"));
      expect(href.searchParams.get("groups")).toContain(group);
    },
  );

test(
  "Enter opens the page found, with its settings made",
  gwt({
    id: "PW-SEARCH-002",
    given: "the About page",
    when: "renters is typed and Enter is pressed at once",
    then: ["Explore opens", "renters are the one group chosen"],
  }),
  async ({ page, coverage }) => {
    await page.goto("/en/about/");
    const loaded = page.waitForResponse("**/search/en.json");
    await box(page).focus();
    await loaded;
    await box(page).fill("renters");
    await expect(result(page)).toBeVisible();
    await coverage.flush();
    await box(page).press("Enter");
    await expect(page).toHaveURL(/\/en\/gr\/inflation-by-group\/explore\/\?groups=tenure%2Frenter/);
    await expect(page.locator('[data-group][aria-pressed="true"]')).toHaveCount(1);
  },
);

for (const [key, text] of [
  ["product", "price of bread"],
  ["region", "inflation in Athens"],
  ["period", "inflation 1995"],
  ["group", "students"],
] as const)
  test(
    `"${text}" gets the closest page and the reason`,
    gwt({
      id: "PW-SEARCH-003",
      title: "a page that only comes near says why, and Enter doesn't rush past it",
      given: "a search the site can only come near: one product, a region, an early year, a group",
      when: ["it is typed", "Enter is pressed"],
      then: [
        "the reason shows, and that the link is the closest page",
        "Enter moves to the link and stays on the page, so the reason is read first",
      ],
    }),
    async ({ page }) => {
      await page.goto("/en/about/");
      await type(page, text);
      await expect(answer(page)).toContainText(
        `${t("en", `search.${key}`)} ${t("en", "search.closest")}`,
      );
      await box(page).press("Enter");
      await expect(result(page)).toBeFocused();
      await expect(page).toHaveURL(/\/en\/about\/$/);
    },
  );

for (const lang of LANGS)
  test(
    `${lang}: another country gets the list of countries, not a page about Greece`,
    gwt({
      id: "PW-SEARCH-004",
      title: "another country gets the list of countries, not a page about Greece",
      given: "a page in each language",
      when: "inflation in Cyprus is typed",
      then: [
        "it says there is nothing on that country, by its name in the page's language",
        "it links the countries covered, and no page about Greece",
      ],
    }),
    async ({ page }) => {
      await page.goto(`/${lang}/about/`);
      await type(page, lang === "en" ? "inflation in cyprus" : "πληθωρισμός στην Κύπρο", lang);
      const country = lang === "en" ? "Cyprus" : "Κύπρος";
      await expect(answer(page)).toContainText(t(lang, "search.country", { country }));
      await expect(
        answer(page).getByRole("link", { name: t(lang, "search.countries.link") }),
      ).toHaveAttribute("href", `/${lang}/countries/`);
      await expect(result(page)).toBeHidden();
    },
  );

test(
  "a year that changes nothing is given back as not used",
  gwt({
    id: "PW-SEARCH-005",
    given: "the About page",
    when: "inflation 2022 is typed",
    then: ["Explore is offered", "a line says 2022 wasn't used"],
  }),
  async ({ page }) => {
    await page.goto("/en/about/");
    await type(page, "inflation 2022");
    await expect(result(page)).toBeVisible();
    await expect(answer(page)).toContainText(t("en", "search.unused", { text: "2022" }));
  },
);

test(
  "nothing found: ways on, and an email only the reader can send",
  gwt({
    id: "PW-SEARCH-006",
    given: "the About page",
    when: "words the site knows nothing about are typed",
    then: [
      "it says no page was found, and links the topics and the glossary",
      "the email link opens a message to the project with the search as its subject",
    ],
  }),
  async ({ page }) => {
    await page.goto("/en/about/");
    await type(page, "zebra & co");
    await expect(
      answer(page).getByRole("link", { name: t("en", "search.nothing.topics") }),
    ).toHaveAttribute("href", "/en/topics/");
    await expect(
      answer(page).getByRole("link", { name: t("en", "search.nothing.glossary") }),
    ).toHaveAttribute("href", "/en/glossary/");
    const mail = answer(page).getByRole("link", { name: t("en", "search.mail") });
    await expect(mail).toHaveAttribute(
      "href",
      `mailto:support@traceconomics.com?subject=${encodeURIComponent(`${t("en", "search.label")}: zebra & co`)}`,
    );
  },
);

test(
  "the word list is fetched when the box is first used, and once",
  gwt({
    id: "PW-SEARCH-007",
    given: "the home page, fully loaded",
    when: ["nothing is touched", "the box is used, left and used again"],
    then: ["no word list has been requested", "it is requested once"],
  }),
  async ({ page }) => {
    const lists: string[] = [];
    page.on("request", (r) => {
      if (r.url().includes("/search/")) lists.push(new URL(r.url()).pathname);
    });
    await page.goto("/en/", { waitUntil: "networkidle" });
    expect(lists).toEqual([]);
    await type(page, "rent");
    await expect(result(page)).toBeVisible();
    await page.getByRole("link", { name: t("en", "nav.about") }).focus();
    await box(page).focus();
    await expect(result(page)).toBeVisible();
    expect(lists).toEqual(["/search/en.json"]);
  },
);

test.describe("when the word list doesn't load", () => {
  // The refused request is logged by the browser; that is the case being tested.
  test.use({ allowErrors: [/Failed to load resource/] });

  test(
    "the box says so, and trying again works",
    gwt({
      id: "PW-SEARCH-008",
      title: "a word list that doesn't load is said, and can be tried again",
      given: "a page whose word list fails to load the first time",
      when: ["a search is typed", "Try again is pressed"],
      then: ["the box says search didn't load", "the search typed is answered"],
    }),
    async ({ page }) => {
      await page.route("**/search/en.json", (route) => route.abort(), { times: 1 });
      const failed = answer(page).getByText(t("en", "search.failed"));
      await page.goto("/en/about/");
      await box(page).focus();
      await expect(failed).toBeVisible();
      await page.route("**/search/en.json", (route) => route.abort(), { times: 1 });
      await box(page).fill("rent");
      await expect(failed).toBeVisible();
      await answer(page)
        .getByRole("button", { name: t("en", "chart.retry") })
        .click();
      await expect(result(page)).toBeVisible();
      await expect(failed).toBeHidden();
    },
  );
});

test(
  "by keyboard: Tab reaches the answer, Escape closes it and keeps the text",
  gwt({
    id: "PW-SEARCH-009",
    given: "a search with its answer shown, on a wide screen",
    when: ["Tab is pressed", "focus goes back to the box and Escape is pressed"],
    then: [
      "the link found has the focus",
      "the answer closes, the text typed stays and so does the focus",
    ],
  }),
  async ({ page }) => {
    await page.goto("/en/about/");
    await type(page, "pensioners");
    await expect(result(page)).toBeVisible();
    await page.keyboard.press("Tab");
    await expect(result(page)).toBeFocused();
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Escape");
    await expect(answer(page)).toBeHidden();
    await expect(box(page)).toHaveValue("pensioners");
    await expect(box(page)).toBeFocused();
  },
);

test(
  "a click elsewhere closes the answer",
  gwt({
    id: "PW-SEARCH-010",
    given: "a search with its answer shown over the page, on a wide screen",
    when: "the page's title is clicked",
    then: "the answer closes",
  }),
  async ({ page }) => {
    await page.goto("/en/about/");
    await type(page, "pensioners");
    await expect(answer(page)).toBeVisible();
    await page.getByRole("heading", { level: 1 }).click();
    await expect(answer(page)).toBeHidden();
  },
);

test(
  "a screen reader is told the answer once, when the typing stops",
  gwt({
    id: "PW-SEARCH-011",
    given: "the About page, with a record of everything the box's status says",
    when: "price of bread is typed letter by letter",
    then: "the status says one sentence: the reason and the page's name",
  }),
  async ({ page }) => {
    await page.goto("/en/about/");
    const status = page.locator('[data-search="status"]');
    await status.evaluate((el) => {
      const said: string[] = [];
      Object.assign(window, { said });
      new MutationObserver(() => {
        if (el.textContent) said.push(el.textContent);
      }).observe(el, { childList: true, characterData: true, subtree: true });
    });
    await type(page, "price of bread");
    await expect(status).toContainText(t("en", "search.product"));
    const said = await page.evaluate(() => (window as unknown as { said: string[] }).said);
    expect(said).toEqual([
      `${t("en", "search.product")} ${t("en", "search.closest")} ${await result(page).textContent()}`,
    ]);
  },
);

test.describe("on a phone", () => {
  test.use({ viewport: PHONE });

  test(
    "the box is the menu's first item, and its answer pushes the menu down",
    gwt({
      id: "PW-SEARCH-012",
      title: "on a phone the box is the menu's first item, and its answer sits in the menu",
      given: "the About page at phone width",
      when: ["the menu is opened and Tab is pressed", "pensioners is typed"],
      then: [
        "the box is out of sight before the menu opens, and is the first thing reached in it",
        "the answer shows between the box and the menu's first link, covering neither",
      ],
    }),
    async ({ page }) => {
      await page.goto("/en/about/");
      await expect(box(page)).toBeHidden();
      await page.getByRole("button", { name: t("en", "nav.menu") }).click();
      await page.keyboard.press("Tab");
      await expect(box(page)).toBeFocused();
      await type(page, "pensioners");
      await expect(result(page)).toBeVisible();
      const home = page.locator("#site-menu").getByRole("link", { name: t("en", "nav.home") });
      const [field, link, first] = await Promise.all(
        [box(page), result(page), home].map(async (l) => (await l.boundingBox())!),
      );
      expect(link.y).toBeGreaterThanOrEqual(field.y + field.height);
      expect(first.y).toBeGreaterThanOrEqual(link.y + link.height);
    },
  );
});

for (const lang of LANGS)
  for (const width of [320, 360, 700, 900, 1280])
    test(
      `${lang}, ${width}px: the box and its longest answer fit`,
      gwt({
        id: "PW-SEARCH-013",
        title: "the box and its answer fit at every width, in each language",
        given:
          "a page at a width from a small phone to a desktop, the narrowest wide layout included",
        when: "a search with a long answer is typed",
        then: ["the page doesn't scroll sideways", "on a wide screen the menu stays on one line"],
      }),
      async ({ page }) => {
        await page.setViewportSize({ width, height: 800 });
        await page.goto(`/${lang}/about/`);
        if (width < 900)
          await page.getByRole("button", { name: t(lang, "nav.menu"), exact: true }).click();
        await type(page, "families 2022", lang);
        await expect(result(page)).toBeVisible();
        const sideways = () =>
          page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(await sideways()).toBeLessThanOrEqual(0);
        const row = (await page.locator("#site-menu > ul").boundingBox())!;
        const field = (await box(page, lang).boundingBox())!;
        if (width >= 900) expect(row.height).toBeLessThanOrEqual(field.height);
      },
    );

for (const scheme of ["light", "dark"] as const)
  for (const text of ["price of bread 2022", "zebra"])
    test.describe(scheme, () => {
      test.use({ colorScheme: scheme });
      test(
        `the open answer passes the accessibility check: ${text}`,
        gwt({
          id: "PW-SEARCH-014",
          title: "the open answer passes the accessibility check, in light and dark mode",
          given: "the About page, in light or dark mode",
          when: "a search is typed that finds the closest page, or nothing",
          then: "a check against the WCAG 2.2 AA rules finds no problem in the box or its answer",
        }),
        async ({ page }) => {
          await page.goto("/en/about/");
          await type(page, text);
          await expect(answer(page)).toBeVisible();
          const { violations } = await new AxeBuilder({ page })
            .include("[data-page-search]")
            .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
            .analyze();
          expect(violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
        },
      );
    });
