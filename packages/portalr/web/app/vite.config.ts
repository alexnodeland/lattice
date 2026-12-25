import { fileURLToPath } from "node:url";
import { notices, readPolicy } from "@portalr/notices";
import { sandboxPage } from "@portalr/ui/sandbox";
import tailwindcss from "@tailwindcss/vite";
import { tanstackRouter } from "@tanstack/router-plugin/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { absent, lean, onlyWithAddOn, preloadsOnlyNew, RAW_HTML } from "../ui/bundle-checks";
import { excalidraw } from "./excalidraw";

/**
 * Where the app's routes are, and the route tree TanStack Router generates from them, which is
 * committed: the plugin writes it, and `src/routes.test.ts` fails if it drifts. Its own notice
 * heads it, in place of a header that turns the typecheck off for the file, which passes it.
 */
export const ROUTES = {
  target: "react" as const,
  routesDirectory: "./src/routes",
  generatedRouteTree: "./src/routeTree.gen.ts",
  routeTreeFileHeader: [],
};

/**
 * The native files' add-on and what only it holds (portalr ADR-0044): the parts that draw a
 * native file, its check-out and editor's frame, and ui's pages, page viewer and sheets.
 */
const NATIVE_FILES = new RegExp(
  [
    ...["on-demand[\\/]files", "native-file", "native-inline", "native-proposal"],
    ...["check-out", "editor-frame"],
  ]
    .map((name) => String.raw`[\\/]app[\\/]src[\\/]${name}\.tsx$`)
    .concat(String.raw`[\\/]ui[\\/]src[\\/](file-pages|file-preview)\.tsx$`)
    .join("|"),
);

/** The recorder's add-on and rrweb, which only it holds (portalr ADR-0077). */
const REPLAY = new RegExp(
  [
    String.raw`[\\/]app[\\/]src[\\/]on-demand[\\/]replay\.ts$`,
    String.raw`[\\/]node_modules[\\/](rrweb|rrweb-snapshot|rrdom|@rrweb)[\\/]`,
  ].join("|"),
);

// portalr's router serves the built UI at /portalr/app/, from the Python package, whose wheel
// carries it (lattice RFC-0002). In development, Vite's server sends everything else to the
// application, at PORTALR_APP_URL, so the UI shares its origin as it does when served.
const application = process.env.PORTALR_APP_URL ?? "http://localhost:8000";

/** Where portalr's router serves the app, which Excalidraw's faces are found under too. */
const BASE = "/portalr/app/";

export default defineConfig({
  base: BASE,
  // Streamdown's `rehype-raw`, which portalr never passes it, is built as nothing (portalr ADR-0040).
  resolve: {
    alias: { "rehype-raw": fileURLToPath(new URL("../ui/src/rehype-raw.ts", import.meta.url)) },
  },
  // Each route is a chunk of its own, loaded when it is first visited.
  plugins: [
    // Excalidraw, as the canvas add-on needs it and nothing more (portalr ADR-0072).
    excalidraw(BASE),
    tanstackRouter({ ...ROUTES, autoCodeSplitting: true }),
    react(),
    tailwindcss(),
    preloadsOnlyNew(),
    // The diff library is the file views' and proposals', never the first page's.
    lean(/[\\/]node_modules[\\/]diff[\\/]/),
    absent(RAW_HTML),
    // Mermaid runs only in the diagrams worker: the canvas holds none of it (lattice RFC-0006).
    absent(
      /[\\/]node_modules[\\/](mermaid|@excalidraw[\\/]mermaid-to-excalidraw|pica|image-blob-reduce)[\\/]/,
    ),
    // A native file's parts are the native files' add-on's, never a route's (portalr ADR-0044).
    onlyWithAddOn(NATIVE_FILES),
    // rrweb is session replay's add-on's alone: loaded after a person's yes, never with a page.
    onlyWithAddOn(REPLAY),
    // The licences of the packages bundled, beside the UI (portalr ADR-0033).
    notices({ ui: "app", policy: readPolicy(new URL("../notices/policy.json", import.meta.url)) }),
    // The page mini apps run in, served on the apps' origin alone (portalr ADR-0051).
    sandboxPage(
      fileURLToPath(new URL("../../src/portalr/static/sandbox/index.html", import.meta.url)),
    ),
  ],
  // ui's public files, such as the script that sets the scheme before the first paint.
  publicDir: "../ui/public",
  // The manifest says which chunk each import is, which the size check reads (portalr ADR-0044).
  build: { outDir: "../../src/portalr/static/app", emptyOutDir: true, manifest: true },
  server: { proxy: { "^/(?!portalr/app/)": application } },
});
