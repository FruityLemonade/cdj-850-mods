// SPDX-License-Identifier: GPL-2.0-or-later
// Screenshots of the patcher page, to look at before a change goes out:
//
//     python3 build.py --preview
//     node tools/site_shots.cjs OUTPUT_FOLDER
//
// For a desktop, a tablet and a phone width it saves the whole page and the
// patch step of the development build (with its warnings). It fails if the page
// is wider than the window or logs an error. Needs Playwright with Chromium.
// No firmware: a stand-in file takes the place of the original update.
const crypto = require("crypto"), fs = require("fs"), http = require("http"), path = require("path");
const { chromium } = require("playwright");

const dist = path.join(__dirname, "..", "dist"), out = process.argv[2];
if (!out || !fs.existsSync(path.join(dist, "index.html"))) {
  console.error("Run python3 build.py --preview, then: node tools/site_shots.cjs OUTPUT_FOLDER");
  process.exit(2);
}
const types = { ".html": "text/html", ".mjs": "text/javascript", ".css": "text/css", ".webp": "image/webp", ".woff2": "font/woff2" };
const standIn = Buffer.alloc(0x200000, 1);
standIn.fill(0, 0x60000, 0x60020);
standIn.write("CDJ-850 MAIN", 0x60000);
standIn.write("1.13", 0x60010);
const hash = crypto.createHash("sha256").update(standIn).digest("hex");

const server = http.createServer((request, response) => {
  const name = path.normalize(decodeURIComponent(request.url.split("?")[0])).replace(/\/$/, "/index.html");
  const file = path.join(dist, name);
  if (!file.startsWith(dist + path.sep) || !fs.existsSync(file)) return response.writeHead(404).end();
  let body = fs.readFileSync(file);
  if (name.endsWith("/stock.mjs")) body = body.toString().replace(/"stockHash": "\w+"/, `"stockHash": "${hash}"`);
  response.writeHead(200, { "content-type": types[path.extname(file)] ?? "application/octet-stream" }).end(body);
});

async function main() {
  fs.mkdirSync(out, { recursive: true });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  const browser = await chromium.launch();
  const problems = [];
  for (const [name, width] of [["desktop", 1280], ["tablet", 760], ["phone", 390]]) {
    const page = await browser.newPage({ viewport: { width, height: 850 }, reducedMotion: "reduce" });
    page.on("pageerror", (error) => problems.push(`${name}: ${error}`));
    page.on("console", (message) => message.type() === "error" && problems.push(`${name}: ${message.text()}`));
    await page.goto(`http://127.0.0.1:${server.address().port}/`, { waitUntil: "networkidle" });
    const extra = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    if (extra > 0) problems.push(`${name}: the page is ${extra} px too wide`);
    await page.screenshot({ path: path.join(out, `${name}-page.png`), fullPage: true });
    await page.check("#build-development", { force: true });
    await page.click("#to-file");
    await page.setInputFiles("#firmware", { name: "C850MAIN.UPD", mimeType: "application/octet-stream", buffer: standIn });
    await page.waitForSelector("#build:visible");
    await page.locator("#patcher").screenshot({ path: path.join(out, `${name}-patch-step.png`) });
    await page.close();
  }
  await browser.close();
  server.close();
  console.log(problems.length ? problems.join("\n") : `No errors, nothing too wide. Now look at the pictures in ${out}`);
  process.exitCode = problems.length ? 1 : 0;
}
main().catch((error) => { console.error(error); process.exit(1); });
