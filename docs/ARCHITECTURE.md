# 架構

## 目標邊界

本儲存庫同時封裝 Home Assistant custom integration 與 Lovelace custom card，但責任分離：

```text
HA registries/states ──> permission adapter ──> pure inventory builder ──> WebSocket
HA states ─────────────> pure health evaluator ─────────────────────────> service
registry inventory/state availability ──> permission-first schema v2 snapshot ──> card A/B/C + detail dialog

M4: state events + periodic tick ──> numeric policy ──> guarded HA Store
    └─> save intent → notification-only action → save result
    └─> count-only sensor + admin WebSocket snapshot ──> Card rule editor/alerts
```

- **後端 integration**：健康判定、數值規則、告警生命週期與持久化唯一權威；M4 新功能仍待 Live HA gate。
- **純 Python domain**：`health.py` 不 import Home Assistant，可快速測試所有邊界。
- **前端 card**：同一 custom element 內以六分頁組織（O 總覽／A 色彩矩陣／B 區域泳道／L 告警／M 監控清單／H 歷史匯出）；各分頁與設備詳情共用一次 `uninus_device_monitor/inventory` schema v2 snapshot。Card 使用 backend health 與 permission-filtered detail projection，不自行接觸 Registry private commands，也不假造持久告警。
- **M1 identity / M2 presentation**：inventory 以 registry `device_id` 為穩定識別；Entity ID 改名不改變設備歸屬。`entity_ids` 僅在 WebSocket 失敗時作明確標示的 legacy fallback。
- **權限邊界**：管理員可取得完整 snapshot；非管理員只取得至少一個可讀 Entity 所關聯的設備、區域與標籤，避免繞過 HA Entity permission。
- **Dashboard**：使用者建立獨立 Lovelace dashboard，view 設 `panel: true`，只承載一張 card。

## 啟動路徑

`async_setup` 註冊 bundled `www` 靜態路徑、`evaluate_health` service、inventory 及管理員 alerting WebSocket commands。`async_setup_entry` 建立 singleton AlertRuntime、載入 guarded Store、註冊 state events 與 5 秒 tick，再 forward summary sensor；並**冪等自動註冊 Lovelace card resource**（best-effort、失敗不阻斷 setup、以路徑忽略 `?v=` 比對避免重複）。Unload/stop 先同步禁止新動作，再移除 listeners 並等待進行中工作完成。

## M2 前端資料流與競態

Card 第一次收到 `hass` 時立即要求 inventory。之後只要 HA `states` collection 更換，就以可配置的短 debounce 重新要求完整 snapshot；每次排程先遞增 generation，因此較舊的成功或錯誤 response 都不能覆蓋較新的要求。這刻意選擇重新取得 request-time snapshot，而非在瀏覽器合併 Entity state，確保 registry、權限及三個 view 使用同一權威資料。

設備即時狀態優先序為 `unavailable` → `unknown/missing` → `disabled` → `healthy`。摘要、矩陣、泳道及指揮台都呼叫同一個分類器與篩選後 device set。狀態同時以文字、符號、ARIA label 與色彩呈現。

## M3 詳情資料與 lifecycle

Backend 必須先以 HA Entity read permission 篩選，再讀取 state 與 detail metadata。Schema v2 只輸出明確欄位、有效 UTC `Z` 時間戳、有限 scalar，以及 `friendly_name`、`device_class`、`state_class`、`unit_of_measurement`、`icon` 五個 allowlisted attributes；異常型別、非有限數值、過長內容或時間轉換失敗一律 fail closed。

Card 以 stable `device_id` 保存 selection，A／B／C 開啟相同的標準 HTML dialog。Authoritative refresh 更新目前詳情；設備消失、scope 改變、WebSocket failure 或 disconnect 會清除 selection 與 detail DOM。必要重繪會保存搜尋 selection、控制焦點及 dialog scroll，並處理 native dialog `close` event 的非同步競態；相同 `hass.states` 不重建 DOM。

## 健康判定契約

優先序：HA unavailable/unknown/缺值 → 缺少 last_seen → 時鐘倒退 → 過期（包含精確邊界）→ warning → healthy。輸出固定為 level 與 reasons，不產生副作用。

## 尚未建立

M5 確認／人工解除／靜音、完整操作稽核與匯出、自動 resource 註冊、完整 Lovelace card config editor，以及 M4 新版本 Live HA gate 尚未建立。C view 仍是異常優先即時指揮台；M4 持久數值告警在獨立管理員區塊呈現，不把兩者混成相同健康語意。完整 wire、安全與重啟契約見 `M4_CONTRACT.md`，階段驗收見 ROADMAP。
