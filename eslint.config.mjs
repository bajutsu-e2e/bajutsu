// ESLint flat config for the serve Web UI's vanilla JS (BE-0129).
//
// A proportionate guardrail for the serve UI's JavaScript — `bajutsu/templates/serve.*.mjs`,
// build-step-free browser code split into section files (BE-0202), now native ES modules
// (BE-0247): each `import`s what it needs and `export`s its public surface. It enables only
// high-signal, low-noise rules that catch real bugs (a duplicated object key, a reassigned
// const, unreachable code, an accidental assignment in a condition, an undeclared name)
// without a build step. The component render functions gained node-run unit tests in
// `tests/serve/test_catalog_runtime.py` (BE-0560 unit 7), so no test-framework deferral
// remains here either.
//
// Deliberately narrow:
//   - `no-unused-vars` is off — the UI exposes many top-level functions reached only from inline
//     HTML handlers, which would read as false positives.
//   - `no-undef` is on (BE-0560 unit 7). BE-0247 made each file's cross-module inputs explicit
//     `import`s, so the only undeclared names left are the browser globals the modules use.
//     Those are hand-declared in BROWSER_GLOBALS below — the list is what the covered code
//     actually references — instead of pulling the `globals` npm package, and with it a node
//     toolchain dependency, into this Python repo.

// The browser + ES globals the covered files reference as bare names, each read-only: the
// modules may read them but never assign to them. Hand-maintained alongside the code.
// Nothing runs this config automatically: `make lint-js` invokes eslint only when it is
// already installed, and CI runs no node toolchain, so `no-undef` is a local extra a
// developer runs by hand — a new bare global a module starts using fails that manual run
// until it is declared here, and the list can rot silently in between.
const BROWSER_GLOBALS = {
  AbortController: "readonly",
  Blob: "readonly",
  CSS: "readonly",
  CSSMediaRule: "readonly",
  CustomEvent: "readonly",
  DOMParser: "readonly",
  Event: "readonly",
  EventSource: "readonly",
  MutationObserver: "readonly",
  TextDecoder: "readonly",
  URL: "readonly",
  URLSearchParams: "readonly",
  alert: "readonly",
  confirm: "readonly",
  crypto: "readonly",
  document: "readonly",
  fetch: "readonly",
  getComputedStyle: "readonly",
  history: "readonly",
  localStorage: "readonly",
  location: "readonly",
  matchMedia: "readonly",
  navigator: "readonly",
  prompt: "readonly",
  sessionStorage: "readonly",
  clearTimeout: "readonly",
  setInterval: "readonly",
  setTimeout: "readonly",
  window: "readonly",
};

const STRUCTURAL_RULES = {
  "no-dupe-keys": "error",
  "no-dupe-args": "error",
  "no-const-assign": "error",
  "no-unreachable": "error",
  "no-cond-assign": ["error", "always"],
  "no-func-assign": "error",
  "use-isnan": "error",
  "valid-typeof": "error",
  "no-undef": "error",
};

export default [
  {
    files: ["bajutsu/templates/serve.*.mjs"],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "module",
      globals: BROWSER_GLOBALS,
    },
    rules: STRUCTURAL_RULES,
  },
];
