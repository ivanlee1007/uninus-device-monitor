# 架構

## 目標邊界

本儲存庫同時封裝 Home Assistant custom integration 與 Lovelace custom card，但責任分離：

```text
HA registries/states ──> permission adapter ──> pure inventory builder ──> WebSocket
HA states ─────────────> pure health evaluator ─────────────────────────> service
registry inventory/state availability ──> versioned WebSocket snapshot ──> card A/B/C

future: evaluator ──> alert policy ──> HA Store ──> feed entity/services ──> card
```

- **後端 integration**：健康判定、未來的告警生命週期與持久化唯一權威。
- **純 Python domain**：`health.py` 不 import Home Assistant，可快速測試所有邊界。
- **前端 card**：同一 custom element 內切換 A/B/C；三個 view 共用一次 `uninus_device_monitor/inventory` snapshot。Card 依 snapshot 的 Entity availability/state 產生一致的即時設備狀態，不假造持久告警。
- **M1 identity / M2 presentation**：inventory 以 registry `device_id` 為穩定識別；Entity ID 改名不改變設備歸屬。`entity_ids` 僅在 WebSocket 失敗時作明確標示的 legacy fallback。
- **權限邊界**：管理員可取得完整 snapshot；非管理員只取得至少一個可讀 Entity 所關聯的設備、區域與標籤，避免繞過 HA Entity permission。
- **Dashboard**：使用者建立獨立 Lovelace dashboard，view 設 `panel: true`，只承載一張 card。

## 啟動路徑

`async_setup` 註冊 bundled `www` 靜態路徑、`evaluate_health` service 與 `uninus_device_monitor/inventory` WebSocket command；`async_setup_entry` 目前沒有額外 runtime 資源。Lovelace resource 暫採手動設定。

## M2 前端資料流與競態

Card 第一次收到 `hass` 時立即要求 inventory。之後只要 HA `states` collection 更換，就以可配置的短 debounce 重新要求完整 snapshot；每次排程先遞增 generation，因此較舊的成功或錯誤 response 都不能覆蓋較新的要求。這刻意選擇重新取得 request-time snapshot，而非在瀏覽器合併 Entity state，確保 registry、權限及三個 view 使用同一權威資料。

設備即時狀態優先序為 `unavailable` → `unknown/missing` → `disabled` → `healthy`。摘要、矩陣、泳道及指揮台都呼叫同一個分類器與篩選後 device set。狀態同時以文字、符號、ARIA label 與色彩呈現。

## 健康判定契約

優先序：HA unavailable/unknown/缺值 → 缺少 last_seen → 時鐘倒退 → 過期（包含精確邊界）→ warning → healthy。輸出固定為 level 與 reasons，不產生副作用。

## 尚未建立

持久告警 Store、事件聚合/coordinator、feed entity、確認/解除/靜音服務、自動 resource 註冊與完整 card editor。C view 目前是異常優先的即時指揮台，不宣稱具備告警留存能力。詳見 ROADMAP。
