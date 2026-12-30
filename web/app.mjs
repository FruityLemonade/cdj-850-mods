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

// ---- Step 4: button cheat sheet, drawn like the deck: its keys on grey metal,
// its display as the header, UTILITY on black glass

// The keys the sheet uses. "shape" is the drawing in style.css, "face" is printed
// on the key and "label" next to it, as on the deck.
const KEYS = {
  beatSelect: { shape: "square", face: "BEAT SELECT" },
  browse: { shape: "glass", face: "BROWSE" },
  info: { shape: "glass", face: "INFO" },
  menu: { shape: "glass", face: "MENU" },
  usb: { shape: "glass", face: "USB" },
  pc: { shape: "glass pc", face: "PC" },
  rev: { shape: "framed rev", face: "REV" },
  vinyl: { shape: "framed vinyl", face: "VINYL" },
  loopIn: { shape: "round amber", label: "IN/CUE" },
  loopOut: { shape: "round amber", label: "OUT" },
  reloop: { shape: "round dot", label: "RELOOP/EXIT" },
  tempo: { shape: "round", label: "TEMPO" },
  masterTempo: { shape: "round dot red", label: "MASTER TEMPO" },
  usbStop: { shape: "round", label: "USB STOP" },
  callBack: { shape: "round call", face: "◀", label: "CALL", say: "CUE/LOOP CALL back" },
  callNext: { shape: "round call", face: "▶", label: "CALL", say: "CUE/LOOP CALL forward" },
  searchBack: { shape: "round chrome", icon: "M1 1h2v10H1zM9 1v10L3.5 6zM15 1v10L9.5 6z", say: "TRACK SEARCH back" },
  searchNext: { shape: "round chrome", icon: "M15 1h-2v10h2zM7 1v10l5.5-5zM1 1v10l5.5-5z", say: "TRACK SEARCH forward" },
  knob: { shape: "round knob", label: "ROTARY", say: "rotary selector" },
  beat1: { shape: "round pad", face: "1", say: "BEAT 1" },
  beat2: { shape: "round pad", face: "2", say: "BEAT 2" },
  beat4: { shape: "round pad", face: "4", say: "BEAT 4" },
  beat8: { shape: "round pad", face: "8", say: "BEAT 8" },
};

// Rows are [keys, what it does, details]. In the keys, "+" is hold the first and
// press the next, ">" is one after the other, "/" is either one. Other words are
// printed as they are.
function cheatSheetGroups(option) {
  const groups = [
    ["Playback and browse", [
      ["tempo", "Wider tempo range", "Steps through ±6%, ±10%, ±16% and WIDE (±100%) on USB."],
      ["callBack / callNext", "Halve or double the loop", "While a loop plays on USB."],
      ["beatSelect + loopIn", "Quantize on or off", "Isn't saved. QUANTIZE has to be ON in UTILITY."],
      ["info > knob", "Zoom the waveform", "On page 1: 2.7, 4, 8 or 16 seconds, or the whole track."],
      ["browse > menu", "Sort by BPM or key", "Tap MENU for less than a second in a USB track list."],
    ]],
    ["USBdjLink", [
      ["usb + pc", "Show the computer's drives", "Press USB or DISC to leave."],
      ["beatSelect + tempo", "Beat Sync on or off", "Stays on for the next track. Nudge the jog to match only the tempo."],
      ["beatSelect + masterTempo", "Make this deck the master", "While it plays. On the master, it passes the role on. The master's PC key is lit."],
      ["info", "See the phase meter", "On page 2, while linked."],
      ["Hold usbStop 1.5\u00a0s", "Eject a drive", "If the bridge supports it (Linux)."],
    ]],
  ];
  if (option.id === "development") {
    groups.push(
      ["Hot cues", [
        ["beatSelect + reloop", "Hot cues on or off", "Switches the jog effects off."],
        ["beat1 / beat2 / beat4", "Set a hot cue, or jump to it", "An empty key sets one."],
        ["beat8 + beat1 / beat2 / beat4", "Delete a hot cue", ""],
      ]],
      ["Slip mode", [
        ["beatSelect + loopOut", "Slip mode on or off", ""],
        ["Hold beat1 / beat2 / beat4 / beat8", "Loop roll", "Let go to land where the track would be."],
        ["Hold rev 0.75\u00a0s", "Slip reverse", "Any time while playing forward on USB."],
      ]],
      ["Beat Jump", [
        ["beatSelect + searchBack / searchNext", "Jump back or ahead", "In a loop, the whole loop moves."],
        ["beatSelect + beat1 / beat2 / beat4 / beat8", "Set the jump size in beats", "Press 8 again for 16 and 32."],
      ]],
      ["Jog effects", [
        ["beatSelect + vinyl", "Jog effects on or off", "Switches the hot cues off."],
        ["beat1", "JET", "BUBBLE in VINYL mode."],
        ["beat2", "WAH", ""],
        ["beat4", "ROLL on USB", "TRANS in VINYL mode."],
        ["beat8", "HOLD on or off", ""],
      ]],
    );
  }
  return groups;
}

function cheatSheetUtility(option) {
  const isDev = option.id === "development";
  return {
    switches: ["AUTO STANDBY", "QUANTIZE", "BPM DECIMALS", "PHASE METER", "INFO ORDER", "BROWSE MODS",
      ...(isDev ? ["HOT CUES", "SLIP MODE"] : []), "WAVEFORM"],
    choices: [
      ["STANDBY TIME", "20, 40, 60 or 120 MIN", "Needs AUTO STANDBY."],
      ["QUANTIZE SIZE", "1, 1/2 or 1/4 BEAT", "Needs QUANTIZE."],
      ["WAVE PLAYHEAD", "LEFT 1/3, CENTER or LEFT", "Needs WAVEFORM."],
      ["BEAT GRID", "OFF, DECK A or DECK B", "Needs WAVEFORM. Saved on the deck."],
    ],
    note: `Most settings are saved on your USB stick.${isDev ? " Hot cues and slip mode only work while they're ON here." : ""}`,
  };
}

function svg(tag, attributes, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

function drawKey({ shape, face = "", label = "", icon, say }) {
  const cap = el("span", `cs-cap ${shape}`, face);
  if (icon) cap.append(svg("svg", { viewBox: "0 0 16 12", "aria-hidden": "true" }, svg("path", { d: icon })));
  const key = el("span", "cs-key", ...(label ? [el("span", "cs-label", label)] : []), cap);
  if (!say) return [key];
  key.setAttribute("aria-hidden", "true");
  return [key, el("span", "sr", say)];
}

function drawKeys(combination) {
  const joints = { "+": ["+", "and"], ">": ["›", "then"], "/": ["", "or"] };
  return combination.split(" ").flatMap((word) => {
    if (KEYS[word]) return drawKey(KEYS[word]);
    if (!joints[word]) return [el("span", "cs-word", word)];
    const [sign, say] = joints[word];
    const joint = el("span", "cs-joint", sign);
    joint.setAttribute("aria-hidden", "true");
    return [...(sign ? [joint] : []), el("span", "sr", ` ${say} `)];
  });
}

// The deck's 5 × 7 dot letters, one byte per column, top dot first.
const DOTS = Object.fromEntries(`A7E1111117E B7F49494936 C3E41414122 D7F4141221C E7F49494941 F7F09090901 G3E4149497A
H7F0808087F I00417F4100 J2040413F01 K7F08142241 L7F40404040 M7F020C027F N7F0408107F O3E4141413E P7F09090906 Q3E4151215E
R7F09192946 S4649494931 T01017F0101 U3F4040403F V1F2040201F W3F4038403F X6314081463 Y0708700807 Z6151494543 03E5149453E
100427F4000 24261514946 32141454B31 41814127F10 52745454539 63C4A494930 70171090503 83649494936 9064949291E .0060600000`
  .split(/\s+/).map((glyph) => [glyph[0], glyph.slice(1).match(/../g).map((byte) => parseInt(byte, 16))]));

// 100 dots wide: a lit title bar, the build, a waveform and the red and green strips.
function drawDisplay(title, build) {
  const WIDTH = 100;
  const lit = new Set(), at = (x, y) => y * WIDTH + x;
  const write = (text, x, y, on) => [...text.toUpperCase()].forEach((letter, index) =>
    (DOTS[letter] ?? []).forEach((column, dx) => {
      for (let dy = 0; dy < 7; dy++) if (column >> dy & 1) lit[on ? "add" : "delete"](at(x + index * 6 + dx, y + dy));
    }));
  for (let y = 0; y < 9; y++) for (let x = 0; x < WIDTH; x++) lit.add(at(x, y));
  write(title, 3, 1, false);
  write(build, 3, 11, true);
  for (let x = 0; x < WIDTH; x++) {
    const height = 1 + Math.round(6 * Math.exp(-(x % 12) / 5) * (.65 + .35 * Math.sin(x * 1.7) ** 2));
    for (let y = 0; y < height; y++) lit.add(at(x, 27 - y));
  }
  const dots = (cells) => cells.map(([x, y]) => `M${x + .08} ${y + .08}h.84v.84h-.84z`).join("");
  const strip = (y, test) => dots(Array.from({ length: WIDTH }, (_, x) => [x, y]).filter(([x]) => test(x)));
  return svg("svg", { class: "cs-dots", viewBox: `0 0 ${WIDTH} 34`, "aria-hidden": "true" },
    svg("path", { class: "cs-lit", d: dots([...lit].map((cell) => [cell % WIDTH, Math.floor(cell / WIDTH)])) }),
    svg("path", { class: "cs-red", d: strip(30, (x) => x % 12 === 0) }),
    svg("path", { class: "cs-green", d: strip(32, (x) => x > 8) + strip(33, (x) => x > 8) }));
}

function drawCheatSheet(option) {
  const utility = cheatSheetUtility(option);
  const row = ([keys, name, details]) => el("div", KEYS[keys] ? "cs-row single" : "cs-row", el("dt", "", ...drawKeys(keys)),
    el("dd", "", el("strong", "", name), ...(details ? [` ${details}`] : [])));
  return [
    el("div", "cs-glass cs-display", drawDisplay("Cheat sheet", `${option.id} ${option.version}`),
      el("p", "sr", `${option.title} ${option.version}`)),
    el("div", "cs-groups", ...cheatSheetGroups(option).map(([title, rows]) =>
      el("div", "cs-group", el("h5", "", title), el("dl", "", ...rows.map(row))))),
    el("div", "cs-glass cs-utility",
      el("div", "cs-open", el("h5", "", "UTILITY menu"),
        el("p", "", el("span", "cs-word", "Hold"), ...drawKeys("menu > knob"),
          el("span", "cs-how", "Turn past VERSION No. and press to change."))),
      el("dl", "",
        el("div", "cs-switches", el("dt", "", "ON or OFF"),
          el("dd", "", ...utility.switches.flatMap((name) => [el("span", "cs-item", name), " "]))),
        ...utility.choices.map(([name, values, needs]) =>
          el("div", "", el("dt", "cs-item", name), el("dd", "", el("strong", "", values), ` ${needs}`)))),
      el("p", "cs-note", utility.note)),
  ];
}

// The sheet as one file: the same drawing, with the rules of style.css it needs.
function cheatSheetFile(option) {
  const wanted = /\.cs-|\.sr\b|:root|^\*/;
  const rules = (list) => [...list].map((rule) => {
    if (rule.selectorText) return wanted.test(rule.selectorText) ? rule.cssText : "";
    if (!rule.media) return "";
    const inner = rules(rule.cssRules);
    return inner && `@media ${rule.media.mediaText} {\n${inner}\n}`;
  }).filter(Boolean).join("\n");
  const css = [...document.styleSheets].map((sheet) => rules(sheet.cssRules)).join("\n");
  const title = `CDJ-850 button cheat sheet, ${option.title.toLowerCase()} ${option.version}`;
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title}</title>
<style>
${css}
body { max-width: 860px; margin: 0 auto; padding: 16px; background: #fff; }
@media print { @page { margin: 9mm; } body { max-width: none; padding: 0; } }
</style>
</head>
<body>
<h1 class="sr">${title}</h1>
<div class="cs-sheet">${cheatSheetContent.innerHTML}</div>
</body>
</html>
`;
}

function renderCheatSheet(option) {
  if (cheatSheetUrl) URL.revokeObjectURL(cheatSheetUrl);
  cheatSheetContent.replaceChildren(...drawCheatSheet(option));
  cheatSheetUrl = URL.createObjectURL(new Blob([cheatSheetFile(option)], { type: "text/html;charset=utf-8" }));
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
