# Roadmap

> **最新優先順序（2026-10-20）：** 先完成管理者的空白起始監控清單、MQTT等來源批次選取後細部增修，以及HA既有service告警。預設全站inventory與僅persistent_notification的舊限制不再是產品目標。既有M0–M6紀錄保留作歷史；新需求依[CURRENT_PRODUCT_GOALS](CURRENT_PRODUCT_GOALS.md)與新實作計畫驗收，不以舊原型CI或階段完成替代。

> **交付更新（2026-10-21）：** 三項新要求已實作並完成獨立審查與d625459 exact-head CI；使用者已另行授權新版隔離 `.223` 部署／重啟與完整驗收，目前正在修復實機搜尋失焦及完成剩餘使用流程／清理。詳見[最新交付狀態](SELECTED_MONITORING_DEVELOPMENT.md)。以下各階段的舊部署、測試計數與「尚待」僅作歷史，不覆蓋此更新；未merge/release，延期範圍不變。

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
- Lovelace resource 已於 v0.8.2 起於 `async_setup_entry` 冪等自動註冊（Marketplace／HACS 裝完即註冊，無需手動）。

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

> **當期已限縮為可用原型，不再擴充完整M5。** 候選0.6.0只包含既有告警確認、規則通知固定暫停1小時／取消及最近最多5筆基本紀錄。Backend owner／真實通知gate／規則退休／原生HA Auth與服務／Store／出貨Card已隔離串接。初次SPEC提出的「刪最後規則後新開Card讀不到保留紀錄」已最小修復並由另一個獨立context重驗；17檔凍結候選SPEC PASS，完整Node／required Chrome172 PASS、兩Core完整各140 PASS。整體獨立品質安全審查亦已通過；新精確head CI以PR#13檢查為準；部署仍維持M4，PR#13 Draft／Issue#6 Open，不代表完整M5或現場驗收完成。

原型操作見[快速說明](M5_PROTOTYPE_QUICKSTART.md)，當期範圍以[目前產品目標](CURRENT_PRODUCT_GOALS.md)與[新實作計畫](plans/2026-10-20-selected-entities-service-actions.md)優先；舊可用原型計畫與[原型驗證](M5_PROTOTYPE_VERIFICATION.md)僅保留原始保留功能、延期範圍及歷史證據。Task4A／4B及Store STOP基礎已完成並被本原型重用，歷史紀錄保留於[Task4B](M5_TASK4B_VERIFICATION.md)及[Store聯合驗證](M5_STORE_STOP_JOINT_VERIFICATION.md)，不重新開發或作分層重複交付。

**以下為完整M5的原始範圍／後續backlog，不作本次限縮原型的新增gate。** 設備／incident獨立scope、自訂TTL（2026-12-13已交付：見[M5 backlog計畫](plans/2026-12-13-m5-backlog.md)§B1交付記錄與[ADR 0005](decisions/0005-custom-pause-ttl.md)）、人工結案、恢復通知、進階歷史／匯出及M6延期。
**以下為完整M5的原始範圍／後續backlog，不作本次限縮原型的新增gate。** 設備／incident獨立scope、自訂TTL、人工結案、進階歷史／匯出及M6延期。恢復通知已交付（M5-B2，2026-12-13；見[實作計畫](plans/2026-12-13-m5-backlog.md)§B2交付記錄）。
**以下為完整M5的原始範圍／後續backlog，不作本次限縮原型的新增gate。** 設備／incident獨立scope、自訂TTL、恢復通知、進階歷史／匯出及M6延期。人工結案已交付（M5-B3，2026-12-13；見[實作計畫](plans/2026-12-13-m5-backlog.md)§B3交付記錄）。
**以下為完整M5的原始範圍／後續backlog，不作本次限縮原型的新增gate。** 自訂TTL、人工結案、恢復通知、進階歷史／匯出及M6延期。
**以下為完整M5的原始範圍／後續backlog，不作本次限縮原型的新增gate。** 設備／incident獨立scope、自訂TTL、人工結案、恢復通知及M6延期。（進階歷史／匯出已於 M5-B5 交付：統一時間線查詢＋可重現 CSV/JSON 匯出，見[交付記錄](plans/2026-12-13-m5-backlog.md)與[ADR 0009](decisions/0009-advanced-history-export.md)。）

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
