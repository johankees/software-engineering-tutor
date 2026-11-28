// Draw every Mermaid diagram in a directory (*.mmd) to an SVG file (*.svg).
//
// The site draws diagrams in the reader's browser; an ebook needs them
// drawn up front. This script uses headless Chrome with the mermaid package.
// The Chrome build is the one puppeteer-core is tested with; it is
// downloaded once into .cache/browsers.
//
// Usage: bun scripts/render_mermaid.mjs <dir>

import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { Browser, computeExecutablePath, install } from "@puppeteer/browsers";
import puppeteer from "puppeteer-core";
import { PUPPETEER_REVISIONS } from "puppeteer-core/internal/revisions.js";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const dir = process.argv[2];
if (!dir) throw new Error("usage: render_mermaid.mjs <dir>");

const browser = Browser.CHROMEHEADLESSSHELL;
const buildId = PUPPETEER_REVISIONS[browser];
const cacheDir = path.join(root, ".cache/browsers");
await install({ browser, buildId, cacheDir });
const chrome = await puppeteer.launch({ executablePath: computeExecutablePath({ browser, buildId, cacheDir }) });

try {
  const page = await chrome.newPage();
  await page.addScriptTag({ path: path.join(root, "node_modules/mermaid/dist/mermaid.min.js") });
  await page.evaluate(() =>
    globalThis.mermaid.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      theme: "neutral",
      // Ebook readers render HTML in <foreignObject> badly or not at all.
      htmlLabels: false,
      // A generic font: the reader's sans-serif replaces Chrome's at the same size.
      fontFamily: "sans-serif",
    }),
  );
  const files = (await readdir(dir)).filter((f) => f.endsWith(".mmd")).sort();
  const failed = [];
  for (const file of files) {
    // Gantt charts mark today's date: meaningless in a book, and it makes
    // builds differ. Mermaid turns it off only with a statement in the chart.
    const source = (await readFile(path.join(dir, file), "utf8")).replace(/^(\s*gantt\b.*)$/m, "$1\n    todayMarker off");
    try {
      const svg = await page.evaluate(async (source) => {
        // Some diagrams use random ids (git graph commits). A fixed seed per
        // diagram gives the same SVG on every build.
        let seed = 1;
        Math.random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
        const { svg } = await globalThis.mermaid.render("diagram", source);
        // Mermaid writes HTML; EPUB needs XML. Parse it as HTML, write it as XML.
        const box = document.createElement("div");
        box.innerHTML = svg;
        return new XMLSerializer().serializeToString(box.firstElementChild);
      }, source);
      await writeFile(path.join(dir, file.replace(/\.mmd$/, ".svg")), svg);
    } catch (err) {
      failed.push(`${file}: ${err.message.split("\n").slice(0, 4).join("\n")}`);
    }
  }
  if (failed.length) {
    console.error(`ebook: ${failed.length} of ${files.length} diagrams failed:\n\n${failed.join("\n\n")}`);
    process.exitCode = 1;
  } else {
    console.log(`ebook: drew ${files.length} diagrams`);
  }
} finally {
  await chrome.close();
}
