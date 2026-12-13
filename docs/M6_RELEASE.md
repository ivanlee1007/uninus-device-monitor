# M6 發行證據（HACS release）

狀態：**準備中**（2026-12-12 用戶選定方向；發行執行屬外部副作用，逐項報備）。

## Release artifact

| 項目 | 值 |
|---|---|
| 版本 | 0.7.0（manifest／pyproject／const.VERSION／card CARD_VERSION 契約一致） |
| zip | `dist/uninus-device-monitor-0.7.0.zip`（23 檔、無 `__pycache__`／`.pyc`） |
| zip sha256 | `d2827f87deed2fca0ffdce5b719998101ac1832c2ae53827f4c66b4301c23eff` |
| 組建方式 | `scripts/build_release_zip.py`（CI job `release-zip` 同腳本產 artifact） |

## Gates

| Gate | 狀態 |
|---|---|
| 版本契約測試（RED→GREEN bump） | ✅ 2026-12-12 |
| Card 契約迴歸（0.7.0 bump 後） | ✅ card.test 零 ✖ |
| CI（含 release-zip job） | ⏳ 待 exact-head 結算 |
| M6-3 乾淨實例＋HACS 安裝 gate | ⏳ 待執行（HACS 上游 release 下載＝外部讀取，先報備） |
| M6-4 升級／回滾演練 | ⏳ 待執行 |
| M6-5 tag `v0.7.0`／GitHub release | ⏳ **外部副作用，逐項報備後執行** |
| release 後乾淨實例真實 HACS 链路重跑 | ⏳ 待 M6-5 |

## 外部副作用報備記錄

| 日期 | 動作 | 核准 |
|---|---|---|
| — | （尚無） | — |

## 邊界

不操作正式站 `.222` 或實體設備；完整 M5 backlog 不因本計畫擴張。
## M6-3 proxy gate 結果（.223 real-instance、2026-12-12）

**偏離記錄**：本地乾淨實例 gate 被主機能力阻塞——HA Core 拒绝 Windows 原生執行（"only supports Linux, OSX and Windows using WSL"）、WSL2 無 Hyper-V（HCS_E_HYPERV_NOT_INSTALLED，set-version 1 亦失敗）、無 Docker。用戶選定以 `.223:8123`（HA 2026.12.2）作 real-instance proxy gate。

| 項目 | 結果 |
|---|---|
| 0.7.0 bytes 部署 .223（manifest／const／www card 經 File editor） | ✅ bytes 與 zip 一致（370／604／136171） |
| served card sha256 == release zip card | ✅ `8d86686700e361fe…` |
| config entry load（REST flow create_entry） | ✅ state=loaded |
| integration runtime（WS inventory／alerting） | ✅ 活著（alerting rev 保存） |
| storage 随 entry 刪除保留（不刪稽核歷史） | ✅ rev 未重置 |
| 移除／重裝演練（DELETE entry → flow 重裝） | ✅ delete 200、create_entry 200、entry loaded |
| **移除後 runtime service 殘留** | ❌ **缺陷**：`evaluate_health` service 在最後 entry 刪除後仍註冊至重啟（`async_unload_entry` 無 `async_remove`；service 於 `async_setup` 註冊）——違反 M6「移除不遺留 runtime service」驗收；**release 前需修復 slice（TDD）** |

**方法學陷阱**：HA 2026.12 `/api/services` 回傳 **list**（`[{domain, services}]`）而非 dict；用 dict 解析會產生 false negative（本輪曾誤判 service 消失／存在）。

## M6-4 升級／回滾演練

⏳ 待執行（與 M6-3 殘留修復 slice 同批或之後）。

## Service 殘留缺陷修復（M6-3 gate 發現、2026-12-12）

- **缺陷**：`evaluate_health` service 於 `async_setup` 註冊、`async_unload_entry` 未移除 → 最後 config entry 刪除後 service 殘留至重啟，違反 M6「移除不遺留 runtime service」。
- **修復**：`async_unload_entry` 成功卸載後，若無其他 entry 残存（`hass.config_entries.async_entries(DOMAIN)` 排除自身）則 `async_remove(DOMAIN, SERVICE_EVALUATE_HEALTH)`（has_service 守衛）。
- **TDD**：新增 `tests/ha_framework/test_service_uninstall.py`（RED：service 殘留斷言失敗；GREEN：unload 後消失＋他 entry 存在時保留之對照斷言）；harness `test_operations_runtime.py` 加 `async_entries`／`entry_id`；`test_alerting_ha.py` mock 遷移加 `async_entries`（product 契約新增依賴 real Core API，harness 迁移而非production 防御）。
- **迴歸**：pure 182 OK；native ha_framework 全矩陣與 CI 結算見下。

| 項目 | 狀態 |
|---|---|
| pure 182 | ✅ |
| native ha_framework 全矩陣 | ⏳ 背景結算 |
| CI exact-head | ⏳ |
| M6-4 升級／回滾演練 | ⏳ |
| M6-5 release 核准 | ⏳ 用戶核准後執行 |

## 本機測試環境教訓（native ha_framework）

- **NODE 環境變數需 Windows 格式路徑**：git-bash 的 `$HOME` 展開為 `/c/Users/...`，傳進 Python subprocess 會造成 CreateProcess `WinError 2`；CI 以 `NODE: node`（PATH）設定的等价在本機須用 `C:/Users/.../node.exe` 全路徑。
- **TMPDIR／TEMP／TMP 須指向可寫目錄**：未設時部分測試以系統 temp 建立 storage，Windows ACL 會造成 `WinError 5` 存取被拒連鎖錯誤。
- **harness mock 遷移點**：product 契約新增 real Core API 依赖（本輪 `hass.config_entries.async_entries`）時，需同步遷移 `test_operations_runtime.py` 與 `test_selected_scope_card_wire.py` 的 SimpleNamespace mock；後者被 `test_operational_authorization`／`test_queued_mutation_security` 繼承，一處遷移覆盖三檔。 production 不做防御性 getattr（掩蓋 harness 缺口）。

## 結算

| 項目 | 狀態 |
|---|---|
| pure 182 | ✅ |
| native ha_framework 全矩陣（含 test_service_uninstall 2 項） | ✅ OK（第四跑；前三跑為環境缺陷：缺 NODE／MSYS 路徑／mock 未遷移） |
| card 契約 | ✅ |
| CI exact-head | ⏳ |

## M6-4 升級／回滾演練（.223 proxy、2026-12-12）

- drill zip：0.7.1 版本字串替换（manifest／const／card），sha256 `03bd648b…`、card `2414e62d…`；上傳 .223 後 served card == drill bytes、含 0.7.1 ✓。
- 回滚：以 **release v0.7.0 zip 解壓 bytes** 重上传三檔；served card sha256 `8d866867…` == 0.7.0 release zip card、含 0.7.0 ✓。
- 教訓：drill 與回滚皆以 zip bytes 為 provenance（非工作樹），避免「部署的不等于發行的」。
- .223 runtime manifest 版本顯示需重啟才更新（本演練不重啟；served-bytes 與 zip manifest 版本已核對）。

## M6-5 发行（外部副作用、用戶 2026-12-12 核准）

| 動作 | 結果 |
|---|---|
| PR#16 squash 合并 main | ✅ `13d3d76` |
| tag `v0.7.0`（於 main head） | ✅ |
| GitHub release `v0.7.0`（asset `uninus-device-monitor-0.7.0.zip`、88586 bytes、sha256 `d2827f87…`） | ✅ https://github.com/ivanlee1007/uninus-device-monitor/releases/tag/v0.7.0 |

## M6-3b HACS 真實安装 gate（.223 temporary、验完移除 HACS）

⏳ 進行中。

## Marketplace 提交（用戶 2026-12-12 選定方向：HA Marketplace 可安裝形式）

背景：HA 2026.11 起 Marketplace 內建於 Core；HACS action 與 Marketplace 只讀公開倉。本機無 Linux/Hyper-V/Docker 使 .223 HACS temporary gate 不可行（HACS zip 2260 檔 vs File editor 單檔通道），用戶改選 Marketplace 路線並核准倉庫轉 public。

| 項目 | 狀態 |
|---|---|
| 倉庫 visibility | ✅ public（用戶核准；後果：stars/watchers 清零、Actions 日志公開） |
| manifest | ✅ issue_tracker＋codeowners＋key 排序（hassfest ERROR 修復；squash 重複 key  Artifact 经 PR#19 清除） |
| brand icon | ✅ `custom_components/uninus_device_monitor/brand/icon.png`（HACS brands check） |
| HACS action | ✅ main success（48980410456） |
| Hassfest action | ✅ main success（48980179839；CONFIG_SCHEMA warning 保留、不阻斷） |
| LICENSE | ✅ Apache-2.0（用戶核准，與 sibling 公開倉一致；README 授權章節更新） |
| release v0.7.0＋zip asset | ✅（M6-5 已記錄） |
| description／topics／issues | ✅ 既有 |
| catalog PR | ⏳ **hacs/default#16250**（待 HACS team review；review 通過後 Marketplace 可安装／更新） |

M6-3b 重新定義：Marketplace 链路 gate 待 catalog PR 合并後，於使用者瀏覽器經 Marketplace custom repository link 或 catalog 安裝驗證（agent session 之 Marketplace 面板表格不載入＝已知環境限制）。

## M6-3b .223 安装测试（2026-12-12、用户授权 restart）

拓跋更正：.223 为 **Supervised 安装**（hassio config entry 存在）→ `homeassistant.restart` service 可用，restart 经 REST 执行（先前「无 supervisor」判断错误）。

| 测试 | 结果 |
|---|---|
| restart 后 entry 自动 loaded | ✅ `01M9NA43AP6R395T1N9XE8FV3D`（后 uninstall 测试重建为 `01M9NAPFRZYED1N7R2FJK925R9` loaded） |
| service 注册 | ✅ |
| evaluate_health 负路径（未监控 entity） | ✅ 400 "Entity is not monitored or unavailable"（fail-closed） |
| evaluate_health 正路径（监控中 helper） | ✅ 200 level=healthy reasons=[] |
| monitoring 写入／读回／还原 | ✅ rev 24→25（helper）→26/28（还原空） |
| card live 渲染（import 部署模块＋真实 hass、shadowRoot 读取） | ✅ helper 列＋操作历史证据列＋CARD_VERSION 0.7.0 |
| uninstall 残留（此 runtime＝修复前代码） | ⚠️ DELETE entry 后 service 仍注册至 restart＝残留缺陷重现确认；修复在 main、随下一 release（v0.7.1）出厂 |
| Marketplace 面板（agent session） | ⚠️ 仍空白（#26）；WS 指令名不可猜（13 候选全 Unknown）；catalog 路径待 hacs/default#16250 review |

方法学：HA WS connection 要求 message id 单调递增（否则 ERR_ID_REUSE "Identifier values have to increase."）；monitoring_catalog 分页需带同一 catalog_id＋next_cursor；File editor 面板于 agent session 路由切换后可能空壳（无 iframe），验证改以 WS/REST 为主通道。

## Marketplace WS API（agent 可驱动、不需面板 UI）＋ .223 v0.7.1 安装（2026-12-12）

前端 chunk 38161（`frontend_latest/38161.*.js`）导出之 Marketplace WS 指令（`hass.callWS`）：

| 指令 | 參數 |
|---|---|
| `marketplace/repositories/list` | — |
| `marketplace/repositories/add` | `repository`（owner/name）、`category` |
| `marketplace/repositories/remove` / `detect` / `clear_new` | `repository` / `repository` / `repository`或`categories` |
| `marketplace/repository/info` / `releases` | `repository_id`（數字 id） |
| `marketplace/repository/install` | `repository`（**數字 id**，非 owner/name）、`version`（tag 如 `v0.7.1`） |
| `marketplace/repository/uninstall` / `refresh` / `beta` | `repository` / `repository` / `repository`+`show_beta` |

清單欄位為 `full_name`／`id`／`installed`／`installed_version`／`local_path`。

### .223 安装结果
- `repositories/add` ivanlee1007/uninus-device-monitor（integration）→ id 1354809511、`detect` 回 categories=[integration]；
- `repository/releases` 回 v0.7.1／v0.7.0；
- `repository/install`（id＋v0.7.1）→ 回 null（成功）：served card sha `2414e62d…` == release zip card、entry 原地更新 loaded；
- **未解矛盾**：restart 後 uninstall-fix 行為測試仍見 service 殘留（DELETE entry 後 service 在），但 release zip 的 `__init__.py` sha `b2752eec…` 確含 fix、且 served card 確為 zip bytes。可能原因：.223 磁碟 `__init__.py` 未被 Marketplace 写入（或寫入他處）、或 live unload 路徑擲例外中斷 removal 段。诊断需 HA log 或檔案讀通道（agent session File editor 空壳、無 log 存取）——**留待用户端通道恢复或提供 log**。
- 測試後還原：entry 重建 `01M9NBHX…` loaded、monitoring rev 28 空、card HTTP 200。

## 官方 install/uninstall 契約對齊（2026-12-12、用戶指示查原廠文件）

來源：contributors.home-assistant.io `core/integrations/config-entries/`、blog 2025-02-19「Changed config entry state transitions」（core PR #138522）、`marketplace/how-it-works`、home-assistant.io marketplace 文件。

**Config entry 契約**
- `async_unload_entry`：state 先設 `UNLOAD_IN_PROGRESS` 再呼叫；回 False → `FAILED_UNLOAD`。
- 最後 entry 清理官方簡化形（min HA ≥ 2025.3）：`if not hass.config_entries.async_loaded_entries(DOMAIN):` 釋放共享資源／unregister services（unload 期間自身不在 loaded 清單）。
- entry 自 `hass.config_entries` 移除**後**才呼叫 `async_remove_entry`。
- 本整合原写法（`async_entries` 全態＋排除自身）在有非 loaded 殘留 entry 時會誤留 service；已對齊官方形＋TDD（`test_service_uninstall.py` 改 mocks `async_loaded_entries`；RED→GREEN；harness 三處 mock 遷移）。

**Marketplace 契約（官方）**
- Integration 安装到 `custom_components/<domain>/`；寫檔後校验 manifest domain/version，失敗還原檔案。
- 已 loaded 之整合的更新／移除**需要 restart**（Marketplace 開 repair 附 restart 按鈕）。
- 整合仍 configured 時**不可 uninstall**；须先移除 setup（View integration 或 Delete and uninstall）。
- .223 的 service 殘留矛盾（zip `__init__` 含 fix、served card 為 zip bytes、restart 後 DELETE 仍殘留）**仍待 log 诊断**；官方契約不改变此矛盾需要 runtime log 或檔案通道的事實。本輪不再盲試 .223。

**本地 native 矩陣**：51 errors＝`KeyError: 'NODE'`、5 failures＝WinError 5 storage 权限＝環境性（與既往同類）；gate 以 CI `ha-framework` job（Linux＋NODE）為準。

## .223 實機驗證 v0.7.4（2026-12-12、M6 驗收閉環）

- 法證通道：File editor addon（`core_configurator` supervisor addon）ingress API 直讀磁碟——
  `GET {ingress}/api/listdir?path=…`（含 mtime）、`GET {ingress}/api/file?filename=…`；
  证实 disk `__init__.py` 為新版（含 finally／async_loaded_entries）、全檔 mtime 同 install 時刻、無 __pycache__；
  殘留真凶＝integration-level 注册的 `acknowledge_alert`／`pause_rule_notifications`／`resume_rule_notifications`。
- 验证链（v0.7.4、Marketplace WS install、restart 以 connection-refused 证实真重启）：
  entry loaded → DELETE → `/api/services` domain residue **[]**（四服務全Removed）→ re-add → entry loaded＋四服務重注册。
- 观察更正（2026-12-12 复核实证）：先前记的「update 後 entry 消失」实为 v0.7.3 验验收时 self-delete 未重建所致（v0.7.4 install 前 registry 本无 entry）；entry `01M9NGPD` 经真实 restart 存活（loaded＋四服务）——installer 无删 entry 行为，non-issue。
- Open item 1（pagination flake）**已根因**：test clock override 用 `created + 300`，binary float 下 `(created+300)-created` 可能＝299.99999999999994 < 300 → expiry 静默通過（diag run 48999467867：same_obj=True、clock=lambda、store_probe=no-raise）。修复＝override 改 `+301` 留裕度；产品码 expiry 语义不变。先前「stale one-off」判断撤回。
- .223 終態：entry `01M9NGPD…` loaded、card 0.7.4（served sha == zip sha `391d6d76…`）。

## Local reproduction (Windows, 2026-12-13)

- `scripts/run_tests_local.sh` requires `NODE` (node.exe；card-wire native tests shell out) and `PYTHON` (HA venv python)。This machine: `NODE=C:/Users/ivanl/AppData/Local/hermes/tools/node-26.12.1-win32-x64/node.exe`、`PYTHON=C:/Users/ivanl/AppData/Local/hermes/cache/scratch/udm-ha-venv/Scripts/python.exe`。
- With both set: pure suite OK＋ha_framework **217/217 OK**（the former "5F/51E environmental" baseline was entirely missing-env; the WinError5/JSON log lines during the run are the fault-injection tests' own asserted paths, not failures）。
- CI remains the gate for merges; the local script is for fast iteration only.

## Release asset line endings (2026-12-13, gate runs 49106627142/49106966638/49107347142 diagnosis)

- The v0.7.4 tag tree has **mixed line endings**: `www/uninus-device-monitor-card.js` was committed with CRLF (136171 B), the `.py` files are LF (`__init__.py` 9774 B).
- The published asset `uninus-device-monitor-0.7.4.zip` was zipped through a Windows build that normalized text files to CRLF (`__init__.py` becomes 10012 B); the asset therefore does **not** byte-match the tree for LF files.
- HACS installed the **tag source archive** (tree bytes), not the asset zip (asset naming did not match HACS's expectation), so installed bytes == tree bytes.
- The tag archive also carries a stale committed evidence snapshot at `docs/evidence/monitoring-focus-delta-review-20261212/proof/reviewed-inputs/custom_components/.../uninus-device-monitor-card.js` (133776 B, LF); gate path matching is anchored under the archive top directory so it can never be mistaken for the installed tree.
- Gate invariants: installed bytes == tag archive bytes **raw**, and == asset zip bytes after normalizing CRLF→LF on **both** sides. Future release builds should zip via `git archive` (or on Linux) so asset bytes equal tree bytes exactly.

## HACS install-chain gate: PASS (2026-12-13, run 49107875116)

Full chain green on the first run after nine iterations (py3.14→boot-log→--quiet→client_id→ws-auth-prompt→docker image→entry seed→ws frame limit→byte-equality anchoring):

1. HACS custom repository registered (`hacs/repositories/add`)
2. Real HACS release download (`hacs/repository/download` v0.7.4)
3. Installed bytes == tag archive bytes (24 files, raw)
4. Installed bytes == release asset bytes (24 files, both-side CRLF-normalized)
5. `docker restart` real rescan; config entry loads; the four services register
6. Served card bytes == release zip bytes
7. Entry delete → zero service residue; HACS uninstall → files removed

The workflow also runs automatically on every `release: published`, so future releases re-run this gate (M6-5 requirement).

## v0.8.0 / v0.8.1 (2026-12-13)

- **v0.8.0**（asset sha256 `0dbc83b9…`，112213 B，ubuntu CI build＝tree bytes）：M5 B1–B5 首發。Gate run 49109510895 全鏈走到 uninstall 段抓出真缺陷：`close_alert`（M5-B3 新增）不在最後 entry unload 移除清單→殘留 1 個 service。
- **修復 #59**：移除清單補 `close_alert`；測試改斷言「uninstall 後 DOMAIN 服務字典全空」。RED 以 revert 修復重現（FAILED 1）、GREEN 259/259（ha_framework）。
- **v0.8.1**（asset sha256 `46e2accd…`，112220 B）：patch release；gate run **49111656092 全鏈 PASS**（repository→下載→26 檔 byte 雙源驗證→restart→entry+services→served card→**uninstall 零殘留**→HACS 移除檔案）。
- 教訓：gate 的價值正在此——release 後自動重跑讓「新服務漏進 unload 清單」這類契約缺口無所遁形；unload 移除清單與服務註冊清單必須同源（或測試以全字典斷言兜底）。
