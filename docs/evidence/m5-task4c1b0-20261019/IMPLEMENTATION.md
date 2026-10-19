# M5 Task4C1b0 — legacy GuardedStore I/O ownership implementation

## 結果與範圍

完成且只修改 `GuardedStore`：完整 save/load transaction 在第一次 yield 前交由 tracked child task 擁有；用 `asyncio.wait` 等待，不使用 shield；重複取消只在真實 executor/native/readback 全部完成且 final exception 已取回後，傳回第一次 caller CancelledError。source mutation 與 ack mutation 原有 cancellation quarantine 仍在 drain 後執行。

新增 `GuardedStore.async_drain()`：擷取開始執行當下已 owned 的 operations，等待全部結束，取回 late errors；drain caller 重複取消不會中斷 child I/O，完成後傳回第一次取消。新進 operations 不會使這次 drain 無限延長；沒有新增序列化鎖或改寫 native load coalescing。

save 的 diagnostics await 完成後，立即讀取真實 `hass.state`，lazy import 實際 CoreState enum，同步拒絕 stopping / final_write / stopped；拒絕至 raw async_save 之間沒有 yield。拒絕時 raw saves、native pending data、final-write listener 全為零；舊檔與候選相同也不會成功。not_running / starting / running 正常寫入；已進入 native executor 才 STOP 的寫入繼續 owned/drained/verified。

未改 AlertRuntime、setup/unload、domain engines、policy Store/engine/tests、Card、CI、schemas 或 services。沒有 wiring 新 drain 至 runtime teardown；沒有 broader lifecycle/gate、owner epoch、accepted same-content rule retirement、v2/Card。沒有 commit/push/merge/deploy/release 或 live HA/browser/device/credential 存取。Chrome 僅執行新 profile 的 owned headless local tests。

## 交付檔案與精確 raw SHA-256

工作樹：`C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live`

- 修改 `custom_components/uninus_device_monitor/alerting_ha.py`：56 added / 0 removed；18119 bytes；`499fe898f4773ccb0264666a5ce829b74ca4bbb1b173b26ee9bd21140470c063`。
- 新增 `tests/ha_framework/test_guarded_store_lifecycle.py`：18 native test methods；26342 bytes；`3947f06b7193051382fafd91430f2956fa8e593fc2997fae4a62e8da8bd3c864`。

`FINAL-INVENTORY.json` 列出完整已檢查 repository tracked inventory + 新 test 的 bytes/hash；`FINAL-AUDIT.json` 保存原有 test method body hashes 與 static inventory。

原始 HEAD 仍為 `e091aa85b326676dd6430bd7344f431072438851`。父代理另有 `docs/plans/2026-10-19-m5-task4c-runtime.md` 修改與 untracked `docs/plans/2026-10-19-m5-task4c1b0-legacy-io-drain.md`；這兩個文件沒有由本代理修改。

## TDD 原始證據索引

所有原始證據根目錄：`C:/Users/ivanl/.hermes/cache/scratch/m5-4c1b0-impl`

- `TDD-INDEX.zh-TW.md` / `TDD-INDEX.json`：32 runs 完整分類；1280 次 snapshot file hash checks 全部相符。
- 每個 run 的 `snapshot/` 保留實際執行前完整 Python production files 與完整 tests 檔案 bytes；`before.json` 保存 command/time/SHA；成功啟動 runner 的 run 有 `result.json` 與未修剪 `output.log`。
- Save business RED → GREEN：`06-source-RED` → `07-source-GREEN`。首次 RED 真正停在 native atomic executor，重複 cancel 的實際 source mutation 提早完成。
- Load business RED → GREEN：`10-load-RED-corrected-contract` → `11-load-GREEN`。保留 legacy reload availability 契約後重新移除僅 load ownership，重跑實際 preflight escape，再實作 GREEN。
- Drain business RED → GREEN：`12-drain-RED` → `13-drain-GREEN`。允許的 no-op scaffold 已存在，故不是 missing method 的假 RED。
- Core-state business RED → GREEN：`14-terminal-RED` → `15-terminal-GREEN`。三個 terminal enum states × existing identical bytes / absent bytes 的 6 個 subcases，native staging / refusal 都是真實觀測。
- 其餘新測試為 supplementary coverage，不宣稱它們提供新增行為的 RED。

### 保留且不計為 business RED 的失敗

- 01 / 02：建立隔離 cache 的 copy/hardlink 工作被 terminal tool 以 420 秒 timeout 終止；已完成的 pre-execution snapshots 仍在，沒有任何測試執行，沒有捏造 result/output。03：bootstrap 引用已不存在的 uv temporary build path，沒有開始測試。工具原始錯誤保留在原對話；另有 `harness-observed-errors.txt` 的明確標註轉錄。
- 04 / 05：offline cache metadata / sdist metadata 不足，完整 resolver 輸出保留。改為 task-private cache metadata + selected distributions 後，16 uv harness 成功，最終四個指定 uv commands 均已成功實跑。
- 08 的 primary preflight assertion 為真實 RED，但後面未執行的 reload quarantine assertion 不符合既有 engine 契約；09 ownership 已通過後才因該新增測試錯誤預期失敗。沒有改舊測試/engine；改正新測試，完整重新做 10→11。
- 18 / 20：Windows 原生 corruption rename 未產生成功 rename 後才有的 storage log；保留實際 JSON parse diagnostics 與原始錯誤。更正新增 coverage 的跨平台預期，允許 Core 實際保留 original corrupt bytes 或 native residue，不修改 Core pathname、不 patch global filesystem、不宣稱 Windows rename 成功。

## 完整 regression（各列互有重疊，不相加作 distinct total）

| 原始 run / command | 真實結果 |
|---|---|
| `21-native-2026-10-2/output.log` — `uv run --no-project --offline --python 3.14 --with homeassistant==2026.10.2 python -m unittest discover -s tests/ha_framework -q` | 94 tests PASS，0 skips（原 76 + 新 18） |
| `22-native-2026-9-1/output.log` — 同上 pin 2026.9.1 | 94 tests PASS，0 skips |
| `23-pure-3-11/output.log` — `uv run --no-project --offline --python 3.11 python -m unittest discover -s tests -q` | 173 tests PASS，0 skips |
| `24-pure-3-14/output.log` — 同上 Python 3.14 | 173 tests PASS，0 skips |
| `25-node-browser/output.log` — Node `--test --test-reporter=tap tests/card.test.cjs tests/card.geometry.test.cjs` | 163 tests PASS；fail/cancelled/skipped/todo 均 0；未另列 self-registering operations module |
| `26-ruff-final/output.log` | active `ruff check --no-cache custom_components tests` PASS |
| `27-format-owned/output.log` | owned 2 files format check PASS |
| `28-final-static-audit/output.log` | 34 Python files compile-in-memory、156 JSON、17 JS syntax checks、git diff --check PASS |
| `29-global-ruff-known-immutable/output.log` | 全庫 lint 保留既有 62 diagnostics，全部在 immutable Task3 evidence；沒有宣稱 global clean |

實際版本：30/31/32 的 runtime probes 為 Python **3.11.15 / 3.14.5**；native SDK 分別 **2026.10.2 / 2026.9.1**；Node **26.7.0**。不是依環境宣告猜測 patch version。所有 matrix run 的 TMPDIR/TEMP/TMP、uv cache 路徑和 browser profile 都在此新 scratch tree；offline cache 以既有 distribution 的 hardlinks 和 metadata seed，未修改 installed SDK。沒有 repository .venv / uv.lock。

既有故障注入的 SDK ERROR diagnostics 保留。新增 late native atomic failure 和 corruption JSON 的 captured logs 也明確 assert 並輸出至 raw logs；沒有全域抑制。原有 policy capacity tests 的 asyncio slow-callback diagnostics 原樣保留。新增 18 cases 每次都捕捉 event-loop exception handler，require 無 orphan/late-child diagnostics，包括 outer 重複 cancel 後 child 的 late StorageError。

## 不變性與限制

- `FINAL-AUDIT.json` 已驗證 GuardedStore 前的所有 bytes、AlertRuntime 起至 EOF 的所有 bytes 完全不變；25 個原始 tests 檔案 exact bytes 不變；249 個原始 test methods 的 source hashes 記錄；其中 policy engine 55 個原始 test methods 不變。
- Approved policy Store raw SHA 仍是 `04b7f657dd7943b4383f6ad9c8a688f4a208659fad3f79f399f63a85bb1d44e4`；approved native Store tests raw SHA 仍是 `eedfc8de73634a787956d31c380ded9b7da7e8d8d6ff7ee75b48761f4c2f41e3`。
- Direct repeated-cancel Store drain、captured multiple operations、future caller 不延長 drain、empty drain、late error、source/ack public mutation locks、所有 load/save executor stages、Core stop during diagnostics、native-entry-before-STOP，以及正常結果/錯誤 identity/操作順序都有真實 native coverage。
- `async_drain()` 只是 captured I/O settlement，不關閉 admission、不拒絕後來的 transaction、不取代未來 owner/lifecycle gate。沒有宣稱整個 unload/setup/reload 已修好。
- Source mutation cancellation 仍 quarantine；legacy source `async_load()` 在已 available 的 engine 上重新載入時本來不會因 CancelledError 清除 availability，本 slice 遵守不得改 engine 的範圍，沒有偷偷改契約。
- Native corruption rename 在 Windows 可保留原檔；測到的是 executor ownership 與 exact corruption evidence preservation，不是跨平台成功 rename 的保證。
- 沒有將 policy observer/writer 借到 legacy Store，也不宣稱修復 nonterminal identical-write swallowed-error 的所有舊語義。
- 這是實作方 self-check，**不是 SPEC 或 QUALITY approval**；仍待父代理獨立驗證與審查。PR13 Draft、Issue6 open 均未操作。
