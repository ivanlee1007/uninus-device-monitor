"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const test = require("node:test");

function findBrowser() {
  const configured = process.env.CHROME_PATH || process.env.BROWSER_PATH;
  if (configured && process.env.BROWSER_PATH_ONLY === "1") {
    return fs.existsSync(configured) ? configured : null;
  }
  const candidates = [
    configured,
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ].filter(Boolean);
  return candidates.find((candidate) => fs.existsSync(candidate)) || null;
}

function measure(browser, width, height) {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), "uninus-card-geometry-"));
  try {
    const baseHarnessUrl = pathToFileURL(path.resolve(__dirname, "card.geometry.html"));
    baseHarnessUrl.searchParams.set("cardWidth", String(width));
    const harnessUrl = baseHarnessUrl.href;
    const runAtWindowSize = (windowWidth, windowHeight) => {
      const run = spawnSync(browser, [
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--allow-file-access-from-files",
        `--user-data-dir=${profile}`,
        `--window-size=${windowWidth},${windowHeight}`,
        "--virtual-time-budget=2000",
        "--timeout=5000",
        "--dump-dom",
        harnessUrl,
      ], { encoding: "utf8", maxBuffer: 10 * 1024 * 1024, timeout: 30000 });
      assert.equal(run.status, 0, `browser harness failed: ${run.stderr}`);
      const encoded = run.stdout.match(/data-geometry="([A-Za-z0-9+/=]+)"/)?.[1];
      assert.ok(encoded, `browser harness did not publish geometry: ${run.stdout.slice(0, 500)}`);
      return JSON.parse(Buffer.from(encoded, "base64").toString("utf8"));
    };

    let measured = runAtWindowSize(Math.max(500, width), height);
    if (width >= 500 && measured.viewport.width !== width) {
      measured = runAtWindowSize(width + (width - measured.viewport.width), height);
    }
    return measured;
  } finally {
    fs.rmSync(profile, { recursive: true, force: true });
  }
}

const browser = findBrowser();

test("required browser mode fails when the configured browser is unavailable", {
  skip: process.env.GEOMETRY_PROBE_CHILD === "1",
}, () => {
  const missingBrowser = path.join(os.tmpdir(), "uninus-browser-that-does-not-exist");
  const childEnv = {
    ...process.env,
    CHROME_PATH: missingBrowser,
    BROWSER_PATH: missingBrowser,
    BROWSER_PATH_ONLY: "1",
    REQUIRE_BROWSER: "1",
    GEOMETRY_PROBE_CHILD: "1",
  };
  delete childEnv.NODE_TEST_CONTEXT;
  const run = spawnSync(process.execPath, ["--test", "--test-name-pattern=50-device", __filename], {
    encoding: "utf8",
    env: childEnv,
  });
  assert.notEqual(run.status, 0, `required geometry mode silently accepted a missing browser: ${run.stdout}\n${run.stderr}`);
  assert.match(`${run.stdout}\n${run.stderr}`, /browser.+required|required.+browser/i);
});

test("50-device A/B/C views have no horizontal overflow at desktop, 4K, and phone widths", {
  skip: browser || process.env.REQUIRE_BROWSER === "1" ? false : "Chrome/Chromium is not installed; browser geometry gate was not run",
}, () => {
  assert.ok(browser, "a browser is required when REQUIRE_BROWSER=1");
  for (const [width, height] of [[1920, 1080], [3840, 2160], [430, 932]]) {
    const measured = measure(browser, width, height);
    const expectedCardWidth = width < 500 ? width : measured.documentClientWidth;
    if (width >= 500) {
      assert.equal(measured.viewport.width, width, `browser viewport compensation missed ${width}px`);
    } else {
      assert.ok(measured.viewport.width >= 500, "430px is a card-width profile within the headless browser minimum viewport");
    }
    assert.equal(measured.cardWidth, expectedCardWidth, `browser did not honor ${width}px card profile`);
    assert.deepEqual(measured.results.map((result) => result.view), ["A", "B", "C"]);
    for (const result of measured.results) {
      assert.deepEqual({
        documentOverflow: result.documentOverflow,
        cardOverflow: result.cardOverflow,
        shellOverflow: result.shellOverflow,
        mainOverflow: result.mainOverflow,
        deviceOverflow: result.deviceOverflow,
      }, {
        documentOverflow: 0,
        cardOverflow: 0,
        shellOverflow: 0,
        mainOverflow: 0,
        deviceOverflow: 0,
      }, `${width}x${height} view ${result.view} overflowed`);
    }
  }
});
