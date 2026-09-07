# UNiNUS Device Monitoring Center

Home Assistant 裝置監控中心的單一儲存庫，封裝 custom integration 與單張 custom Lovelace card。

> **目前狀態：M0–M2 已完成。** Card 已接上 registry-backed inventory，提供三種正式即時監控檢視；持久告警、確認／解除與歷史仍屬 M4，不應把目前的 C view 當成可留存的告警系統。

## 目前可用內容

- `health.py`：不依賴 Home Assistant 的確定性健康判定器。
- `uninus_device_monitor.evaluate_health`：對單一 HA Entity 執行一次判定的 response-only service；不寫入告警。
- `uninus_device_monitor/inventory` WebSocket：整理 Device／Entity／Area／Label Registry，支援 `device_ids`、`area_ids`、`label_ids` 篩選；非管理員結果依 Entity read permission 縮限。
- `custom:uninus-device-monitor-card`：同一 backend snapshot 驅動 A 色彩矩陣、B 區域泳道、C 告警指揮台。
- Loading、empty、WebSocket error、unknown、unavailable 與誠實標示的 `entity_ids` legacy fallback。
- 前端搜尋、狀態篩選、名稱／區域／異常優先排序；鍵盤 tab navigation 與 card 自身尺寸響應。
- 獨立 Lovelace Dashboard 的 panel-view 設定方式。

## 開發驗證

不需安裝 Home Assistant 或前端套件即可跑主要測試：

```bash
python -m unittest discover -s tests -v
python -m ruff check .
python -m compileall -q custom_components tests
node --check custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js
node --test tests/card.test.cjs
node --test tests/card.geometry.test.cjs
python -m json.tool custom_components/uninus_device_monitor/manifest.json
python -m json.tool custom_components/uninus_device_monitor/translations/en.json
python -m json.tool custom_components/uninus_device_monitor/translations/zh-Hant.json
python -m json.tool custom_components/uninus_device_monitor/strings.json
python -m json.tool hacs.json
git diff --check
```

Card contract tests使用 fake DOM 驗證真實 click/input/change/keydown listener、WebSocket payload、debounce/stale response、XSS escaping、ResizeObserver 及 50-device render。50-device 本機 gate 為 500 ms，設計上涵蓋 M2 的 20–50 設備規模。

## 手動安裝（M2 已於 HA 2026.9.1 實機驗證）

1. 將 `custom_components/uninus_device_monitor` 複製到 HA 設定目錄的 `custom_components/`。
2. 重啟 Home Assistant，於「設定 → 裝置與服務 → 新增整合」選擇 **UNiNUS Device Monitoring Center**。
3. 在「設定 → 儀表板 → 資源」新增 JavaScript module：

   ```text
   /uninus_device_monitor/uninus-device-monitor-card.js?v=0.3.0
   ```

本版仍刻意不自動寫入 Lovelace resource；發行與 cache-busting 的完整實機 gate 屬 M6。

## 獨立 Dashboard / panel view

建立只含一張 card 的 panel view。Card 正式資料來源是 backend inventory，不需要 `entity_ids`：

```yaml
title: UNiNUS Device Monitoring Center
views:
  - title: Device Center
    path: device-center
    panel: true
    cards:
      - type: custom:uninus-device-monitor-card
        default_view: matrix
        allow_view_switch: true
        storage_key: main-device-center
        area_ids:
          - greenhouse_a
        label_ids:
          - critical-equipment
```

可省略 `area_ids`、`label_ids`、`device_ids` 以顯示帳號有權讀取的全部設備。Backend filter 類別間採 AND，同類多值採 OR。

### Card 設定

| 欄位 | 預設 | 說明 |
|---|---:|---|
| `default_view` | `A` | `A`/`B`/`C`，或 `matrix`/`zone`/`command` aliases |
| `allow_view_switch` | `true` | `false` 時固定單一 view，不顯示切換 tab |
| `storage_key` | `default` | 區分多張 card 的本機 view preference |
| `device_ids` | `[]` | 傳給 inventory command 的 Device filter |
| `area_ids` | `[]` | 傳給 inventory command 的 Area filter |
| `label_ids` | `[]` | 傳給 inventory command 的 Label filter |
| `refresh_debounce` | `150` | HA state change 後重新要求 snapshot 的 debounce 毫秒數；須為 `0..5000` 的有限數值 |
| `entity_ids` | `[]` | 僅在 WebSocket 失敗時使用的 legacy fallback；UI 會明確警告資料不完整 |

- **A 色彩矩陣**：可掃視的設備健康 tile。
- **B 區域泳道**：依 effective device area 分組，無區域設備置於「未分區」。
- **C 告警指揮台**：`unavailable`、`unknown`、`disabled`、`healthy` 順序排列並列出 Entity state；目前不是持久告警工作流。

滑鼠／觸控可直接選 view。鍵盤在 tabs 上支援 Arrow keys、Home、End、Enter 與 Space。View 選擇保存在瀏覽器 `localStorage`。

## Device inventory WebSocket

```js
const snapshot = await hass.callWS({
  type: "uninus_device_monitor/inventory",
  area_ids: ["greenhouse_a"],
  label_ids: ["critical-equipment"]
});
```

回應含 `schema_version: 1`、設備／Entity／區域／標籤、可用性與 orphan 分類。Card 在 HA state collection 改變後 debounce 重新取得完整 snapshot，並以 request generation 拒絕 stale response。

## Service 垂直切片

```yaml
action: uninus_device_monitor.evaluate_health
data:
  entity_id: binary_sensor.edge_controller_online
  stale_after_seconds: 300
  warning: false
```

回應包含 `entity_id`、`level`、`reasons` 與固定為 `false` 的 `persistent_alert_created`。健康優先序與 M2 即時設備分類邊界見 [架構](docs/ARCHITECTURE.md)。

## 儲存庫結構

```text
custom_components/uninus_device_monitor/  HA integration + bundled card
tests/                                    Python domain/adapter 與 Node card contract tests
demo/                                     原始設計 demo 快照
docs/                                     architecture、roadmap、ADR
.github/                                  CI 與 issue templates
```

## 限制與下一步

完整階段、驗收條件與風險見 [ROADMAP](docs/ROADMAP.md)。M2 0.3.0 已於指定 Live HA 完成 integration 載入、136-device/966-entity inventory、served-byte checksum，以及 A/B/C 真實瀏覽器顯示與零水平 overflow 驗證。M4 Store/state machine 完成前，本專案不適用於需要可靠告警留存的場景。

## 授權

此為 UNiNUS 私有專案；授權條款待專案所有者決定。目前不授予複製、散布或衍生使用權。
