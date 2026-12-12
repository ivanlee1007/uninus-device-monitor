# Task4C1a actual Core STOP Stage2 修正交接

狀態：後端修正與原生 RED→GREEN 已驗證；仍待父代理獨立 JOINT、SPEC、quality 審查，未自我核准。

## 修改
- 僅修改 operation_policy_store_ha.py 的 task 建立邊界：public hass.async_create_task(..., eager_start=False)，註冊失敗則關閉尚未開始的 coroutine 並原樣拋出；不 fallback、不改 drain 演算法。
- 新增 tests/ha_framework/test_policy_store_native_stop.py，12 個 methods；使用真正 AlertEngine source、OperationPolicyEngine、production factory、native Store/atomic writer 與 actual async_stop(force=True)。
- 原 policy 40 methods 與整檔、GuardedStore source/24 methods、其餘 baseline source/tests 均保持 byte-exact；詳 preservation-and-static.json。

## TDD 與完整記錄
- 首個 write lifetime test：兩個 Core pin RED 均為真實 caller.done() 提前變 True 的 AssertionError；同一份完整 test bytes，在最小修正後兩 pin GREEN。
- 註冊失敗 coroutine cleanup：RED 為 CORO_CREATED != CORO_CLOSED；最小 cleanup 後 GREEN。
- 其餘 diagnostic/load/readback/aliases/repeated cancellation/late native replacement failure/eager SDK trap 為補充 coverage，不冒充新增 RED。
- 每次 run 都先保存完整 custom_components/tests bytes、hashes.json、command.json，再執行並保存未裁切 output.log、UTC 時間、exit code、log hash、source unchanged。INDEX.json 收錄所有命令及結果。
- 唯一 quality 失敗為新測試 E731；原始 ruff-final/output.log 保留，改成 def 後 ruff-final-r2 通過。

## 執行結果
| Run | Exit | Python cases | Node cases | Skips |
|---|---:|---:|---:|---:|
| browser-final | 0 | None | 163 | 0 |
| diff-check-final | 0 | None | None | None |
| format-check-final | 0 | None | None | None |
| format-check-final-r2 | 0 | None | None | None |
| framework-final-2026.10.2 | 0 | 112 | None | 0 |
| framework-final-2026.9.1 | 0 | 112 | None | 0 |
| framework-final-r2-2026.10.2 | 0 | 112 | None | 0 |
| framework-final-r2-2026.9.1 | 0 | 112 | None | 0 |
| green-2026.10.2 | 0 | 1 | None | 0 |
| green-2026.9.1 | 0 | 1 | None | 0 |
| neighbors-2026.10.2 | 0 | 11 | None | 0 |
| neighbors-2026.9.1 | 0 | 11 | None | 0 |
| original-scenarios-2026.10.2 | 0 | None | None | None |
| original-scenarios-2026.9.1 | 0 | None | None | None |
| owned-format | 0 | None | None | None |
| pure-final-3.11 | 0 | 173 | None | 0 |
| pure-final-3.14 | 0 | 173 | None | 0 |
| red-2026.10.2 | 1 | 1 | None | 0 |
| red-2026.9.1 | 1 | 1 | None | 0 |
| registration-green-2026.10.2 | 0 | 2 | None | 0 |
| registration-green-2026.9.1 | 0 | 2 | None | 0 |
| registration-red-2026.10.2 | 1 | 1 | None | 0 |
| ruff-final | 1 | None | None | None |
| ruff-final-r2 | 0 | None | None | None |
| runtime-versions | 0 | None | None | None |
| sdk-ordering-2026.10.2 | 0 | None | None | None |
| sdk-ordering-2026.9.1 | 0 | None | None | None |
| static-preservation-final | 0 | None | None | None |

## 實際觀察與限制
- Core 2026.9.1 / 2026.10.2 最終 framework 各 112 tests (100 baseline +12)，零 skip；pure Python 3.11.15/3.14.5 各 173 tests；Node 26.7.0 共 163 TAP cases，零 skip。這些互相重疊的矩陣不相加為 distinct total。
- 成功 atomic write 在 Stage2 完成 native attempt 及實體 readback 後，既有 post-stop guard 拋 StorageError、engine quarantine：磁碟 revision=1、published revision=0。不是可用的 SUCCESS。實際 Windows replacement denial 保留原 bytes/revision=0，WriteError 晚到仍完整 drain/收取，沒有 orphan handler diagnostics。
- 原始 probe_policy_stop.py bytes 保持不變；wrapper 僅呼叫其原 run_scenario 函式並把輸出導向全新 scratch。歷史 main 的 approved-pre-fix-hash guard 刻意不執行；未更改 assertion 或捏造原 script main GREEN。兩 pin wrapper exit=0、每 pin 五情境 violations=[]；原生實體檔案/詳細 JSON/SDK before-after hash 位於 original-scenarios-artifacts。
- 已直接檢視兩 pin SDK ordering。Stage2 會換掉 _tasks set；原 task 後續提交可能顯示 tracked=False（write 後 readback、first diagnostic 後 read）。本證據只保證所測 held-alive Stage2 的 lifetime，不外推後續 shutdown stage、timeout、event-loop/process destruction。
- **瀏覽器版本 gate 未滿足**：指定 chrome.exe 的實測 ProductVersion 為 155.0.8059.82，不是要求的 Chrome163。owned headless 合成測試全過，但不宣稱完成 Chrome163 gate；未擅自下載/更換瀏覽器。
- Python syntax 以 compile(bytes, filename, exec) 檢查（不在 repo 產生 pycache），JSON/JS syntax、active Ruff custom_components/tests、owned format、git diff --check 通過；未宣稱 global lint clean 或清除舊 Task3 immutable diagnostics。
- 未存取 live HA/browser/device/credential；只啟動測試自有 headless Chrome。未 commit/push/merge/deploy/release；runtime wiring 保持暫停。父代理 dirty docs 不由本子代理修改。

## 精確 SHA-256
```json
{
  "custom_components/uninus_device_monitor/operation_policy_store_ha.py": "42c76c590558b0325f43c8f3535c62eed76e38d49798f794c3c25af92b03f39c",
  "tests/ha_framework/test_policy_store_native_stop.py": "2df265f47774fb52b8492aa5686cc36389efa656b5e89f5dc73d76264991d26b",
  "custom_components/uninus_device_monitor/alerting_ha.py": "49bfb0b20acf33f567e666f1f58fbf4eb5a751396e07b1cd2dc03fe583367357",
  "tests/ha_framework/test_guarded_store_lifecycle.py": "3fe2baa61e6cf63029e34889240efd441b0b781de7419d2aca674a62708831fd",
  "tests/ha_framework/test_operation_policy_store.py": "eedfc8de73634a787956d31c380ded9b7da7e8d8d6ff7ee75b48761f4c2f41e3",
  "custom_components/uninus_device_monitor/operation_policy_engine.py": "739e3994ccc3b9b58b02f4d0e16a45baf0cee4d12e59c98247ff6d9275f0858f"
}
```
