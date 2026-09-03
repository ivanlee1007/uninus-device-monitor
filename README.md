# UNiNUS Device Monitoring Center

Home Assistant 裝置監控中心的單一儲存庫，封裝 custom integration 與單張 custom Lovelace card。

> **目前狀態：M1 Device inventory 已完成並通過 Live HA gate。** 已有 stable `device_id` inventory、Registry/權限 adapter 與 A/B/C 導覽殼層；**持久告警與正式營運介面尚未完成**。

## 目前可用內容

- `health.py`：不依賴 Home Assistant 的確定性健康判定器。
- `uninus_device_monitor.evaluate_health`：對單一 HA Entity 執行一次判定的 response-only service；不寫入告警。
- `uninus_device_monitor/inventory` WebSocket：整理 Device／Entity／Area／Label Registry，支援 `device_ids`、`area_ids`、`label_ids` 篩選；非管理員結果依 Entity read permission 縮限。
- bundled card：註冊 `custom:uninus-device-monitor-card`，誠實使用可直接查詢 `hass.states` 的 `entity_ids`，並支援 `default_view: A|B|C`。
- 獨立 Lovelace Dashboard 的 panel-view 設定方式。
- config flow、繁中/英文翻譯、CI、架構/roadmap/ADR 與原始 demo 保存。

## 開發驗證

不需安裝 Home Assistant 或第三方 Python 套件：

```bash
python -m unittest discover -s tests -v
python -m compileall -q custom_components tests
node --check custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js
node tests/card.test.cjs
python -m json.tool custom_components/uninus_device_monitor/manifest.json
python -m json.tool custom_components/uninus_device_monitor/translations/en.json
python -m json.tool custom_components/uninus_device_monitor/translations/zh-Hant.json
python -m json.tool hacs.json
```

本機開發基準為 Python 3.11+；`pyproject.toml` 也提供 Ruff 規則，但目前不要求安裝 Ruff 才能執行測試。

## 手動安裝（已於 HA 2026.9.0b6 實機驗證）

1. 將 `custom_components/uninus_device_monitor` 複製到 HA 設定目錄的 `custom_components/`。
2. 重啟 Home Assistant，於「設定 → 裝置與服務 → 新增整合」選擇 **UNiNUS Device Monitoring Center**。
3. 在「設定 → 儀表板 → 資源」新增 JavaScript module：

   ```text
   /uninus_device_monitor/uninus-device-monitor-card.js?v=0.2.0
   ```

   本版刻意不自動寫入 Lovelace resource；待 Phase 2 完成 storage/YAML 模式與啟動順序實機測試後再導入。

## 獨立 Dashboard / panel view

建立一個獨立 Lovelace Dashboard，加入只含一張卡的 view：

```yaml
title: UNiNUS Device Monitoring Center
views:
  - title: Device Center
    path: device-center
    panel: true
    cards:
      - type: custom:uninus-device-monitor-card
        default_view: A
        entity_ids:
          - sensor.gateway_temperature
          - binary_sensor.edge_controller_online
          - switch.pump_1
```

- **A**：設定 Entity 的總覽殼層。
- **B**：目前 HA state/last_updated 診斷資訊。
- **C**：Foundation 設定摘要與未完成功能警示。

這三個模式目前不是正式告警工作流。

Card 仍使用 M0 的 `entity_ids` 殼層；M2 才會改接 M1 已建立的 registry-backed inventory，不在同一階段混入正式 UI。

## Device inventory WebSocket

```js
const snapshot = await hass.callWS({
  type: "uninus_device_monitor/inventory",
  area_ids: ["greenhouse_a"],
  label_ids: ["critical-equipment"]
});
```

回應含 `schema_version: 1`、設備／Entity／區域／標籤、可用性與 orphan 分類。篩選類別之間採 AND，同類別多值採 OR。此 API 已於 Live HA 使用管理員及非管理員帳號驗證權限縮限。

## Service 垂直切片

```yaml
action: uninus_device_monitor.evaluate_health
data:
  entity_id: binary_sensor.edge_controller_online
  stale_after_seconds: 300
  warning: false
```

回應包含 `entity_id`、`level`、`reasons` 與固定為 `false` 的 `persistent_alert_created`。健康優先序與邊界定義見 [架構](docs/ARCHITECTURE.md)。

## 儲存庫結構

```text
custom_components/uninus_device_monitor/  HA integration + bundled card
tests/                                    純 evaluator 測試
demo/                                     既有設計 demo 快照
docs/                                     architecture、roadmap、ADR
.github/                                  CI 與 issue templates
```

## 下一步與限制

完整階段、驗收條件與風險見 [ROADMAP](docs/ROADMAP.md)。在 M4 完成 Store/state machine 前，本專案不應用於需要可靠告警留存的場景；M1 後端已部署至指定驗證主機並完成 WebSocket 實機驗證，正式 Card UI 仍待 M2。

## 授權

此為 UNiNUS 私有專案；授權條款待專案所有者決定。目前不授予複製、散布或衍生使用權。
