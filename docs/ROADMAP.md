# Roadmap

> 現況：**M0–M4 已完成實作並通過指定 Live HA gate。M5 操作工作流與 M6 正式發行仍未完成。** M4 原始規則需求與安全邊界見 [M4_CONTRACT](M4_CONTRACT.md)，實機與清理證據見 [M4_LIVE_20261018](M4_LIVE_20261018.md)。

本路線圖對齊既有 GitHub Milestones **M0–M6** 與 Issues **#1–#7**；一個 issue 對應一個階段。本文件只記錄工程範圍與驗收契約，不代表後續階段已完成。

## M0 — Foundation（Issue #1，本版）

### 範圍
- monorepo/HACS integration 骨架、config flow、bundled static card
- Home Assistant 無關的健康判定器與邊界測試
- response-only `evaluate_health` service
- 使用 `entity_ids` 的單卡 A/B/C 切換殼層與獨立 panel-view 範例
- CI、雙語翻譯、架構決策與 demo 保存

### 驗收條件
- `python -m unittest discover -s tests -v` 全綠
- Python/JSON/JS 靜態檢查通過
- card 註冊 `uninus-device-monitor-card`，接受誠實的 `entity_ids`、`default_view`
- UI 與文件明示「持久告警未完成」

### 風險
- HA static path/config flow API 仍需實機 smoke test。
- 手動 Lovelace resource 步驟可能造成設定遺漏；本階段不做未驗證的自動註冊。

## M1 — Device inventory（Issue #2）

> 實作狀態：pure inventory、Registry adapter、權限縮限、篩選與 50-device 測試已完成；於指定 HA 2026.9.0b6 驗證主機實測 136 台設備、966 個 Entity，管理員／非管理員 WebSocket 及 Device/Area/Label filter 均成功。

### 範圍
- 以 HA device/entity registry 建立 stable `device_id` inventory
- device、Entity 關聯、顯示名稱、area 與能力的標準化模型
- registry 更新/刪除/重新命名的同步與失聯語意

### 驗收條件
- Entity ID 變更後仍以 stable device identity 保持同一裝置
- 一裝置多 Entity、無 device_id Entity、已刪裝置均有測試
- inventory 輸出具版本化且明確的 schema

### 風險
- 部分 integration 不建立 device registry entry，必須提供可解釋的 fallback。
- registry 事件與啟動載入競態可能產生短暫缺項或重複項。

## M2 — Monitoring views（Issue #3）

> 實作狀態：單卡 A 色彩矩陣、B 區域泳道、C 告警指揮台已改用同一個 versioned inventory snapshot；WebSocket 錯誤、legacy fallback、重新整理競態、鍵盤操作、card 尺寸響應與 50-device 基準均有 Node contract 測試。0.3.0 已於指定 HA 2026.9.1 主機完成載入、served-byte checksum、136-device/966-entity inventory 及 A/B/C 真實瀏覽器零水平 overflow gate。

### 範圍
- 將 A/B/C 殼層演進為正式總覽、監控與分類檢視
- card 從 backend inventory/health feed 讀取資料
- loading、empty、unknown、unavailable 與錯誤狀態
- 篩選、排序、響應式佈局與基礎無障礙

### 驗收條件
- 三個 view 對同一 backend snapshot 呈現一致計數與狀態
- 桌面/窄寬下無水平 overflow，鍵盤可切換 view
- HA state 更新後 UI 以 debounce 重新取得 snapshot，且 request generation 防止 stale response 覆蓋新資料

### 風險
- 大量裝置重繪可能造成前端延遲，需建立效能基準。
- 自訂 integration 的 state 語意差異可能造成錯誤分類。

## M3 — Device details（Issue #4）

> 實作狀態：0.4.0 schema v2 backend、permission-first allowlisted detail projection、state／safe-attribute bounds、可解釋 health，以及 A／B／C 共用的設備詳情 dialog 已完成。搜尋／排序、keyboard/focus、refresh selection reconciliation、disconnect purge、非同步 dialog race、safe rendering 與 50-device 真實 Chrome responsive gates 均有自動測試；指定 HA 2026.9.1 已完成 config check、重啟恢復、schema v2 137-device/968-entity inventory、served-byte checksum，及 A／B／C 在 1920×1080、3840×2160、430×932 的真實 detail dialog／零水平 overflow gate。

### 範圍
- 單裝置詳細頁/面板、關聯 Entity 與健康理由
- last seen、來源、可用性、診斷欄位與導覽返回
- 對敏感 attributes 的 allowlist/redaction

### 驗收條件
- 從每個監控 view 可開啟並返回相同裝置脈絡
- 缺失/已刪/部分不可用 Entity 不使 detail view 崩潰
- 不顯示 token、credential 或未核准的大型 attributes

### 風險
- Entity attributes 可能龐大或包含敏感資料。
- device/entity 在 detail 開啟期間變更，需處理 stale selection。

## M4 — Durable alerting（Issue #5）

> 0.5.0 已於指定 HA 2026.10.2 完成隔離實機驗收；持久規則、無 Dashboard 判定、通知／冷卻、重啟不重播、管理員／c003 非管理員權限、雙 client 衝突、停止／重載及 served bytes 均具證據。停止 once-listener 缺陷已修正；測試資料及臨時頁面已清理。M4 不包含 M5 的確認／靜音／人工解除與 M6 發行。

### 範圍
- 持久化可設定規則：`above`／`below`／`range`（正常區間外）、嚴格邊界、持續時間與冷卻時間
- 規則與告警分開建模；versioned HA Store、資料驗證、重啟恢復與損毀 fail-closed
- alert identity/deduplication、severity、opened/updated/resolved 狀態機
- 後端 state event＋週期性 tick，不依賴 Dashboard 開啟
- 管理員限定規則讀寫、Card 設定讀回、revision conflict 防覆寫
- 核准 HA Service 執行；初版只允許 `persistent_notification.create`，正向 allowlist 加高風險 denylist，禁止實體設備控制
- evaluator → policy → durable store → action 的完整測試；確認／靜音／人工解除移至 M5

### 驗收條件
- 規則條件、持續時間、冷卻時間及 Card 儲存後讀回均有端到端測試
- 關閉所有 Dashboard 後，後端仍可持續判定並產生告警
- 重啟保留 active/resolved 及冷卻資訊；中斷期間不假定條件持續，不重送不確定動作
- 重複訊號不建立重複 active alert；有效正常值才依 policy 結案，來源失聯不能假裝恢復
- 規則更新／刪除／停用與動作並發不會執行舊設定；失敗的持久化不得觸發動作
- WebSocket schema、runtime validation 與已宣告服務一致；拒絕未核准 domain.service 和 data。M4 規則 CRUD 走管理員 WebSocket，沒有額外宣告不存在的 HA service
- corruption/version 測試 fail safe，不把讀取失敗偽裝成「無告警」或覆寫原始資料
- 指定 Live HA 以隔離 fixture 驗證安裝、重啟、設定讀回、無瀏覽器觸發及安全通知；未通過不得關閉 M4

### 風險
- migration/corruption 可能造成告警遺失或誤清除。
- 通知風暴與狀態抖動需要 debounce、dedupe 與容量限制。

## M5 — Operations workflow（Issue #6）

> 已從完成驗收的 M4 main 建立 `feature/m5-operations-workflow`。純領域確認／可信 actor 稽核、原生 HA 確認服務／guarded Store，以及原生 Card 確認與實際 Core wire bridge 均完成本機工程切片及兩階段審查，候選版本 0.6.0；靜音、恢復通知、完整歷史與整體實機驗收仍待完成。目前部署維持 M4，不代表 M5 完成。見 [契約](M5_CONTRACT.md)、[Task 3 驗證](M5_TASK3_VERIFICATION.md) 及 [實作計畫](plans/2026-10-18-m5-operations-workflow.md)。

Task4A 純政策及 Task4B durable policy／closure／audit 引擎已通過本機 SPEC→品質安全，仍為 **unwired foundation**。4B 修後 pure173／required Chrome163／兩版 Core各36回歸無 skip；保存後 clock／expiry 缺陷已經真 RED→GREEN 與獨立複審。共同 rule writer、default-deny dispatch gate、真 HA Store/Auth/Registry、新服務／v2 feed 及 Card 操作仍屬後續4C／4D。見 [Task4B 驗證](M5_TASK4B_VERIFICATION.md)。

4C1a舊批准因真Core STOP Stage2反例重開後，政策Store與GuardedStore均已最小修正，控制端聯合兩pins各115／pure各173／瀏覽器163案例及fresh JOINT SPEC→品質安全均PASS。原FAIL、baseline controls與完整RED→GREEN證據保留，提交後另驗精確head CI。尚未wiring；single-owner lifecycle、真正policy dispatch／共同writer、Auth／Registry／v2服務與Card仍待後續。見 [聯合驗證](M5_STORE_STOP_JOINT_VERIFICATION.md)。

### 範圍
- 告警佇列、確認、靜音、解除、歷史與操作稽核
- 多使用者/多 client 一致性與 optimistic UI reconciliation
- 保留政策、匯出及營運可觀測性

### 驗收條件
- card 操作均透過 backend service，重載後結果不回復
- 兩個 client 同時操作可收斂至同一 backend 狀態
- audit record 可追蹤時間、動作與目標且不洩漏敏感資料
- 大量告警與 retention cleanup 負載測試通過

### 風險
- 競態可能造成重複確認或狀態覆寫，需要 idempotency/concurrency control。
- 長期歷史會增加儲存與前端查詢成本。

## M6 — HACS release（Issue #7）

### 範圍
- 經驗證的 Lovelace resource 註冊策略與 cache busting
- HACS metadata、版本、安裝/升級/移除/回滾流程
- 支援矩陣、發行 artifact、使用者文件與 release gates

### 驗收條件
- 乾淨 HA 實例可透過 HACS 安裝並建立獨立 panel-view dashboard
- 升級後 manifest、resource query 與 served JS 版本一致
- 移除不遺留 panel/resource/runtime service；回滾演練成功
- CI、HA 實機 smoke、可存取性與 served-byte 驗證均有可追溯結果

### 風險
- HA/HACS frontend 與 resource API 隨版本變動。
- browser/HACS cache 可能載入舊 bundle，必須以 URL 與 hash 驗證。
- 發行與 live deployment 具外部副作用，需明確核准且不屬於 M0 工作。
