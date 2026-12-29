import stock from "./stock.mjs";

const get = (id) => document.getElementById(id);
const steps = [...document.querySelectorAll(".step")];
const builds = get("builds");
const dropzone = get("dropzone");
const picker = get("firmware");
const pick = get("pick");
const version = get("version");
const build = get("build");
const download = get("download");

const LABEL_OFFSET = 0x60000; // "CDJ-850", then the version at +0x10
const STEP_CHOOSE = 1, STEP_FILE = 2, STEP_PATCH = 3, STEP_INSTALL = 4;

let input = null;
let busy = false;
let fileAttempt = 0;
let downloadUrl = null;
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
  for (const feature of stock.features) {
    if (inBuild(feature, option) && !(base && inBuild(feature, base))) list.append(el("li", "", feature.name));
  }
  const card = el("label", "build", el("strong", "", option.title), radio,
    el("span", "badge", option.badge), el("p", "", option.description), list);
  card.dataset.build = option.id;
  return card;
}

function featureRow(feature) {
  const name = el("th", "", el("strong", "", feature.name), el("span", "", feature.what));
  name.scope = "row";
  if (feature.emulatorOnly) name.append(el("span", "emu", "Only run in the emulator so far"));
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
version.value = get("version-default").textContent = stock.modVersion;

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
  get("summary-1").textContent = current > STEP_CHOOSE ? chosen.title : "";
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
}

function preparePatch() {
  const untested = stock.features.filter((feature) => feature.emulatorOnly && inBuild(feature, chosen));
  get("patch-intro").textContent = `The page adds the ${chosen.title.toLowerCase()} mods to your firmware, then checks the result.`;
  get("risk").textContent = (untested.length
    ? `${untested.length} features in this build have only run in the emulator, never on a real deck: ${untested.map((feature) => feature.name).join(", ")}. `
    : "") + "Custom firmware can cause playback problems or leave a deck unable to start. Install it at your own risk.";
  get("progress").hidden = true;
  setStatus("");
  checkVersion();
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
  if (found.startsWith("0") || found === stock.stockVersion) return `This file has already been patched or changed. ${wanted}`;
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

// The updater compares the first digit and the two after the dot. A label
// equal to stock's would keep the stock file from installing over the build.
function versionProblem() {
  if (!/^[0-9]\.[0-9]{2}$/.test(version.value)) return "Enter a label like 0.13: one digit, a dot and two digits.";
  if (version.value === stock.stockVersion) return `${stock.stockVersion} is Pioneer's own label. Choose another one, so the deck can take the stock update back.`;
  return "";
}

function checkVersion() {
  const problem = versionProblem();
  version.setAttribute("aria-invalid", String(Boolean(problem)));
  build.disabled = busy || Boolean(problem);
  if (!busy) setStatus(problem, problem ? "error" : "");
}
version.addEventListener("input", checkVersion);

function setBusy(value) {
  busy = value;
  version.disabled = value;
  build.disabled = value;
  build.textContent = value ? "Patching…" : "Patch firmware";
  for (const change of document.querySelectorAll(".change")) change.disabled = value;
}

build.addEventListener("click", () => {
  if (!input || busy || versionProblem()) return;
  const label = version.value;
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
    get("ready").textContent = `Your ${chosen.title.toLowerCase()} is ready.`;
    get("version-check").textContent = `Ver. ${label} (${stock.stockVersion})`;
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
    worker.postMessage({ input: copy, build: chosen.id, version: label }, [copy]);
  } catch {
    fail("Could not start the patching engine. Reload the page and try again.");
  }
});

// ---- Total of patched firmwares

async function updatePatchCount(method) {
  if (!stock.counterUrl) return;
  try {
    const response = await fetch(stock.counterUrl, {
      method,
      credentials: "omit",
      referrerPolicy: "no-referrer",
      keepalive: method === "POST",
    });
    if (!response.ok) return;
    const { count } = await response.json();
    if (!Number.isSafeInteger(count) || count <= displayedPatchCount) return;
    displayedPatchCount = count;
    get("patch-total").textContent = count.toLocaleString("en");
    get("patch-unit").textContent = count === 1 ? "firmware patched so far" : "firmwares patched so far";
    get("patch-count").hidden = false;
  } catch {
    // The counter is independent of the firmware download.
  }
}

show(STEP_CHOOSE, false);
void updatePatchCount("GET");
