import stock from "./stock.mjs";

const get = (id) => document.getElementById(id);
const steps = [...document.querySelectorAll(".step")];
const builds = get("builds");
const dropzone = get("dropzone");
const picker = get("firmware");
const pick = get("pick");
const build = get("build");
const download = get("download");
const cheatSheet = get("cheatsheet");
const cheatSheetMeta = get("cheatsheet-meta");
const cheatSheetContent = get("cheatsheet-content");
const cheatSheetPrint = get("cheatsheet-print");
const cheatSheetDownload = get("cheatsheet-download");

const LABEL_OFFSET = 0x60000; // "CDJ-850", then the version at +0x10
const STEP_CHOOSE = 1, STEP_FILE = 2, STEP_PATCH = 3, STEP_INSTALL = 4;

let input = null;
let busy = false;
let fileAttempt = 0;
let downloadUrl = null;
let cheatSheetUrl = null;
let displayedPatchCount = -1;
let chosen = stock.builds[0];

function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

// ---- Page content from patcher.py

const inBuild = (feature, build) => feature.builds.includes(build.id);

function buildCard(option, index) {
  const radio = el("input");
  Object.assign(radio, { type: "radio", name: "build", id: `build-${option.id}`, value: option.id, checked: index === 0 });
  const list = el("ul");
  const base = stock.builds[index - 1];
  if (base) list.append(el("li", "all", `Everything in the ${base.title.toLowerCase()}`));
  const fresh = stock.features.filter((feature) => feature.card && inBuild(feature, option) && !(base && inBuild(feature, base)));
  for (const line of new Set(fresh.map((feature) => feature.card))) list.append(el("li", "", line));
  const card = el("label", "build", el("strong", "", `${option.title} `, el("span", "version", `(${option.version})`)), radio,
    el("span", "badge", option.badge), el("p", "", option.description), list);
  card.dataset.build = option.id;
  return card;
}

function featureRow(feature) {
  const name = el("th", "", el("strong", "", feature.name), el("span", "", feature.what));
  name.scope = "row";
  if (feature.emulatorOnly) name.append(el("span", "emu", "Only run in the emulator so far"));
  if (feature.danger) name.append(el("span", "emu danger", feature.danger));
  if (feature.note) name.append(el("span", "emu", feature.note));
  const use = el("td", "use", feature.use);
  if (feature.switch) use.append(el("span", "utility", `UTILITY: ${feature.switch}`));
  const cells = stock.builds.map((option) => {
    const has = inBuild(feature, option);
    const cell = el("td", has ? "has" : "has no", has ? "✓ Yes" : "No");
    cell.dataset.label = shortTitle(option);
    return cell;
  });
  return el("tr", "", name, use, ...cells);
}

function shortTitle(option) {
  return option.title.replace(/ build$/, "");
}

function featureGroup([title, features]) {
  const columns = el("colgroup", "", el("col"), el("col"), ...stock.builds.map(() => el("col", "has")));
  const heads = ["Feature", "How to use it", ...stock.builds.map(shortTitle)].map((text) => {
    const head = el("th", "", text);
    head.scope = "col";
    return head;
  });
  const table = el("table", "", columns, el("thead", "", el("tr", "", ...heads)),
    el("tbody", "", ...features.map(featureRow)));
  table.setAttribute("aria-label", title);
  return el("div", "group", el("h3", "", title), table);
}

builds.append(...stock.builds.map(buildCard));
const groups = new Map();
for (const feature of stock.features) groups.set(feature.group, [...(groups.get(feature.group) ?? []), feature]);
get("feature-groups").append(...[...groups].map(featureGroup));

// ---- Steps

function show(current, focus = true) {
  for (const step of steps) {
    const number = Number(step.dataset.step);
    const state = number === current ? "active" : number < current ? "done" : "todo";
    step.dataset.state = state;
    step.querySelector(".step-body").hidden = state !== "active";
    if (state === "active") step.setAttribute("aria-current", "step");
    else step.removeAttribute("aria-current");
    const change = step.querySelector(".change");
    if (change) change.hidden = state !== "done";
  }
  get("summary-1").textContent = current > STEP_CHOOSE ? `${chosen.title} ${chosen.version}` : "";
  get("summary-2").textContent = current > STEP_FILE ? `CDJ-850 v${stock.stockVersion}, verified` : "";
  get("summary-3").textContent = current > STEP_PATCH ? "Patched and verified" : "";
  get("to-patch").hidden = !input;
  if (current === STEP_PATCH) preparePatch();
  if (focus) {
    const step = steps[current - 1];
    step.querySelector("h3").focus({ preventScroll: true });
    step.scrollIntoView({ block: "start" });
  }
}

function resetDownload() {
  if (downloadUrl) URL.revokeObjectURL(downloadUrl);
  downloadUrl = null;
  download.removeAttribute("href");
  if (cheatSheetUrl) URL.revokeObjectURL(cheatSheetUrl);
  cheatSheetUrl = null;
  cheatSheetDownload.removeAttribute("href");
  cheatSheetDownload.removeAttribute("download");
  cheatSheetContent.replaceChildren();
  cheatSheetMeta.textContent = "";
  cheatSheet.hidden = true;
}

function preparePatch() {
  const untested = stock.features.filter((feature) => feature.emulatorOnly && inBuild(feature, chosen));
  get("patch-intro").textContent = `The page adds the ${chosen.title.toLowerCase()} mods to your firmware, then checks the result.`;
  const dangers = stock.features.filter((feature) => feature.danger && inBuild(feature, chosen));
  get("risk").textContent = dangers.map((feature) => `${feature.name}: ${feature.danger}. `).join("") + (untested.length
    ? `Only run in the emulator so far, never on a real deck: ${untested.map((feature) => feature.name).join(", ")}. `
    : "") + "The main risk is a crash during playback. If anything goes wrong, you can install Pioneer's original update again. Overall, the risk is similar to any firmware update.";
  get("risk").classList.toggle("calm", !dangers.length && !untested.length);
  get("progress").hidden = true;
  setStatus("");
}

for (const step of steps) {
  step.querySelector(".change")?.addEventListener("click", () => {
    if (busy) return;
    resetDownload();
    show(Number(step.dataset.step));
  });
}
builds.addEventListener("change", () => {
  const id = builds.querySelector("input:checked").value;
  chosen = stock.builds.find((option) => option.id === id);
});
get("to-file").addEventListener("click", () => show(input ? STEP_PATCH : STEP_FILE));
get("to-patch").addEventListener("click", () => show(STEP_PATCH));

// ---- Step 2: the original firmware

// Says what a file that isn't the original update is, as far as its bytes tell.
function explainMismatch(bytes) {
  const wanted = `You need Pioneer's original CDJ-850 v${stock.stockVersion} file, C850MAIN.UPD.`;
  if (bytes[0] === 0x50 && bytes[1] === 0x4b) return "This is the ZIP file. Unzip it first, then add the C850MAIN.UPD inside.";
  const text = (start, length) => String.fromCharCode(...bytes.subarray(start, start + length)).replace(/\0.*$/s, "");
  const found = text(LABEL_OFFSET + 0x10, 4);
  if (!text(LABEL_OFFSET, 16).includes("CDJ-850") || !/^\d\.\d\d$/.test(found)) return `This isn't a CDJ-850 update. ${wanted}`;
  if (found.startsWith("0") || found >= stock.stockVersion) return `This file has already been patched or changed. ${wanted}`;
  return `This file is v${found}. ${wanted}`;
}

async function chooseFile(file) {
  if (!file || busy) return;
  const attempt = ++fileAttempt;
  const error = get("file-error");
  input = null;
  resetDownload();
  error.hidden = true;
  dropzone.dataset.ready = "false";
  get("to-patch").hidden = true;
  get("file-title").textContent = file.name;
  get("file-detail").textContent = "Checking the file…";
  try {
    if (file.size > 0x4000000) throw new Error("This file is too big to be a CDJ-850 update.");
    const buffer = await file.arrayBuffer();
    const hash = await crypto.subtle.digest("SHA-256", buffer);
    const fingerprint = Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("");
    if (attempt !== fileAttempt) return;
    if (fingerprint !== stock.stockHash) throw new Error(explainMismatch(new Uint8Array(buffer)));
    input = buffer;
    dropzone.dataset.ready = "true";
    get("file-detail").textContent = `Original v${stock.stockVersion} firmware, verified`;
    pick.textContent = "Choose another file";
    show(STEP_PATCH);
  } catch (failure) {
    if (attempt !== fileAttempt) return;
    get("file-title").textContent = "Drop C850MAIN.UPD here";
    get("file-detail").textContent = "or choose it from your computer";
    pick.textContent = "Choose file";
    error.textContent = failure.message;
    error.hidden = false;
  }
}

pick.addEventListener("click", () => picker.click());
picker.addEventListener("change", () => {
  chooseFile(picker.files[0]);
  picker.value = "";
});
// A file dropped beside the box must not replace the page.
for (const type of ["dragover", "drop"]) window.addEventListener(type, (event) => event.preventDefault());
dropzone.addEventListener("dragover", () => dropzone.classList.add("dragging"));
dropzone.addEventListener("dragleave", (event) => {
  if (!dropzone.contains(event.relatedTarget)) dropzone.classList.remove("dragging");
});
dropzone.addEventListener("drop", (event) => {
  dropzone.classList.remove("dragging");
  chooseFile(event.dataTransfer.files[0]);
});

// ---- Step 3: patch

function setStatus(message, tone = "") {
  get("status").textContent = message;
  get("status").dataset.tone = tone;
}

function setBusy(value) {
  busy = value;
  build.disabled = value;
  build.textContent = value ? "Patching…" : "Patch firmware";
  for (const change of document.querySelectorAll(".change")) change.disabled = value;
}

build.addEventListener("click", () => {
  if (!input || busy) return;
  const bars = [...get("progress").children];
  let phase = -1;
  let worker;

  function advance() {
    phase += 1;
    bars.forEach((bar, index) => { bar.className = index < phase ? "on" : index === phase ? "now" : ""; });
  }
  function fail(message) {
    worker?.terminate();
    setBusy(false);
    get("progress").hidden = true;
    setStatus(message, "error");
  }
  function finish(output) {
    worker.terminate();
    setBusy(false);
    downloadUrl = URL.createObjectURL(new Blob([output], { type: "application/octet-stream" }));
    download.href = downloadUrl;
    get("ready").textContent = `Your ${chosen.title.toLowerCase()} ${chosen.version} is ready.`;
    get("version-check").textContent = `Ver. ${chosen.version} (${stock.stockVersion})`;
    renderCheatSheet(chosen);
    show(STEP_INSTALL);
    void updatePatchCount("POST");
  }

  setBusy(true);
  get("progress").hidden = false;
  bars.forEach((bar) => { bar.className = ""; });
  setStatus("Starting…");
  try {
    worker = new Worker(new URL("./worker.mjs", import.meta.url), { type: "module" });
    worker.addEventListener("message", ({ data }) => {
      if (data.type === "progress") {
        advance();
        setStatus(data.message);
      } else if (data.type === "done") {
        finish(data.output);
      } else if (data.type === "error") {
        fail(data.message);
      }
    });
    worker.addEventListener("error", () => fail("Could not start the patching engine. Reload the page and try again."));
    const copy = input.slice(0);
    worker.postMessage({ input: copy, build: chosen.id }, [copy]);
  } catch {
    fail("Could not start the patching engine. Reload the page and try again.");
  }
});

// ---- Step 4: build-specific button cheat-sheet

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;",
  })[ch]);
}

function cheatSheetData(option) {
  const isDev = option.id === "development";
  const groups = [
    {
      title: "Playback & browse",
      items: [
        ["TEMPO", "Step through ±6%, ±10%, ±16% and WIDE (±100%) on USB."],
        ["CUE/LOOP CALL ◀ / ▶", "In a loop on USB, halve or double the playing loop."],
        ["BEAT SELECT + LOOP IN", "Turn Quantize on or off without saving (off if UTILITY QUANTIZE is OFF)."],
        ["INFO + rotary selector", "On page 1, zoom the waveform: 2.7 s, 4 s, 8 s, 16 s and whole track."],
        ["BROWSE, tap MENU", "Tap under 1 s in a USB track list to cycle BPM, Key and Default sort."],
      ],
    },
    {
      title: "USBdjLink",
      items: [
        ["USB + PC", "Open the USBdjLink drive list. Press USB or DISC to exit."],
        ["Hold USB STOP (1.5 s)", "Eject a drive when the bridge supports it (Linux)."],
        ["BEAT SELECT + TEMPO", "Turn Beat Sync on or off. Stays on for the next track. A jog nudge drops to Tempo Sync."],
        ["BEAT SELECT + MASTER TEMPO", "While playing, claim or pass Sync Master. PC lights next to USB."],
        ["INFO, page 2", "Show the Beat phase meter while linked."],
      ],
    },
  ];
  if (isDev) {
    groups.push({
      title: "Performance (development build)",
      wide: true,
      items: [
        ["BEAT SELECT + RELOOP", "Arm or disarm Hot Cues (needs UTILITY HOT CUES ON, disarms Jog FX)."],
        ["BEAT 1 / 2 / 4 (Hot Cues on)", "Set an empty slot or jump to it. Hold BEAT 8 + pad to delete."],
        ["BEAT SELECT + LOOP OUT", "Arm or disarm Slip mode (needs UTILITY SLIP MODE ON)."],
        ["Hold BEAT 1 / 2 / 4 / 8 (Slip on)", "Loop roll while playing. Release to land where the track would be."],
        ["Hold REV (0.75 s)", "Momentary slip reverse anytime while playing forward on USB (needs UTILITY SLIP MODE ON)."],
        ["BEAT SELECT + TRACK SEARCH ◀◀ / ▶▶", "Beat Jump by the jump size, or move the whole loop while looping."],
        ["BEAT SELECT + BEAT 1 / 2 / 4 / 8", "Set Beat Jump size: 1, 2, 4 or 8 beats. Press BEAT 8 again for 16 and 32."],
        ["BEAT SELECT + VINYL", "Arm or disarm Jog FX (disarms Hot Cues)."],
        ["BEAT 1 / 2 / 4 / 8 (Jog FX on)", "BEAT 1: JET (CDJ) / BUBBLE (VINYL). BEAT 2: WAH. BEAT 4: ROLL (CDJ, USB) / TRANS (VINYL). BEAT 8: HOLD on or off."],
      ],
    });
  }
  const utility = [
    ["AUTO STANDBY", "ON / OFF (stock setting, must be ON for STANDBY TIME)"],
    ["STANDBY TIME", "20 MIN, 40 MIN, 60 MIN, 120 MIN (default 20 MIN)"],
    ["QUANTIZE", "ON / OFF"],
    ["QUANTIZE SIZE", "1 BEAT, 1/2 BEAT, 1/4 BEAT (when QUANTIZE is ON)"],
    ["BPM DECIMALS", "ON / OFF"],
    ["PHASE METER", "ON / OFF"],
    ["INFO ORDER", "ON / OFF"],
    ["BROWSE MODS", "ON / OFF"],
    ...(isDev ? [
      ["HOT CUES", "ON / OFF"],
      ["SLIP MODE", "ON / OFF"],
    ] : []),
    ["WAVEFORM", "ON / OFF"],
    ["WAVE PLAYHEAD", "LEFT 1/3, CENTER, LEFT (when WAVEFORM is ON)"],
    ["BEAT GRID", "OFF, DECK A, DECK B (saved on the deck, when WAVEFORM is ON)"],
  ];
  return {
    title: "CDJ-850 button cheat-sheet",
    meta: `${option.title} (${option.version}), deck VERSION No. ${option.version} (${stock.stockVersion})`,
    groups,
    utilityNote: "Hold MENU/UTILITY and turn past VERSION No. Press the rotary selector to change. Most settings save on your USB stick (BEAT GRID saves on the deck).",
    utility,
  };
}

function cheatSheetSection(group) {
  const list = el("dl", "cheatsheet-list",
    ...group.items.map(([key, text]) => el("div", "cheatsheet-row", el("dt", "", key), el("dd", "", text))));
  return el("div", group.wide ? "cheatsheet-group wide" : "cheatsheet-group", el("h5", "", group.title), list);
}

function cheatSheetHtml(sheet) {
  const renderRows = (items) => items.map(([key, text]) =>
    `<div class="row"><dt>${escapeHtml(key)}</dt><dd>${escapeHtml(text)}</dd></div>`).join("\n");
  const groupsHtml = sheet.groups.map((group) => `
    <section class="group${group.wide ? " wide" : ""}">
      <h2>${escapeHtml(group.title)}</h2>
      <dl>${renderRows(group.items)}</dl>
    </section>`).join("\n");
  return `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>${escapeHtml(sheet.title)} - ${escapeHtml(sheet.meta)}</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; padding: 24px 18px; background: #fff; color: #15171a; font: 14px/1.42 "Helvetica Neue", Arial, sans-serif; }
    main { max-width: 820px; margin: 0 auto; display: grid; gap: 18px; }
    header { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 8px 16px; padding-bottom: 10px; border-bottom: 2px solid #15171a; }
    h1 { margin: 0; font-size: 1.5rem; line-height: 1.15; }
    .meta { margin: 4px 0 0; color: #4b5058; font-size: .92rem; }
    .print-btn { padding: 8px 16px; border: 2px solid #15171a; border-radius: 7px; background: #fff; color: #15171a; font: inherit; font-weight: 700; cursor: pointer; }
    .print-btn:hover { background: #eceef1; }
    .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px 24px; }
    .group { display: grid; gap: 6px; align-content: start; break-inside: avoid; }
    .group.wide { grid-column: 1 / -1; }
    h2 { margin: 0; font-size: .86rem; letter-spacing: .04em; text-transform: uppercase; color: #4b5058; border-bottom: 1.5px solid #15171a; padding-bottom: 3px; }
    .note { margin: 0; font-size: .85rem; color: #4b5058; }
    dl { margin: 0; }
    .row { display: grid; grid-template-columns: minmax(0, 42%) minmax(0, 1fr); gap: 3px 10px; padding: 5px 0; border-top: 1px solid #d3d6db; }
    .row:first-child { border-top: 0; }
    dt { font-weight: 700; overflow-wrap: anywhere; }
    dd { margin: 0; color: #363b42; overflow-wrap: anywhere; }
    .utility dl { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 22px; }
    .utility .row { grid-template-columns: auto minmax(0, 1fr); }
    .utility .row:nth-child(2) { border-top: 0; }
    .utility dt { font-family: ui-monospace, "SFMono-Regular", Consolas, monospace; font-size: .9em; }
    @media (max-width: 640px) {
      .grid, .utility dl, .row, .utility .row { grid-template-columns: minmax(0, 1fr); }
      .utility .row:nth-child(2) { border-top: 1px solid #d3d6db; }
      .print-btn { width: 100%; }
    }
    @media print {
      @page { margin: 11mm; size: auto; }
      body { padding: 0; font-size: 9pt; line-height: 1.28; }
      main { max-width: none; gap: 10pt; }
      .print-btn { display: none; }
      h1 { font-size: 15pt; }
      h2 { font-size: 8pt; color: #000; }
      .meta, .note { font-size: 7.5pt; color: #333; }
      .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10pt 16pt; }
      .row { font-size: 8pt; padding: 3pt 0; border-top-color: #bbb; }
      .utility dl { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 16pt; }
      .utility .row { font-size: 7.5pt; padding: 2.5pt 0; }
      .utility .row:nth-child(2) { border-top: 0; }
      dd { color: #222; }
    }
  </style>
</head>
<body>
  <main>
    <header>
      <div>
        <h1>${escapeHtml(sheet.title)}</h1>
        <p class="meta">${escapeHtml(sheet.meta)}</p>
      </div>
      <button type="button" class="print-btn" onclick="window.print()">Print / Save PDF</button>
    </header>
    <div class="grid">
      ${groupsHtml}
    </div>
    <section class="group utility">
      <h2>UTILITY menu</h2>
      <p class="note">${escapeHtml(sheet.utilityNote)}</p>
      <dl>${renderRows(sheet.utility)}</dl>
    </section>
  </main>
</body>
</html>
`;
}

function renderCheatSheet(option) {
  if (cheatSheetUrl) URL.revokeObjectURL(cheatSheetUrl);
  const sheet = cheatSheetData(option);
  cheatSheetMeta.textContent = sheet.meta;
  const grid = el("div", "cheatsheet-grid", ...sheet.groups.map(cheatSheetSection));
  const utilityList = el("dl", "cheatsheet-utility",
    ...sheet.utility.map(([item, value]) => el("div", "cheatsheet-row", el("dt", "", item), el("dd", "", value))));
  const utilitySection = el("div", "cheatsheet-group wide",
    el("h5", "", "UTILITY menu"),
    el("p", "cheatsheet-note", sheet.utilityNote),
    utilityList);
  cheatSheetContent.replaceChildren(grid, utilitySection);
  cheatSheetUrl = URL.createObjectURL(new Blob([cheatSheetHtml(sheet)], { type: "text/html;charset=utf-8" }));
  cheatSheetDownload.href = cheatSheetUrl;
  cheatSheetDownload.download = `cdj-850-${option.id}-${option.version}-cheatsheet.html`;
  cheatSheet.hidden = false;
}

cheatSheetPrint.addEventListener("click", () => window.print());

// ---- Total of patched firmwares, both patchers combined

// The CDJ-350 patcher's counter: only read here, never raised.
const OTHER_COUNTER_URL = "https://cdj350-patch-counter.cdj850-patcher.workers.dev/patches";

async function fetchCount(url, method) {
  const response = await fetch(url, {
    method,
    credentials: "omit",
    referrerPolicy: "no-referrer",
    keepalive: method === "POST",
  });
  const { count } = response.ok ? await response.json() : {};
  if (!Number.isSafeInteger(count)) throw new Error("No count");
  return count;
}

async function updatePatchCount(method) {
  if (!stock.counterUrl) return;
  try {
    // Without both numbers there is no combined total to show.
    const counts = await Promise.all([fetchCount(stock.counterUrl, method), fetchCount(OTHER_COUNTER_URL, "GET")]);
    const total = counts[0] + counts[1];
    if (total <= displayedPatchCount) return;
    displayedPatchCount = total;
    get("patch-total").textContent = total.toLocaleString("en");
    get("patch-unit").textContent = "combined CDJ-350 and CDJ-850 firmwares patched";
    get("patch-count").hidden = false;
  } catch {
    // The counter is independent of the firmware download.
  }
}

show(STEP_CHOOSE, false);
void updatePatchCount("GET");
