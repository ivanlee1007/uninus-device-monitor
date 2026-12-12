# Task4C1a 政策 Store：真實 Core STOP Stage 2 唯讀調查

## 結論與審查處置

**已確認 approved policy Store 本身有相同的 executor 取消／實體 I/O 生命週期缺陷；不是只有另一路 GuardedStore 有問題。**

Home Assistant **2026.9.1 與 2026.10.2** 均在真正的 `hass.async_stop(force=True)` Stage 2、真正 STOP listener 仍阻擋關閉時重現。實體執行緒尚未離開 gate，政策呼叫已以 `CancelledError` 結束，source、policy、adapter/alias 三層鎖均已釋放；寫入案例的 exact-attempt observer 也已還原。

**應重開既有 Task4C1a SPEC／quality approval，完成政策 Store 自身的修正與兩版本原生回歸之前，不得進行實際 runtime wiring。** 另一路 GuardedStore 修正的 ownership 範圍不能豁免這個已核准來源上的失敗。

本次沒有修改 production、既有測試、SDK、舊探針／舊報告；沒有 commit、push、部署、live HA、瀏覽器、裝置、憑證或另一修正代理的產物讀取。僅在此全新 scratch 目錄建立調查程式、輸出與原生 `.storage` 證據。

## 精確來源與執行環境

Repository：`C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live`

HEAD：`e091aa85b326676dd6430bd7344f431072438851`

| 測試目標 | SHA-256，執行前後相同 |
|---|---|
| `custom_components/uninus_device_monitor/operation_policy_store_ha.py` | `04b7f657dd7943b4383f6ad9c8a688f4a208659fad3f79f399f63a85bb1d44e4` |
| `custom_components/uninus_device_monitor/operation_policy_engine.py` | `739e3994ccc3b9b58b02f4d0e16a45baf0cee4d12e59c98247ff6d9275f0858f` |
| `tests/ha_framework/test_operation_policy_store.py`，僅凍結／讀取，沒有重跑既有 40 項 | `eedfc8de73634a787956d31c380ded9b7da7e8d8d6ff7ee75b48761f4c2f41e3` |

另凍結 policy validator/domain 來源及兩個既有 policy tests；完整六檔 SHA 見 `freeze-before.json` 與各版本 `freeze-before.json`、`freeze-after.json`。**不對整個 worktree 宣稱未變動**；其他代理有不相交的工作權限。

原生探針實際使用 uv managed **Python 3.14.5 / Windows 10 10.0.19045**。沒有使用 repository venv／lock、巨大 cache 複本或 Node；本次不需要 Node。

SDK 的 `homeassistant` 與 `atomicwrites` 全部 `.py` 檔在 probe 前後及 supplemental probe 後再次比對：2026.9.1 共 **10029** 檔、2026.10.2 共 **10280** 檔，內容及集合均相同。這是 Python SDK source freeze，不是整個安裝目錄的 binary／metadata freeze。

相關 SDK SHA：
- Core 2026.9.1 `core.py`：`2d92d136433488735db82b7fea044908c9689e7f3b87f5f43aac6fce319473bc`
- Core 2026.10.2 `core.py`：`1fe2fcfb91fbb6edfb4450dad3ae5ebc4e325664770fedbd607d103d91ce4f19`
- 兩版本 `helpers/storage.py`：`4d6b26e730eeea198196e2eb01ffc55432d9e79c06a65dca307ce664192e8025`
- 兩版本 `util/file.py`：`a712b90357c897ee72e454eb89a6e1f10e94e09eecf03f908838203f933b41dd`

## 原生證據與實際結果

每個案例使用真正 `create_policy_store(hass, owner_is_current=lambda: True)`、真正 `OperationPolicyEngine`、approved validator 與原生 Store。factory 實測為 `atomic_writes=True`、`private=False`、version/minor `1/1`、預設 `serialize_in_event_loop=True`。alias adapter 確認共用同一 `_lock`。

唯一 domain fixture 是不相關 alert source 的 `lock`、空 alerts/rules document、available/revision snapshot，以及明確注入的 device-exists／clock；政策 engine 本身沒有替換。seed 也透過真正 factory 寫入 `_empty()`。寫入候選是實際 `async_set_suppression('device', 'd'*32, 60, 0, 'a'*32, actor_user_id='b'*32)` 所產生的完整 revision-1 ledger，原生磁碟資料再通過 approved `validate_document`。

呼叫一律由公開 `hass.async_create_task(..., eager_start=False)` 建立，並在啟動 STOP 前確認 caller 確實在 Core foreground task set 中。沒有把 caller 故意建立成未追蹤背景工作。

使用 instance-local barriers／observer／executor forwarding hook；沒有全域 filesystem patch、SDK timeout 調整、private task-set mutation 或自製替代 writer。寫入 gate 位於原生 executor 呼叫的該 Store `_write_prepared_data` instance wrapper；停住的是已進入的 executor thread。放行後呼叫原來 `_write_prepared_data`，由未替換的真正 native atomic writer 執行。**不宣稱在 gate 時 OS atomic replace 已經開始。**

| 新增案例 | 2026.9.1 | 2026.10.2 | 實體 I/O 放行後 |
|---|---|---|---|
| `write_success`：executor 已進入，正常原子寫入 | 確認 lifetime 失敗 | 確認 lifetime 失敗 | 真正落盤 revision 1；caller 早已取消；沒有 postwrite readback |
| `write_denied`：同樣暫停，Windows 真實檔案 handle 阻止 replace | 確認 lifetime 失敗 | 確認 lifetime 失敗 | 真正 native `WriteError: [WinError 5]`；原始 revision 0 bytes 不變 |
| `load_read`：完整實體 binary read executor 尚未完成 | 確認 lifetime 失敗 | 確認 lifetime 失敗 | read 正常完成，但已取消的 operation 不再消費結果 |
| `readback`：原生寫入已完成，postcommit readback executor 暫停 | 確認 lifetime 失敗 | 確認 lifetime 失敗 | readback thread 完成；disk revision 1，但政策 engine 未發布 |
| `first_diagnostic`：該次 `_load` 的第一個 corrupt-residue diagnostic executor 暫停 | 確認 lifetime 失敗 | 確認 lifetime 失敗 | diagnostic 正常完成；呼叫早已退出 |

兩版本的五個案例在放行前均記錄：

```text
Core state = STOPPING
STOP listener still held = true
async_stop done = false
physical executor done = false
caller done = true; caller outcome = CancelledError
adapter/alias lock = released
source lock = released; policy lock = released
selected executor Future = cancelled
```

`write_success` 與 `write_denied` 另確認 observer 在 thread 尚未結束前已還原成 **exact prior instance hook**；該 hook 記錄 native await 被取消，沒有正常完成 receipt。正常寫入的 postwrite physical readback 完全沒有執行。`readback` 案例的 observer 在 STOP 前已正常完成並還原，這是合法還原；該案例的缺陷是後續 readback 尚未完成，外層鎖卻已釋放，不能把它算作 observer 提早還原。

Windows 拒絕替換是真實 filesystem failure，不是注入假 WriteError。`util.file` 仍從實體執行緒寫出一筆 `Saving file failed` 原生日誌；不能宣稱錯誤完全沒有日誌。但 adapter 的 native await 已被取消，未持有／消費這個晚到錯誤，`helpers.storage` 的 async `Error writing config` 路徑也沒有執行。兩版本均無 loop orphan diagnostics；**沒有 orphan warning 不代表 I/O 所有權正確**。

所有 gate 都在 `finally` 放行；等實體 executor 結束後再放行 STOP listener，最後各實例確實到 `STOPPED`。沒有依賴 process／loop destruction 或任何 shutdown timeout；日誌也沒有 `Timed out waiting`。

原生 engine 的安全面仍有效：各失敗案例均 `available=False`、`error='storage_unavailable'`，published revision 維持 0。這避免誤報成功，但**不能修復提早解鎖／失去實體 I/O lifetime 的問題**。

## 政策專屬根因

1. approved `VerifiedPolicyStore._drain` 第 89–104 行用 `asyncio.create_task(operation)` 產生 raw child。公開 API 正確追蹤的 caller 不會讓 raw child 自動成為 HA tracked task。
2. 原生 `HomeAssistant.async_add_executor_job` 第 870 行起以 `asyncio.current_task() in self._tasks` 決定 Future bucket。實測 diagnostic、read、atomic-write、readback 都由未登記 child 提交，Future 進 `_background_tasks`。
3. 真實 `async_stop` Stage 2 先換掉 foreground set，隨即取消所有 background task/Future，再發 STOP event。probe 讀到確實取消的是該 executor Future；實體 thread 沒被停止。
4. 取消自 Future 注入 `_load`／原生 `_async_write_data`。`_drain` 的 child 因此成為 done/cancelled；`asyncio.wait` 只防 caller cancellation 傳入 child，**不防 Core 直接取消 child 所等待的 executor Future**。
5. `_save` 第 186–191 行 `finally` 提早還原 observer，第 192 行 readback 被略過；`_drain` 退出，使 adapter mutex 及真實 policy engine 的 source → policy locks 全部提前釋放。

這是同一機制在 **policy production factory** 的獨立重現，不是用 legacy GuardedStore 的結果推論政策失敗。

## eager_start 註冊順序：未來修正不可忽略

另外新增 SDK-only controlled ordering probe，不改任何政策程式：公開 `hass.async_create_task` 預設 `eager_start=True` 會先 `create_eager_task`，**其後才將 task 加入 `_tasks`**。

兩 pin 的 controlled barrier 都實測：
- `eager_start=True` 第一個 executor 提交時 task 尚未登記，Future 是 background；公開 create 回傳後 task 已登記；強制第一個 I/O 暫停／恢復且 yield 後的第二個 executor 才是 foreground。
- `eager_start=False` 第一與第二個 executor 都在登記後提交，皆 foreground。

主探針內另有無 barrier 的快路徑 ordering 記錄，該次 eager=True 的兩個提交均顯示 background；保留原始記錄，不把無 barrier 的第二個結果當成普遍順序保證。修正設計應以 SDK 程式碼及 controlled probe 為準，不能假設「改用公開 create_task，省略 eager_start」便保護第一個 diagnostic／load I/O。

**最小未來修正候選（沒有實作、沒有驗證修正成功）：** 讓 `_drain` 的 owned child 透過公開 HA task API，以明確 `eager_start=False` 登記後才開始 I/O，同時保留現有 cancel/drain/exception-consumption 與 lock ownership 語意。之後重跑本報告兩 pin 的所有真實 Stage-2 案例，包含最初 diagnostic、preflight read、atomic write、postcommit readback、late native error、alias/observer restoration；另需檢查後續 STOP stages／future wiring。不得靠更動私有 bucket、隱藏 tracking、設定 `set_state` 或放寬 assertion 過關。

## 執行、exit 與證據檔

全部新產物位於：`C:/Users/ivanl/.hermes/cache/scratch/policy-native-stop-wvrthkm6/`

主探針 `probe_policy_stop.py` SHA-256：`597d06f5c18b06162df4526a1190774850cdcc6a191faae8a08fc381fb96a521`

補充探針 `probe_eager_registration.py` SHA-256：`2b761da6cc1cdcdbc3439d0616543d248d352e998a66a577eb0ff01acb1b6e92`

實際執行模式（pin 分別替換為 `2026.9.1`／`2026.10.2`）：

```bash
export TMPDIR='C:/Users/ivanl/.hermes/cache/scratch/policy-native-stop-wvrthkm6/temp'
export TEMP="$TMPDIR" TMP="$TMPDIR" PYTHONDONTWRITEBYTECODE=1
export POLICY_PROBE_REPO='C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live'
export PYTHONPATH="$POLICY_PROBE_REPO;$POLICY_PROBE_REPO/tests;$POLICY_PROBE_REPO/tests/ha_framework"
uv run --no-project --offline --python 3.14 --with homeassistant==2026.9.1 python 'C:/Users/ivanl/.hermes/cache/scratch/policy-native-stop-wvrthkm6/probe_policy_stop.py'
```

- `run-2026.9.1.log`、`run-2026.10.2.log`：兩個 native probe process 均 **exit 1**，意義為有紀錄的 lifetime contract violation；不是 uv 安裝／import／harness 失敗。shell 用 printf 印出 native exit，因此 terminal wrapper 自己 exit 0，兩者不要混淆。
- 各 pin `results.json`、五個獨立 scenario JSON、保留的 `.storage`：精確前後狀態與磁碟資料。
- `eager-2026.9.1.log`、`eager-2026.10.2.log`、各 pin `controlled-eager-ordering.json`：補充 ordering probe 均 **exit 0**。
- `sdk-2026.9.1.txt`、`sdk-2026.10.2.txt`：已安裝兩版本 SDK 的原始方法／行號與 SHA；inspection 均 **exit 0**。
- `verify_evidence.py`、`verification.json`、`verification-uv.log`：重新解析 scenario 數量／狀態、controlled ordering、source/SDK 完整 source freeze 與 timeout 日誌，uv 執行 **exit 0**。
- 初次用 host `python` 執行完整額外 verifier 遭 terminal 的 180 秒逾時，`verification.log` 沒有內容；換用本次 probe 相同的 uv managed interpreter、較長 foreground timeout 後全部驗證成功。這不是 native STOP 的 timeout，也沒有以假資料替代。

## 不建立的保證

沒有重跑舊 40 項／94 項 suites，沒有把舊測試摘要冒充新證據。沒有驗證任何修正、最終生命週期註冊方案、多 Store／跨程序 CAS、任意外部 writer、斷電耐久性、實際 HA installation wiring 或其他 STOP stages 的完整正確性。first-diagnostic 案例是 seeded factory instance 的該次 `_load` 第一個 executor，不宣稱測過所有首次安裝／不存在檔案分支。alias 的實際共享 mutex 已證明解鎖，但沒有進一步發動競爭 alias 寫入以製造資料損毀。

本次證明已足以否決「approved policy Store 在真實 Stage 2 期間會持有外層鎖並 drain 所有已進入 I/O」這個既有宣稱；沒有證明會樂觀發布成功，實測恰為 quarantine。
