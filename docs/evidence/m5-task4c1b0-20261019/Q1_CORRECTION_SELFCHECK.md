# Task4C1b0 Q1 實作交接（待獨立 SPEC／QUALITY 審核）

## 結果與範圍

僅修改 repository 兩個檔案：`custom_components/uninus_device_monitor/alerting_ha.py` 的 GuardedStore task 建立分支，以及 `tests/ha_framework/test_guarded_store_lifecycle.py` 的新增方法。相對 frozen candidate2，production 僅淨增 7 行；改用公開 `hass.async_create_task(transaction, eager_start=False)`，確保第一次 executor submission 前 Core 已登記 task。只在缺少該 API 的 legacy fake 使用原生 asyncio fallback，不捕捉 TypeError／SDK 失敗來降級，不使用 internal API，也不修改 Core task buckets。

新增 6 tests：真正 Core STOP Stage 2 下的 native atomic write、首次 save diagnostics、load preflight、physical readback、ack native write（雙鎖），以及無 task API 的 legacy executor fake。STOP tests 透過實際 stop listener 保持 Stage 2，完成 caller/drain/physical I/O 後才放行；重複取消保留第一次 CancelledError（包括空 args），釋放全部 gates，tearDown 要求無 orphan／late exception-handler diagnostics。

## 真正行為 RED → GREEN

- `red-2026.9.1/`、`red-2026.10.2/`：各 1 test，exit 1，皆在「caller escaped actual atomic I/O during STOP」assertion 失敗；非 import／fixture 錯誤。
- RED production SHA256 = `499fe898f4773ccb0264666a5ce829b74ca4bbb1b173b26ee9bd21140470c063`（frozen candidate2 原始位元組）。RED tests SHA256 = `7f697b65d08332e7ac90f2fda6ddf30f89befd543aa1673051ae17898a92ea95`。
- 每次執行前保存完整 source/tests 位元組及含時間、完整命令、cwd、hash 的 `execution.json`；完整輸出為 `output.log`。
- 上述 RED 後才套 production 修正；`green-2026.9.1/`、`green-2026.10.2/` 同一行為 test 各 1 PASS。
- 後續相鄰案例屬補充 coverage，不冒稱 RED。`sdk-*/output.log` 保存實際兩個 SDK 的公開 task、internal delegation、executor bucket 與 async_stop 原始碼，供核對 eager-before-registration 根因。

## 最終完整回歸（closure-*，全部 exit 0，全部 0 skips）

| 執行 | 實際數目 |
|---|---:|
| Core 2026.9.1 framework | 100 PASS |
| Core 2026.10.2 framework | 100 PASS |
| 原封不動 quality 4 probes + 原始 native STOP probe，2026.9.1 | 5 PASS |
| 同上，2026.10.2 | 5 PASS |
| Pure Python 3.11 | 173 PASS |
| Pure Python 3.14 | 173 PASS |
| Node + required owned headless Chrome | 163 PASS、0 fail/cancel/skip |

各列有重疊，不能相加為不同測試總數。`verified-results.json` 已程式化核對命令、exit、數目、skip 與最終 hashes。

- `closure-ruff/`：active Ruff 0.17.1，custom_components/tests 全 PASS。
- `closure-format/`：僅 owned 兩檔 format check PASS。
- `closure-compile-3.11/`、`closure-compile-3.14/`：各 compile 31 Python 檔案，無寫入 repo pycache。
- `closure-audit/`：5 JSON 有效；prefix 及 AlertRuntime-to-EOF 與 frozen archive 完全一致；原 18 test method bodies 原文字串一致；原 tracked 25 test files／249 methods 保持不變；目前新增 lifecycle 24 methods（18+6）。非 docs 的另外 54 tracked 檔案與 HEAD Git clean-filter blob 相符，另記錄其原始 SHA256。
- `js-syntax/`、`diffcheck/` PASS（diffcheck 保留 parent docs 的 LF/CRLF 警告）。
- `ruff-whole-tree/` exit 1：僅原 immutable Task3 evidence scripts 的 62 diagnostics，未修、未宣稱 global clean。

## 最終位元組 SHA256

- `custom_components/uninus_device_monitor/alerting_ha.py`: `49bfb0b20acf33f567e666f1f58fbf4eb5a751396e07b1cd2dc03fe583367357`
- `tests/ha_framework/test_guarded_store_lifecycle.py`: `3fe2baa61e6cf63029e34889240efd441b0b781de7419d2aca674a62708831fd`

## 證據與限制

全部新檔／snapshots／logs／臨時資料均在本 managed scratch root：`C:/Users/ivanl/.hermes/cache/scratch/m5-q1-fix-dds9wrmy/`。主要入口：本 REPORT、`verified-results.json`、`integrity-final.json`、`closure-matrix-summary.json`、各次 `execution.json`／`output.log`、`evidence-manifest.json`。早期 quality 兩次 import 失敗（runner 漏 tests/ha_framework PYTHONPATH）與格式 E501 失敗原樣保留，修正 runner／新加的一行格式後重跑，不作有效 GREEN 證據。舊原始 STOP probe 的 cleanup 提早釋放 stop listener，因此 SDK final-write stage 仍有 task-running warning，原樣保留；不是新 tests 的 orphan handler diagnostic，亦未包裝成無警告結果。

未修改 parent docs／歷史 proof、PolicyStore／policy tests、source/ack domain、setup/unload、Card、CI；未 live HA／裝置／credential 存取，未 commit/push/merge/deploy/release，未建立 repo .venv／uv.lock。僅執行本地隔離 Core 和 owned Chrome 回歸。既有 identical-write swallowed native failure 問題及更廣 lifecycle／PolicyStore 不在本修正範圍，沒有合併進來。本實作自測不是獨立 SPEC／QUALITY approval；最終 hashes 已變更，須以這組 bytes 重新審核。另依 agent 記憶規範補入 test-driven-development skill 的第一 executor／真 STOP Stage 2 測試注意事項（非 repo 檔案）。
