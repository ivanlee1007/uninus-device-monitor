# Fresh independent JOINT SPEC：PASS

本結論僅核准 frozen Store corrective foundation 的 **SPEC 符合性**，不是 QUALITY 自我核准、不是完整 M5、owner/lifecycle/admission/gate/writers/v2/Card wiring 核准，也不保證後續所有 STOP stages 或 process destruction。沒有具體阻擋項。下一關仍須獨立 QUALITY。

## 精確候選

Repo：`C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live`

HEAD：`e091aa85b326676dd6430bd7344f431072438851`

| 檔案 | raw SHA256 |
|---|---|
| custom_components/uninus_device_monitor/alerting_ha.py | `9401fa5f8b1720ee63e5c0d99ebcee201a9ffee0ef5870e0502d71677e9dd205` |
| tests/ha_framework/test_guarded_store_lifecycle.py | `3362caa4380944c67233df45c3f43e0e12e793332c17f6081193eb8dbe2ca0c5` |
| custom_components/uninus_device_monitor/operation_policy_store_ha.py | `42c76c590558b0325f43c8f3535c62eed76e38d49798f794c3c25af92b03f39c` |
| tests/ha_framework/test_policy_store_native_stop.py | `2df265f47774fb52b8492aa5686cc36389efa656b5e89f5dc73d76264991d26b` |

上述四檔另存 `frozen-candidate/`。開始與結束 inventory 比較：production/tests 全樹未變；parent 新增的 `docs/M5_STORE_STOP_JOINT_VERIFICATION.md` 屬允許的 metadata，不以 worktree 不乾淨判失敗。

## 本 reviewer 實跑（不冒用 parent 執行）

全部以 offline uv、Python 3.14、真實 HA SDK；設定 `NODE=C:/Users/ivanl/.hermes/tools/node-26.7.0-win32-x64/node.exe`、`PYTHONDONTWRITEBYTECODE=1`、reviewer 新 TMPDIR/TEMP/TMP，PYTHONPATH 包含 repo/tests/ha_framework/reviewer。

| 實跑組別 | HA 2026.9.1 | HA 2026.10.2 | skips |
|---|---:|---:|---:|
| native framework 完整 discovery | 115 PASS | 115 PASS | 0 |
| 原始 quality probes 4 + 原始 actual STOP probe 1（原檔 byte-exact 複製） | 5 PASS | 5 PASS | 0 |
| 原始 policy probe 五個 run_scenario 函式，新的獨立 assertion wrapper | 5 PASS | 5 PASS | 0 |
| 新的 policy registration 邊界 probe | 1 PASS／6 error×operation 組合 | 1 PASS／6 組合 | 0 |
| 四條 RED→GREEN stage-byte replay | 4 對，RED 確實斷言失敗／GREEN 全通過 | 4 對，RED 確實斷言失敗／GREEN 全通過 | 0 |

native + 原 probes 共 240 unittest executions；新 registration 共 2 methods／12 error combinations；replay 16 processes／24 unittest executions／8 pairs。另有 10 個成功的原始 policy scenarios。這些數量由 `finalize_review.py` 程式核算，非心算。含保留的 wrapper 初次失敗，共 26 個 review subprocesses；不可將此數字誤認成 cases。

完整命令、實際 exit、count、output SHA 在各組 `execution.json`、`output.log`；彙總為 `native-results.json`、`adversarial-results.json`、`policy-final-results.json`、`replay-results.json`、`verdict.json`。

## SPEC 檢查結果

- GuardedStore：整筆 transaction 在 first yield 前選定 public HA creator 且 `eager_start=False`，在 first executor submit 前進入 Core ownership。legacy 無 task API fake 保留 asyncio fallback；實際 creator 拋錯不 fallback，close 未啟動 coroutine 後原錯誤重拋。runtime/type/cancellation 三種 creator error 的 load/save 都驗證 zero I/O、zero fallback、closed coroutine、error identity。
- Guarded transaction 包含 preflight/native/postflight 或 diagnostics/native save/physical readback。反覆 caller/drain cancellation 不取消 child；取回 late error，再保留首次 CancelledError（包含 empty args）。drain 在 BODY 開始時捕獲 operations，不等後來工作，不關閉 admission、不額外 serialize。
- Guarded terminal CoreState 檢查位於 diagnostics await 之後、native async_save 之前，無中間 yield；stopping/final_write/stopped 不 raw-save、不 staging、不 final-write，既有相同 bytes 不能冒充成功；not_running/starting/running 仍可寫。
- policy production diff 僅 `_drain` creator 改用 public HA `async_create_task(... eager_start=False)` 及 creation failure close/re-raise；原 1/1、atomic=True/private=False factory、8MiB 單 descriptor 嚴格 load、exact native Store/task/payload observer、獨立 physical readback、alias mutex、quarantine/reconcile 沒有被重寫。
- 真實 `hass.async_stop(force=True)` 的 Stage 2 held-alive 下，兩 adapters 都有獨立 proof：first diagnostic/load、entered atomic write、postcommit readback 仍受 ownership，source/ack 或 source/policy/alias locks 不提早釋放，Future 不被當作 background 取消，observer 不提早還原。readback 在 caller 結束前完成。不是僅 set_state 的替代試驗，也不是 process destruction 藉口。
- 獨立 policy wrapper 調用未修改的原始 run_scenario 函式，未調用故意鎖定舊 source `04b7...` 的 main；額外 assert 實際 STOPPING、locks、未取消 Futures、tracked first submissions、物理 revision/bytes、observer restore、完整 readback、失敗 quarantine、無 loop diagnostics。五個 scenarios：write_success/write_denied/load_read/readback/first_diagnostic。
- 新 adversarial registration probe 加測 policy load/save × TypeError、empty-args CancelledError、直接 BaseException；全部保留 exact error object、closed coroutine、zero executor I/O、原 bytes、解鎖且無 observer 汙染。
- native denial fixture 已讀取跨平台分支：Windows 真實 held-open file/MoveFile failure；非 Windows 以不可 replace 的真目錄造成失敗，不是偽造 writer result。本次實跑 Windows，**沒有宣稱已在 Linux 跑過**。

## 獨立 replay provenance

每次 replay 都在本 reviewer 新 `replay-trees/`，以同一候選 ancillary files 為基礎，只覆蓋歷史 source/test 原 bytes；不修改原 repo、舊 evidence 或 SDK。每對 RED/GREEN 的整份 test bytes SHA 相等；對應最終候選與最後 GREEN source/test 的 AST 等價檢查通過（policy 最後 GREEN 當時僅 2 tests，現有 12 tests 內仍保留那 2 個方法原 AST）。

| chain | source RED → GREEN | 實際 assertion |
|---|---|---|
| Guarded actual STOP | `499fe898f4773ccb0264666a5ce829b74ca4bbb1b173b26ee9bd21140470c063` → `49bfb0b20acf33f567e666f1f58fbf4eb5a751396e07b1cd2dc03fe583367357` | RED caller escaped actual atomic I/O during STOP；GREEN 1 PASS/pin |
| policy actual STOP | `04b7f657dd7943b4383f6ad9c8a688f4a208659fad3f79f399f63a85bb1d44e4` → `37bb9377140cb17a0e4d24930b2012cfdee0407554627a9ccf08d84b559e2a70` | RED caller released before executor settlement；GREEN 1 PASS/pin |
| policy registration cleanup | `37bb9377140cb17a0e4d24930b2012cfdee0407554627a9ccf08d84b559e2a70` → `42c76c590558b0325f43c8f3535c62eed76e38d49798f794c3c25af92b03f39c` | RED CORO_CREATED 非 CORO_CLOSED；GREEN 1 PASS/pin |
| Guarded registration cleanup | `49bfb0b20acf33f567e666f1f58fbf4eb5a751396e07b1cd2dc03fe583367357` → `9401fa5f8b1720ee63e5c0d99ebcee201a9ffee0ef5870e0502d71677e9dd205` | RED 三 variants 都未 close；GREEN 3 PASS/pin |

整份 test hashes、精確歷史來源見 `replay-provenance.json`。policy registration 歷史只留 2026.10.2 RED：本 reviewer 明確使用該 **同一份 snapshot bytes** 在 2026.9.1 獨立重現 RED，沒有捏造舊 pin 的歷史 run。

## Preservation／歷史完整性

`preservation.json` 與可執行 `verify_preservation.py` 記錄：

- 52 個非 metadata tracked files 對 HEAD canonical-EOL 未變，其中全部原始 25 個 tracked test files。
- GuardedStore 前綴及 AlertRuntime 至 EOF canonical-EOL 未變；原 18 個 Guarded test methods AST 未變，現為 27 methods。
- 原 policy 40-method 整檔 raw SHA 仍為 `eedfc8de73634a787956d31c380ded9b7da7e8d8d6ff7ee75b48761f4c2f41e3`。
- 原 policy engine raw SHA 仍為 `739e3994ccc3b9b58b02f4d0e16a45baf0cee4d12e59c98247ff6d9275f0858f`；55 pure methods 未變。新 native policy file 12 methods。
- Guarded fix `evidence-manifest.json` 的 204 entries 全部實際重算符合；policy fix `EVIDENCE_SHA256.json` 的 1305 entries 全部符合。
- recovered Guard cleanup 的各 run.json/raw.log SHA 實際對核；RED metadata 為 exit 1、GREEN 為 exit 0；舊 nodeless full runs 仍 exit 1，沒有以外層 runner exit 0 洗成 PASS。
- 原 policy 函式 wrapper 的每 pin SDK Python 檔案 before/after SHA freeze 相等：2026.9.1 為 10029 files、2026.10.2 為 10280 files（含 atomicwrites）；scoped source before/after 也相等。
- 不重做先前已驗證的所有舊 TDD phases；本輪聚焦上述新 STOP 與 registration 四鏈獨立 replay。沒有將 parent pure/Node/browser runs 宣稱為本人執行；本輪未另跑 browser、pure 或全 repo Ruff，也不主張全 repo clean。

## 透明保留的非阻擋事項

1. 本 reviewer wrapper 初次把 CoreState 的字串錯比成 `CoreState.stopping`，而實際字串是 `STOPPING`；兩次初跑 log 仍保留 `policy-original-*/`（exit 1）。只修 reviewer wrapper 的比較，改用新 output root `policy-artifacts-v2/`／新 run labels，五 scenarios 雙 pin 均 PASS。沒有改 candidate 或原 probe。
2. Guarded STOP 的 **舊 RED** 在 2026.10.2 replay 除明確 caller-escaped assertion 外，另有 Windows tempfile cleanup WinError32；這正發生在原來的 I/O 提早逃脫路徑。完整原 log 保留，沒有刪除或歸零；同 snapshot test 的 GREEN 無此失敗。
3. 原始 STOP probe 仍輸出 Core「task was still running after final writes shutdown stage」warning；保留，不改 handler 隱藏。這不是 orphan exception；本 verdict 僅承諾本次 Stage 2/owned-I/O slice。
4. 舊 report 將 163 cases 誤寫 browser version gate 的歷史內容未改；本 reviewer 不採用此錯誤 gate，不要求 browser upgrade。

## 寫入範圍

僅新建本 reviewer 目錄 `C:/Users/ivanl/.hermes/cache/scratch/m5-joint-spec-independent-i01i0hne/` 之 runner、wrapper、新 probe、frozen/replay copies、temp、JSON 與 logs/report。沒有修改 production/tests/舊 evidence/SDK；沒有 fix、commit、push、merge、deploy、live HA、browser、device 或 credentials 操作。
