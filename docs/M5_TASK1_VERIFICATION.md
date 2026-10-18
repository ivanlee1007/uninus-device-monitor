# M5 Task 1 初步回歸（2026-10-18）

**狀態：純領域 Task 1 已通過回歸、獨立規格審查及獨立品質／安全審查，可納入程式提交。** 沒有註冊 HA 服務、新增 Card 控制或部署 M5；不代表完整 M5 完成。精確提交與 CI 狀態以 Draft PR #13 的實際紀錄為準。

## 本輪範圍

新增 `operations.py` 及 `tests/test_operations.py`。以真正 M4 `AlertEngine` 搭配隔離記憶體 Store 測試：確認與 actor/audit 同一 save、原條件不變、持久 request 冪等、CAS 衝突、恢復優先、停止／暫停、寫入失敗／取消、嚴格 ledger、500 筆保留與防禦性拷貝。

**隔離記憶體 Store 證明領域 copy/save/publish 契約，不證明 HA 真正檔案持久性。** 新 ledger 的真 Store 外層守門／損毀與不可寫、HA 服務與真正管理員身份、Card、完整 M5 設定／歷史／靜音／恢復仍未完成。

## 已實際執行的初步回歸

| 邊界 | 實際結果 | 證明範圍 |
|---|---|---|
| Task 1 focused suite，控制端重新執行 | 25 tests，4.573s，OK | 新 operations 純領域；`parent-focused-verification.log` |
| 全部純 Python suite，控制端重新執行 | 101 tests，6.805s，OK | 新領域及既有回歸 |
| 真 Core 2026.9.1，控制端重新執行 | 6 tests，0.809s，OK | **既有 M4** runtime／Store／WebSocket 基線，不是新的 operations HA adapter |
| 真 Core 2026.10.2，控制端重新執行 | 6 tests，0.619s，OK | **既有 M4** runtime／Store／WebSocket 基線 |
| Node 26.7.0／Chrome，控制端重新執行 | 88 tests，88 pass，0 skip | **既有出貨 Card** 與幾何基線；沒有新增 M5 UI |
| Ruff、compileall、diff whitespace | OK | 靜態與編譯檢查 |

## TDD 證據

存放於 [`evidence/m5-task1-20261018/`](evidence/m5-task1-20261018/)。實作者原始索引 `m5-t1-evidence.md` 對應實際 RED／GREEN 日誌，明確區分 20 個 assertion-RED 循環與已先通過的回歸檢查；不能把所有帶 red 檔名的 log 都算成失敗證據。控制端另保留 focused suite 的實際重新執行輸出。

所有新測試均未登入／修改 Live HA，沒有外部設備或通知 Service。現場仍是已驗收的 M4，不用這份本機結果冒充 M5 實機驗收。

原始終端 log 的行尾空白及 CRLF 保留，不為了 whitespace gate 修改證據；`.gitattributes` 只對本輪 `.log` 限定停用文字換行正規化並允許該類行尾。程式／測試的 whitespace gate 不變。`raw-log-sha256.json` 與 staged Git blobs 逐檔比對，保證提交原始 bytes。

## 額外邊界驗證

控制端另以真正 AlertEngine／OperationEngine 執行 `parent-capacity-probe.py`：501 次確認後，來源 alerts、確認 metadata 與 audit 均正確保留 500 筆；已被來源淘汰的確認消失，最後 active 的確認保留，ledger 重新載入通過，過期舊 revision 重送 conflict 且零額外寫入。另直接取消正在等待的 load：取消正確傳遞、projection 不可用且不暴露快取、磁碟替身零寫入。實際輸出見同目錄 `parent-capacity-probe.json`。這是純領域／隔離 Store，不是真 HA 檔案系統。

兩個新增程式／測試的 hardcoded-secret、shell-injection、eval/exec、unsafe-pickle 靜態掃描零命中，見 `parent-static-scan.json`。

## 審查／待完成

- [x] 獨立規格審查 PASS：另重跑 focused 25／full 101 tests，跨 incident metadata、保留中 incident 缺失 metadata、revision linkage、request fingerprint 與恢復後 replay 的獨立 probes 均通過。
- [x] 規格 PASS 後獨立品質／安全審查 PASS：security_concerns=[]、logic_errors=[]；審查者另重跑 25／101 tests 及真實 500／501 邊界、載入取消與恢復重送。完整 verdict 見 `quality-review.json`。
- 兩階段通過後納入程式提交；精確 head CI 與納入狀態以 Draft PR #13 checks 為準，不由固定文件代替。
- 其餘 M5 範圍依 [契約](M5_CONTRACT.md) 與 [計畫](plans/2026-10-18-m5-operations-workflow.md)；Issue #6 維持 open，不合併／部署／發行未完成階段。
