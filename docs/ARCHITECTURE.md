# 架構

## 目標邊界

本儲存庫同時封裝 Home Assistant custom integration 與 Lovelace custom card，但責任分離：

```text
HA registries/states ──> permission adapter ──> pure inventory builder ──> WebSocket
HA states ─────────────> pure health evaluator ─────────────────────────> service
                                                                         │
                                                                         └──> card (M2)

future: evaluator ──> alert policy ──> HA Store ──> feed entity/services ──> card
```

- **後端 integration**：健康判定、未來的告警生命週期與持久化唯一權威。
- **純 Python domain**：`health.py` 不 import Home Assistant，可快速測試所有邊界。
- **前端 card**：同一 custom element 內切換 A/B/C；只讀 HA state，不假造告警。
- **M1 identity**：inventory 以 registry `device_id` 為穩定識別；Entity ID 改名不改變設備歸屬。Card 仍保留 M0 `entity_ids` 殼層，於 M2 接入 inventory。
- **權限邊界**：管理員可取得完整 snapshot；非管理員只取得至少一個可讀 Entity 所關聯的設備、區域與標籤，避免繞過 HA Entity permission。
- **Dashboard**：使用者建立獨立 Lovelace dashboard，view 設 `panel: true`，只承載一張 card。

## 啟動路徑

`async_setup` 註冊 bundled `www` 靜態路徑、`evaluate_health` service 與 `uninus_device_monitor/inventory` WebSocket command；`async_setup_entry` 目前沒有額外 runtime 資源。Lovelace resource 暫採手動設定。

## 健康判定契約

優先序：HA unavailable/unknown/缺值 → 缺少 last_seen → 時鐘倒退 → 過期（包含精確邊界）→ warning → healthy。輸出固定為 level 與 reasons，不產生副作用。

## 尚未建立

持久告警 Store、事件聚合/coordinator、feed entity、確認/解除/靜音服務、自動 resource 註冊、完整 card editor 與正式 UI。詳見 ROADMAP。
