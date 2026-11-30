// js-yaml ships no types. Only what the site's scripts call, with what a parse gives typed as
// `unknown`: the file's shape is the caller's to check.
declare module "js-yaml" {
  export function load(text: string): unknown;
  const yaml: { load: typeof load };
  export default yaml;
}
