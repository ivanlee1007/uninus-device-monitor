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
      const proof = process.env.CARD_GEOMETRY_PROOF_DIR;
      if (proof) fs.mkdirSync(proof, { recursive: true });
      const run = spawnSync(browser, [
        ...(proof ? [`--screenshot=${path.join(proof, `fallback-${width}.png`)}`] : []),
        "--headless",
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
      const measured = JSON.parse(Buffer.from(encoded, "base64").toString("utf8"));
      if (proof) {
        fs.writeFileSync(path.join(proof, `fallback-${width}.html`), run.stdout);
        fs.writeFileSync(path.join(proof, `fallback-${width}.json`), JSON.stringify(measured, null, 2));
      }
      return measured;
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

test("M5 synthetic-local shipped Card operations geometry and retained native form", {
  skip: browser || process.env.REQUIRE_BROWSER === "1" ? false : "Chrome/Chromium unavailable",
}, () => {
  assert.ok(browser, "a browser is required when REQUIRE_BROWSER=1");
  const scratch = process.env.TMPDIR || os.tmpdir();
  for (const width of [1920, 3840, 430]) {
    const profile = fs.mkdtempSync(path.join(scratch, "m5-operations-chrome-"));
    const url = pathToFileURL(path.resolve(__dirname, "card.operations.geometry.html"));
    url.searchParams.set("cardWidth", String(width));
    const screenshot = path.join(scratch, `m5-t3-synthetic-local-${width}.png`);
    try {
      const run = spawnSync(browser, ["--headless", "--disable-gpu", "--no-sandbox", "--allow-file-access-from-files", `--user-data-dir=${profile}`, `--window-size=${Math.max(500, width + 32)},1100`, "--virtual-time-budget=4000", "--timeout=8000", `--screenshot=${screenshot}`, "--dump-dom", url.href], { encoding: "utf8", maxBuffer: 10 * 1024 * 1024, timeout: 30000 });
      assert.equal(run.status, 0, run.stderr);
      const encoded = run.stdout.match(/data-operations="([A-Za-z0-9+/=]+)"/)?.[1];
      assert.ok(encoded, `operations harness did not finish: ${run.stdout.match(/data-failure="[^"]*"/)?.[0] || run.stdout.slice(-3000)}`);
      const measured = JSON.parse(Buffer.from(encoded, "base64").toString("utf8"));
      fs.writeFileSync(path.join(scratch, `m5-t3-synthetic-local-${width}.json`), JSON.stringify(measured, null, 2));
      assert.equal(measured.cardWidth, width); assert.ok(measured.mountWidth >= width && measured.mountWidth <= width + 20);
      assert.deepEqual(measured.kept, { sameForm: true, sameInput: true, connected: true, focus: true, beforeBad: true, afterBad: true, beforeScroll: measured.kept.beforeScroll, afterScroll: measured.kept.beforeScroll, continuedNumber: "-5", reboundClick: true }, `${width}px ops refresh detached native input or lost composed-tree scroll`);
      assert.ok(measured.kept.beforeScroll > 0, "scroll probe must actually scroll");
      assert.deepEqual(measured.unavailable, { sameForm: true, sameInput: true, value: "-5", draft: true, safeNotice: true, noInjection: true, buttons: 0 });
      assert.deepEqual(measured.idle, { button: true, form: true });
      // New IA: only the L panel carries the alerting section, so the
      // measured matrix is 1 view × 4 states (was 3 views × 4 states).
      assert.equal(measured.results.length, 4);
      for (const row of measured.results) {
        assert.deepEqual({ document: row.document, card: row.card, section: row.section, form: row.form, controls: row.controls, outside: row.outside }, { document: 0, card: 0, section: 0, form: 0, controls: 0, outside: [] }, `${width}px ${row.view}/${row.state}`);
        for (const action of row.actions) { assert.ok(action.width >= 44 && action.height >= 44); assert.equal(action.disabled, row.state === "pending"); }
      }
    } finally { fs.rmSync(profile, { recursive: true, force: true }); }
  }
});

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

test("50-device A/B/L views have no horizontal overflow at desktop, 4K, and phone widths", {
  skip: browser || process.env.REQUIRE_BROWSER === "1" ? false : "Chrome/Chromium is not installed; browser geometry gate was not run",
}, () => {
  assert.ok(browser, "a browser is required when REQUIRE_BROWSER=1");
  const selectedDeviceId = `device-adversarial-${"d".repeat(240)}`;
  const detailMarker = `detail-marker-${"m".repeat(240)}`;
  for (const [width, height] of [[1920, 1080], [3840, 2160], [430, 932]]) {
    const measured = measure(browser, width, height);
    const expectedCardWidth = width < 500 ? width : measured.documentClientWidth;
    if (width >= 500) {
      assert.equal(measured.viewport.width, width, `browser viewport compensation missed ${width}px`);
    } else {
      assert.ok(measured.viewport.width >= 500, "430px is a card-width profile within the headless browser minimum viewport");
    }
    assert.equal(measured.mountWidth, expectedCardWidth, `browser did not honor ${width}px mount profile`);
    assert.equal(measured.cardWidth, expectedCardWidth, `browser did not honor ${width}px card profile`);
    assert.deepEqual(measured.results.map((result) => result.view), ["A", "B", "L"]);
    if (width === 430) {
      const commandView = measured.results.find((result) => result.view === "L");
      assert.deepEqual({
        mainOverflow: commandView.mainOverflow,
        orphanListOverflow: commandView.orphanListOverflow,
        orphanItemOverflow: commandView.orphanItemOverflow,
      }, {
        mainOverflow: 0,
        orphanListOverflow: 0,
        orphanItemOverflow: 0,
      }, "430x932 view C orphan Entity IDs overflowed");
    }
    const m4 = measured.alertingBehavior;
    assert.ok(m4, `M4 browser harness did not finish: ${JSON.stringify(measured)}`);
    assert.deepEqual(m4.numericPersistence, ["poll", "states"].map(refresh => ({ refresh, beforeBad: true, keptMinus: true, negative: "-5", exponentBadBefore: true, exponentBadAfter: true, exponent: "12e-2", caretValue: "12934", sameForm: true, sameInput: true })), `${width}px native numeric edit state lost across background refresh`);
    assert.deepEqual(m4.purgeResults, ["failure", "permission", "disconnect"].map(mode => ({ mode, purged: true })));
    for (const field of ["defaultDisabled", "defaultNoAction", "draftPreserved", "persistedReadback", "noInjectedElement", "editReadback", "noEarlyDelete", "deletedReadback"]) {
      assert.equal(m4[field], true, `${width}px M4 ${field}`);
    }
    assert.deepEqual(m4.nativeSavePayload, { type: "uninus_device_monitor/save_rule", expected_revision: 11, rule: { id: "browser-range", name: '<img src=x onerror="window.__alertXss=1">', entity_id: "sensor.browser_temperature", monitored_key: "registry:fixture:sensor.browser_temperature", enabled: false, operator: "range", threshold: null, minimum: -5.5, maximum: 25, duration_seconds: 0, cooldown_seconds: 300, severity: "critical", action: { service: "persistent_notification.create", target: {}, data: { message: "m".repeat(1000), title: "t".repeat(120) } }, notify_on_recovery: false } });
    assert.deepEqual(m4.nativeDeletePayload, { type: "uninus_device_monitor/delete_rule", expected_revision: 12, rule_id: "browser-range" });
    for (const form of m4.formResults) {
      assert.deepEqual(form, { view: form.view, sectionOverflow: 0, formOverflow: 0, fieldsetOverflow: 0, outside: [], fieldCount: 15 }, `${width}px M4 form ${form.view} clipped or overflowed`);
    }
    assert.deepEqual(measured.searchSelection, {
      start: 2,
      end: 7,
      direction: "backward",
    }, `${width}x${height} input render did not preserve the mid-string selection`);
    assert.ok(measured.disconnectState.detailLengthBeforeDisconnect > 0, `${width}x${height} disconnect regression did not open detail first`);
    assert.deepEqual({
      dialogOpen: measured.disconnectState.dialogOpen,
      detailLength: measured.disconnectState.detailLength,
      hasDetailMarker: measured.disconnectState.hasDetailMarker,
      selectedDeviceId: measured.disconnectState.selectedDeviceId,
      refocusedOrigin: measured.disconnectState.refocusedOrigin,
      detailLengthAfterReconnect: measured.disconnectState.detailLengthAfterReconnect,
    }, {
      dialogOpen: false,
      detailLength: 0,
      hasDetailMarker: false,
      selectedDeviceId: null,
      refocusedOrigin: false,
      detailLengthAfterReconnect: 0,
    }, `${width}x${height} disconnect retained stale detail data or restored focus`);
    assert.deepEqual(measured.noticeBehavior, {
      initialFailureHasRemovalNotice: false,
      retrySuccessHasRemovalNotice: false,
      selectedFailureState: {
        dialogOpen: false,
        selectedDeviceId: null,
        hasRemovalNotice: true,
      },
    }, `${width}x${height} browser notice reconciliation was incorrect`);
    for (const result of measured.results) {
      assert.equal(result.deviceButtonCount, 50, `${width}x${height} view ${result.view} did not render all 50 devices`);
      assert.equal(result.hasWebSocketError, false, `${width}x${height} view ${result.view} rendered a WebSocket error`);
      assert.equal(result.dialogOpen, true, `${width}x${height} view ${result.view} did not open device detail`);
      assert.equal(result.selectedDeviceId, selectedDeviceId, `${width}x${height} view ${result.view} selected the wrong device`);
      assert.equal(result.detailMarker, detailMarker, `${width}x${height} view ${result.view} omitted adversarial detail content`);
      assert.deepEqual(result.reopenedAfterNormalClose, {
        dialogOpen: true,
        selectedDeviceId,
        hasContent: true,
        hasDetailMarker: true,
      }, `${width}x${height} view ${result.view} lost reopened detail after the queued close event`);
      assert.deepEqual(result.reconciledAfterReopen, {
        dialogOpen: true,
        selectedDeviceId,
        hasContent: true,
        hasDetailMarker: true,
      }, `${width}x${height} view ${result.view} could not reconcile refresh after immediate reopen`);
      assert.deepEqual(result.closeRefreshRace, {
        dialogOpen: false,
        selectedDeviceId: null,
        originatingDeviceButtonCleared: true,
        renderedDialogContentCleared: true,
        focusRestored: true,
      }, `${width}x${height} view ${result.view} reopened after close-before-refresh`);
      assert.deepEqual(result.reopenedAfterCloseRefreshRace, {
        dialogOpen: true,
        selectedDeviceId,
        hasDetailMarker: true,
      }, `${width}x${height} view ${result.view} could not reopen after close-before-refresh`);
      assert.deepEqual({
        documentOverflow: result.documentOverflow,
        bodyOverflow: result.bodyOverflow,
        cardOverflow: result.cardOverflow,
        shellOverflow: result.shellOverflow,
        mainOverflow: result.mainOverflow,
        dialogOverflow: result.dialogOverflow,
        dialogContentOverflow: result.dialogContentOverflow,
        entityListOverflow: result.entityListOverflow,
        entityDetailOverflow: result.entityDetailOverflow,
      }, {
        documentOverflow: 0,
        bodyOverflow: 0,
        cardOverflow: 0,
        shellOverflow: 0,
        mainOverflow: 0,
        dialogOverflow: 0,
        dialogContentOverflow: 0,
        entityListOverflow: 0,
        entityDetailOverflow: 0,
      }, `${width}x${height} view ${result.view} overflowed`);
    }
  }
});
