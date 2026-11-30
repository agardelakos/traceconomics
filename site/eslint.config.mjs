// Likely bugs in the site's code, not style (style is Prettier's): the three recommended sets only,
// typescript-eslint's with type information, so it can see values typed `any` and promises left
// unhandled. Add rules one at a time, each in its own change. An exception names its reason:
// `// eslint-disable-next-line <rule> -- <reason>`.
import js from "@eslint/js";
import astro from "eslint-plugin-astro";
import tseslint from "typescript-eslint";

// Named apart from the sets above: it switches the typed rules off where types can't be had, so the
// list of rule sets the wiki reads from this file leaves it out.
const { disableTypeChecked } = tseslint.configs;

export default [
  {
    // Generated or served as written; never linted. `.wrangler/` holds what `wrangler dev` bundles
    // for the local host tests.
    ignores: [
      "dist/",
      "coverage/",
      "public/",
      ".astro/",
      ".wrangler/",
      "test-results/",
      "playwright-report/",
    ],
  },
  js.configs.recommended,
  // The type-checked set includes the plain recommended one.
  ...tseslint.configs.recommendedTypeChecked,
  ...astro.configs.recommended,
  {
    // Types come from tsconfig.json, which covers the .ts, .mjs and .astro files alike; for .astro
    // files the Astro parser hands the frontmatter and the template's expressions to TypeScript's.
    // `astro:content`'s types are generated, not kept in the repository: `npm run lint` runs
    // `astro sync` first, or every read of a content collection would be typed `any`.
    languageOptions: {
      parserOptions: {
        projectService: true,
        tsconfigRootDir: import.meta.dirname,
        extraFileExtensions: [".astro"],
      },
    },
  },
  {
    // astro-eslint-parser has no project service: it asks for the tsconfig.json by `project` and
    // hands TypeScript a temporary .tsx copy of the file (deleted after parsing).
    files: ["**/*.astro"],
    languageOptions: { parserOptions: { projectService: false, project: true } },
    rules: {
      // Astro types every template element as `any` (`astroHTML.JSX.Element`), so each
      // `items.map((x) => <li>…</li>)` "returns any": the rule can't tell a template from a value.
      "@typescript-eslint/no-unsafe-return": "off",
    },
  },
  {
    // A <script> in an .astro file reaches ESLint as a virtual file (`Page.astro/0_0.ts`) that
    // exists on no disk, so TypeScript can't type it (its imports would resolve from a folder that
    // isn't there). Most of them only start the browser code in src/scripts/, which is checked with
    // types where it lives; the rest keep the rules that need no types.
    files: ["**/*.astro/*.ts"],
    ...disableTypeChecked,
  },
  {
    // The .mjs files are Node scripts (build, checks, reports); ESLint can't tell. The Node globals
    // they use, named here rather than through another dependency. Add one when a script needs it.
    files: ["**/*.mjs"],
    languageOptions: { globals: { console: "readonly", process: "readonly", URL: "readonly" } },
  },
  {
    // `const { dropped: _, ...rest } = obj` is how a key is left out of a copy; the rest is used.
    rules: { "@typescript-eslint/no-unused-vars": ["error", { ignoreRestSiblings: true }] },
  },
  {
    // An exception that no longer silences anything is reported, so stale ones don't pile up.
    linterOptions: { reportUnusedDisableDirectives: "error" },
  },
];
