// The header's search box: what is typed is matched to a page in the browser, as it is typed. The
// word list is fetched when the box is first used; after that nothing is sent anywhere. What is
// typed goes into no request, address or storage. "Suggest it by email" opens the reader's own mail
// program with the search as the subject, and only they can send it.

import { fill, type Lang } from "../lib/format";
import { PageSearch, type Shown, type Why } from "../lib/pagefinder/search";
import type { WordList } from "../lib/pagefinder/types";

interface Config {
  lang: Lang;
  list: string; // the word list's address
  mail: string; // the project's public email address
  text: Record<Exclude<Why, "near" | "nothing"> | "closest" | "unused" | "label", string>;
}

// An answer waits for a short pause in the typing; "No page found" for a longer one, so it never
// shows in the middle of a word; the screen reader's sentence for the longest, so it isn't read
// out after every letter.
const ANSWER_MS = 250;
const NOTHING_MS = 1000;
const SAY_MS = 1200;

// English puts "the" before some names ("Nothing on the Netherlands").
const THE = new Set(["EU", "EZ", "GB", "NL", "US"]);

export function startPageSearch(root: HTMLElement): void {
  const cfg = JSON.parse(root.dataset.pageSearch!) as Config;
  const $ = <T extends HTMLElement>(role: string) =>
    root.querySelector<T>(`[data-search="${role}"]`)!;
  const input = $<HTMLInputElement>("input");
  const panel = $("panel");
  const link = $<HTMLAnchorElement>("link");
  const mail = $<HTMLAnchorElement>("mail");
  const wide = matchMedia("(width >= 900px)");

  let search: PageSearch | null = null;
  let loading: Promise<void> | null = null;
  let failed = false;
  let timers: number[] = [];

  const countryName = (code: string) => {
    const name = new Intl.DisplayNames([cfg.lang], { type: "region" }).of(code) ?? code;
    return cfg.lang === "en" && THE.has(code) ? `the ${name}` : name;
  };

  const message = ({ why, country, link }: Shown): string => {
    if (why === undefined || why === "nothing") return "";
    if (why === "country") return fill(cfg.text.country, { country: countryName(country ?? "") });
    const reason = why === "near" ? "" : cfg.text[why];
    return (link ? `${reason} ${cfg.text.closest}` : reason).trim();
  };
  const part = (role: string, on: boolean) => ($(role).hidden = !on);
  const write = (role: string, text: string) => {
    $(role).textContent = text;
    part(role, text !== "");
  };

  const draw = (shown: Shown | null) => {
    panel.hidden = !shown && !failed;
    part("failed", failed);
    link.hidden = !shown?.link;
    if (shown?.link) {
      link.href = shown.link.href;
      link.textContent = `${shown.link.label} →`;
    }
    write("message", shown ? message(shown) : "");
    write("unused", (shown?.unused ?? []).map((y) => fill(cfg.text.unused, { text: y })).join(" "));
    part("countries", shown?.why === "country");
    part("nothing", shown?.why === "nothing");
    if (shown?.why === "nothing")
      mail.href = `mailto:${cfg.mail}?subject=${encodeURIComponent(`${cfg.text.label}: ${input.value.trim()}`)}`;
  };

  /** The panel's text for a screen reader, once the typing has stopped. */
  const say = () => {
    // innerText: only what is shown, and the lines kept apart.
    const text = panel.innerText.replace(/\s+/g, " ").trim();
    $("status").textContent = panel.hidden ? "" : text;
  };

  const load = () => {
    if (search || loading) return loading;
    failed = false;
    loading = fetch(cfg.list)
      .then(async (r) => {
        if (!r.ok) throw new Error(String(r.status));
        search = new PageSearch((await r.json()) as WordList, cfg.lang);
      })
      .catch(() => {
        failed = true;
      })
      .finally(() => {
        loading = null;
        if (failed) draw(null);
        else typed();
      });
    return loading;
  };

  const stop = () => {
    for (const t of timers) clearTimeout(t);
    timers = [];
  };
  const typed = () => {
    stop();
    $("status").textContent = "";
    if (!input.value.trim()) return draw(null);
    if (!search) return void load();
    const finder = search;
    timers.push(
      window.setTimeout(() => {
        const shown = finder.show(input.value);
        if (shown?.why !== "nothing") return draw(shown);
        timers.push(window.setTimeout(() => draw(shown), NOTHING_MS - ANSWER_MS));
      }, ANSWER_MS),
      window.setTimeout(say, SAY_MS),
    );
  };

  input.addEventListener("focus", () => {
    void load();
    if (input.value.trim() && panel.hidden) typed();
  });
  input.addEventListener("input", typed);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !panel.hidden && wide.matches) {
      // Closes the answer and keeps what was typed; the browser's own Escape would clear it.
      e.preventDefault();
      stop();
      panel.hidden = true;
    }
    if (e.key !== "Enter" || e.isComposing || !search) return;
    stop();
    const shown = search.show(input.value);
    draw(shown);
    say();
    // Straight to the page only when it is the answer. Near it, the reader sees why first.
    if (shown?.link && !shown.why && !shown.unused.length) link.click();
    else if (shown?.link) link.focus();
  });
  $("retry").addEventListener("click", () => {
    void load();
    input.focus();
  });

  // On a wide screen the answer lies over the page, so it closes when the reader moves on. In the
  // phone's menu it stays: closing it would move the menu's items under a finger.
  const leave = (to: EventTarget | null) => {
    if (wide.matches && to instanceof Node && !root.contains(to)) {
      stop();
      panel.hidden = true;
    }
  };
  document.addEventListener("pointerdown", (e) => leave(e.target));
  root.addEventListener("focusout", (e) => leave(e.relatedTarget));

  // First in the phone's menu, last in the wide row: moved in the page itself, so the keyboard's
  // order is the one seen.
  const place = () => {
    const menu = root.parentElement!;
    const focused = root.contains(document.activeElement);
    if (wide.matches) menu.append(root);
    else menu.prepend(root);
    if (focused) input.focus();
  };
  place();
  wide.addEventListener("change", place);
  // Without a script the box can't work, so it stays hidden until now.
  root.hidden = false;
}
