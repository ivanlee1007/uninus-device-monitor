# M5-B5 進階歷史／匯出 — 交付證據（2026-12-13）

任務：kanban t_9b982b28（M5-B5 advanced history / export）。分支：`feature/m5-b5-history-export`（base main@7bd9679）。
範圍：docs/plans/2026-12-13-m5-backlog.md §B5。邊界：未操作 `.222`／`.223`；無 production 變更；版本維持 0.7.4。

## 交付內容

- `custom_components/uninus_device_monitor/history.py`（新，純模組）：三帳本統一時間線、封閉鍵集投影（告警 12 欄 whitelist＋kind＝13／acknowledge 9／policy 11）、AND 過濾（含兩端時間範圍、rule_id 鏈結、scope 政策維度）、float-safe keyset 分頁（無狀態版本化 cursor；parsed-datetime＋字串 tiebreak 全序；全路徑無邊界精確浮點差對 >= gate）、規範可重現匯出位元組（JSON 單行 sort_keys 緊湊；CSV 固定 25 欄表頭、LF、最小引號）、sha256。
- `custom_components/uninus_device_monitor/history_ha.py`（新）：`uninus_device_monitor/history` 與 `uninus_device_monitor/export` 兩個 admin-only WS command。授權先於 runtime lookup；house 鎖序 alert→operations→policy 三鎖下讀取（engine snapshot 同步、不再取鎖）＝一次原子帳本狀態；三帳本全可用否則 fail-closed（封閉錯誤網域、空紀錄、無部分匯出）；strict command schema（未知鍵→framework `invalid_format`）、網域違規→`validation_error`、內部錯誤去識別化。
- `__init__.py`：`async_setup` 程序級註冊（與 operations/rule_notifications WS 同層）。
- Card（`www/uninus-device-monitor-card.js`）：管理員告警區「歷史／匯出」面板——過濾輸入、查詢、下一頁（cursor）、JSON/CSV 匯出、sha256 顯示與用戶端 WebCrypto 驗證（不符 fail-closed 不下載；非 secure context 顯示伺服器雜湊＋「未用戶端校驗」標註）、下載（Blob＋固定檔名）。`_validateHistory`／`_validateExport` 嚴格驗證（封閉鍵集／錯誤網域／時間線單調鏡像伺服器全序／CSV 表頭與列數／JSON payload 一致性／byte_length==TextEncoder 長度）。denial→`_denyOperations` 全面撤權；權限撤銷清除全部歷史狀態；無背景輪詢。
- Docs：ADR 0009、M4_CONTRACT「Advanced history/export wire contract」段、backlog B5 交付記錄、CURRENT_PRODUCT_GOALS／ROADMAP 延期清單更新。

## TDD RED→GREEN（本地，Windows host）

環境：venv python 3.14.9＋homeassistant==2026.9.1（＝CI ha-framework pin）；node v20.18.1（＝CI）；TMPDIR 無空格路徑；Chrome（geometry）。

RED（實作前，先確認失敗）：
- pure：`test_history.py` 1 error — `FileNotFoundError: …\history.py`（模組不存在）。日誌：red-pure.log（本目錄）。
- native：9 tests → 2 failures＋7 errors（WS 未註冊→unknown_command／invalid_format）。日誌：red-native.log。
- card：9 tests → 9 fail（驗證器／面板不存在）。日誌：red-card.log。

GREEN（實作後，全矩陣）：
- pure：**198 OK**（baseline 182＋16 新：三 kinds 精確鍵集與全序、含兩端時間邊界（±1µs）、rule 鏈結＋pruned 排除、scope 過濾、AND 合成、分頁完整性（頁大小 1/2/7/36/37/38/500）、同時間戳全序、float 邊界 keyset 完整性、cursor round-trip＋tamper 矩陣、validate_query 嚴格性（17 個拒絕案例）、malformed ledger fail-closed、JSON 規範位元組獨立重構、CSV 規範＋escaping、非 ASCII、**golden sha256 釘選**）。
- native real-core（HA 2026.9.1、py3.14、node20）：**226 OK**（baseline 217＋9：admin-only 先於 lookup（viewer/inactive/system＋NoLookup 探針）、not_loaded 精確 shape、三 kinds＋過濾矩陣＋無效 wire、native walked pagination 全序不重不漏、匯出可重現＋sha256/byte_length 驗證、unload→reload 後 sha256 不變、不可用帳本 fail-closed、內部錯誤去識別、精確時間戳 inclusive 邊界）。
- card 契約：**203 pass**（baseline 194＋9：雙驗證器 corrupt 矩陣、查詢／分頁 wire 精確鍵、匯出驗證＋下載（CSV 切換、blob type／filename／href／revoke）、hash 不符 fail-closed、無 WebCrypto 降級路徑、validation／denial 錯誤、unavailable 顯示、非 admin 不可見＋撤權清除）。
- browser geometry：**5 pass**（Chrome；無新欄位契約，fieldCount 釘選不變）。
- 靜態 gates：`compileall` OK、`json.tool`（manifest／strings／en／zh-Hant／hacs）OK、`node --check` card OK。
- 全套日誌：pure-final.log（198 OK）、native-final.log（本目錄；含 red-* 與 golden_hash.py 之 RED/輸出佐證）。

## 匯出可重現性（sha256 evidence）

Canonical fixture＝`tests/test_history.py::HistoryExportTests.fixture`（5 筆：2 告警（含逗號＋引號 name）、1 acknowledge、1 close_alert policy（reason 含逗號引號）、1 system expire_suppression）：

| format | bytes | sha256 |
|---|---|---|
| json | 1905 | `9061a3e996b68e3d61564c010533c5e6f33956f1c21e96016637071f84de0acb` |
| csv | 1381 | `935306c92eadd2b1e021ff4dea4ca457abd244f67f94cba972b8da0828a7d1c6` |

- 同一過濾紀錄集合重複渲染位元組相同（pure＋native 釘選）；ledger 插入順序反轉不影響位元組（pure 釘選）。
- Native：同狀態兩次匯出 sha256 相同；`async_unload_entry`→重新 setup 後匯出 sha256 與 content 完全相同（跨 process state 可重現）。
- sha256 一律對精確 UTF-8 位元組計算；card 端 `byte_length == TextEncoder().encode(content).length` 且 WebCrypto 可用時重算比對，不符即不下載。
- 產生腳本：golden_hash.py（本目錄；輸出見下）。

```
records: 5
json: bytes=1905 sha256=9061a3e996b68e3d61564c010533c5e6f33956f1c21e96016637071f84de0acb
csv: bytes=1381 sha256=935306c92eadd2b1e021ff4dea4ca457abd244f67f94cba972b8da0828a7d1c6
reproducible: yes
```

## float-safe cursor（M6 flake 根因對照）

M6_RELEASE Open item 1 根因：test clock override `(created+300)-created` 在 binary float 下可能＝299.99999999999994 < 300 → 邊界 gate 靜默通過。本交付的紀律：**cursor 路徑零浮點運算**——keyset token 帶原始 ISO 字串，續行以 `datetime.fromisoformat`（整數微秒）與字串 tiebreak 比較；不用 offset、不用浮點差、不用邊界精確 `>=`。釘選：pure `test_keyset_pagination_is_float_safe_at_flake_boundaries`（41 筆 adversarial float-clock 時間戳、頁大小 1/3/41 全覆蓋、邊界紀錄恰好服務一次）、`test_identical_timestamps_are_totally_ordered_and_never_skipped`（14 筆同時間戳含 system 列）、native walked pagination＋精確 `opened_at` 字串 inclusive 邊界（+1µs 排除）。

## CI

五 gate（verify／ha-framework／release-zip／HACS／Hassfest）以本 PR exact-head 結算；結算記錄見 PR 頁 checks（本證據不含未結算的 CI 宣稱）。Merge 保留給 user／QA（session 政策與 QA 卡 t_ba7024e7 皆禁止自merge）。

## 殘餘風險／未測試項

- Card 契約為新增區塊（無 snapshot 鍵變更）：舊快取 card 缺少入口但無 fail-closed 風險；release 部署時一併 cache-bust。
- 非 secure context（http-LAN）無 WebCrypto：匯出降級為「顯示伺服器 sha256＋未用戶端校驗標註」（已文件化取捨，ADR 0009 決策 7）。
- 歷史深度＝有界帳本深度（audit ≤500×2、告警 ≤500）；長期封存不在範圍。
- 與未合併 B1–B4 分支無代碼重疊；docs hotspot：CURRENT_PRODUCT_GOALS／ROADMAP 延期 bullet 與 backlog EOF 交付記錄為平行分支共同插入點（rebase 時保留各方記錄）。B2 的 recovery_action_status 等 alerting-only 欄位被 history whitelist 排除——收錄與否為明確契約變更（ADR 0009 決策 6）。
- Native 測試以 in-process ActiveConnection 樁驅動 WS（house 模式）；實機 HA 驗證不在本卡範圍（無 .222/.223 操作授權）。