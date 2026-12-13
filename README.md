# UNiNUS Device Monitoring Center

> **2026-10-21 目前產品目標（優先於下方歷史階段描述）：** 預設不監控任何 Entity；由管理者保存及增修監控清單，可先選入 MQTT 等整合來源再逐項調整；告警除預設 persistent notification 外，也能設定 HA 已註冊的 service／靜態參數與 target。三項已實作並完成隔離審查／CI，但完整實機驗收尚未完成。見[目前產品目標與驗收](docs/CURRENT_PRODUCT_GOALS.md)與[最新交付狀態](docs/SELECTED_MONITORING_DEVELOPMENT.md)。

Home Assistant 裝置監控中心的單一儲存庫，封裝 custom integration 與單張 custom Lovelace card。

> **M5C 已合併進 main（0.7.0）：PR#13 指定監控清單＋已註冊 service 告警、PR#14 orphan 健康投影。** `.223:8123` 實機驗收與清理於 2026-12-12 完成（證據：[M5 實機驗收](docs/evidence/m5-live-acceptance-20261212/REPORT.md)）；已知殘留 YAML helper 經用戶決策接受。

> **M6 HACS 發行準備進行中（用戶 2026-12-12 選定）：** 版本契約 0.7.0、release zip 組建腳本與 CI job 就緒；tag／release 與乾淨實例 HACS 真實鏈路 gate 逐項報備後執行。見 [M6 計畫](docs/plans/2026-12-12-m6-hacs-release.md) 與[最新交付狀態](docs/SELECTED_MONITORING_DEVELOPMENT.md)。

> **不擴充當期範圍。** 完整 M5 backlog（確認／靜音／解除／歷史／匯出等）仍延期；M6 的發行執行（tag／release）屬外部副作用、逐項報備。見[目前產品目標](docs/CURRENT_PRODUCT_GOALS.md)。

> 既有Task4A／4B引擎與Store STOP修正已完成各自工程審查，現在由原型重用，不再作未接線切片反覆開發。歷史限制與原始FAIL保持保留：[Task4B](docs/M5_TASK4B_VERIFICATION.md)、[Store聯合驗證](docs/M5_STORE_STOP_JOINT_VERIFICATION.md)。舊綠CI不能批准新的未提交候選。

## 目前可用內容

- `health.py`：不依賴 Home Assistant 的確定性健康判定器。
- `uninus_device_monitor.evaluate_health`：對單一 HA Entity 執行一次判定的 response-only service；不寫入告警。
- `uninus_device_monitor/inventory` WebSocket：只投影後端已保存的監控 Entity，再整理其 Device／Area／Label；`device_ids`、`area_ids`、`label_ids` 只能縮限範圍，非管理員另受 Entity read permission 限制。未選取的同設備 sibling 不會一起納入。
- `custom:uninus-device-monitor-card`：同一 backend snapshot 驅動 A 色彩矩陣、B 區域泳道、C 告警指揮台。
- Loading、未設定監控清單、WebSocket error、unknown、unavailable 與受已確認監控範圍限制的 `entity_ids` legacy fallback；fallback 不得擴張或代替保存清單。
- 前端搜尋、狀態篩選、名稱／區域／異常優先排序；鍵盤 tab navigation 與 card 自身尺寸響應。
- A／B／C 均可由 stable `device_id` 開啟同一設備詳情 dialog；顯示 Registry metadata、關聯 Entity、可用性、時間戳、健康理由及明確 allowlist 的安全 attributes。
- Detail selection 會隨 authoritative refresh reconciliation；設備消失、scope 改變或 card disconnect 時立即關閉並清除舊內容，必要重繪保留搜尋游標、dialog 焦點與捲動位置。
- 獨立 Lovelace Dashboard 的 panel-view 設定方式。
- M4：管理員數值規則設定與後端讀回、持久 active/resolved 記錄、5 秒 tick＋state events、不依賴 Card 開啟的判定，以及僅通知的 opt-in action。
- Count-only summary sensor 提供 active、resolved、pending、interrupted 數量；規則與明細僅透過管理員 WebSocket 提供。

## 開發驗證

不需安裝 Home Assistant 或前端套件即可跑主要測試：

```bash
python -m unittest discover -s tests -v
python -m ruff check .
python -m compileall -q custom_components tests
node --check custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js
node --test tests/card.test.cjs
REQUIRE_BROWSER=1 node --test tests/card.geometry.test.cjs
python -m json.tool custom_components/uninus_device_monitor/manifest.json
python -m json.tool custom_components/uninus_device_monitor/translations/en.json
python -m json.tool custom_components/uninus_device_monitor/translations/zh-Hant.json
python -m json.tool custom_components/uninus_device_monitor/strings.json
python -m json.tool hacs.json
git diff --check
```

Card contract tests 使用 fake DOM 驗證真實 click/input/change/keydown listener、WebSocket payload、debounce/stale response、XSS escaping、dialog 非同步 lifecycle、focus/selection reconciliation、ResizeObserver 及 50-device render。真實 Chrome gate 在 A／B／C 與 1920、3840、430 px 三種尺寸開啟 adversarial detail，並量測 card、dialog 與 Entity detail 無水平 overflow；缺少瀏覽器時 CI fail closed。

另外以 Python 3.14＋`homeassistant==2026.9.1` 執行
`python -m unittest discover -s tests/ha_framework -v`，驗證真實 Core 的
state events、Store、ServiceRegistry、WebSocket dispatch、重建 Core 後讀回與磁碟失敗安全。
此組不連正式 HA，不能取代完整安裝、config-entry/sensor platform 或原生 Dashboard 驗收。
分層證據與待驗清單見 [M4_VERIFICATION](docs/M4_VERIFICATION.md)。

## 安裝（HACS）／手動安裝／升級／移除／回滾

最低支援版本保守設為 **Home Assistant 2026.9.1**（與真實 Core 框架測試目標一致，`hacs.json` 與 CI 共同錨定）；2026.10.2 與 2026.12.x 已用於隔離實機驗證與原生回歸。

### HACS 安裝
1. 於 GitHub release `v0.7.0` 發布後，在 HACS 新增自訂 repository `https://github.com/ivanlee1007/uninus-device-monitor`（或於預設清單搜尋）。
2. 安裝 **UNiNUS Device Monitoring Center**，重啟 HA，於「設定 → 裝置與服務 → 新增整合」加入整合。
3. 依下方「資源註冊與 cache-busting」新增 JavaScript module 資源。

### 手動安裝
1. 解壓 release zip（或複製 `custom_components/uninus_device_monitor`）到 HA 設定目錄的 `custom_components/`。
2. 重啟 HA 並加入整合。
3. 新增資源。

### 資源註冊與 cache-busting
   ```text
   /uninus_device_monitor/uninus-device-monitor-card.js?v=<release 版本>
   ```
   Card URL 由後端 `const.py` 的 `CARD_URL` 以 `VERSION` 生成；v0.8.2 起整合於 `async_setup_entry` **自動註冊 Lovelace resource**（冪等、best-effort），升級後無需手動重加資源；仍建議以 served-byte hash 核對（與 release zip 內 `www/uninus-device-monitor-card.js` 的 sha256 比對）。

### 升級
以新 release zip 替換整合目錄（或經 HACS／Marketplace 升級），重啟 HA；resource 由整合自動註冊（冪等），無需手動；核對 served bytes＝新版本 zip bytes。

### 移除與回滾
移除：刪除整合 entry 與資源（及 panel dashboard）→ 確認無殘留 entity／service／panel。回滾：以舊 release zip 替換目錄、重啟；resource 路徑穩定（自動註冊冪等），無需更動。移除／回滾演練 gate 於隔離實例執行（M6-3／M6-4）。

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
        default_view: overview
        allow_view_switch: true
        storage_key: main-device-center
        area_ids:
          - greenhouse_a
        label_ids:
          - critical-equipment
```

省略 `area_ids`、`label_ids`、`device_ids` 仍只顯示後端保存的監控集合及帳號有權讀取的項目，並非全站設備。Backend filter 類別間採 AND，同類多值採 OR；初次使用須由管理者在 Card「管理監控範圍」儲存選擇。

### Card 設定

| 欄位 | 預設 | 說明 |
|---|---:|---|
| `default_view` | `O` | `O`/`A`/`B`/`L`/`M`/`H`，或 `overview`/`matrix`/`zone`/`alerts`（`command` 同義）/`monitoring`/`history` aliases |
| `allow_view_switch` | `true` | `false` 時固定單一 view，不顯示切換 tab |
| `storage_key` | `default` | 區分多張 card 的本機 view preference |
| `device_ids` | `[]` | 傳給 inventory command 的 Device filter |
| `area_ids` | `[]` | 傳給 inventory command 的 Area filter |
| `label_ids` | `[]` | 傳給 inventory command 的 Label filter |
| `refresh_debounce` | `150` | HA state change 後重新要求 snapshot 的 debounce 毫秒數；須為 `0..5000` 的有限數值 |
| `entity_ids` | `[]` | 舊相容 fallback 篩選；須符合已確認且當前安全的監控集合，不能繞過選取／權限或擴張範圍；UI 會警告資料不完整 |

- **A 色彩矩陣**：可掃視的設備健康 tile。
- **B 區域泳道**：依 effective device area 分組，無區域設備置於「未分區」。
- **C 告警指揮台**：`unavailable`、`degraded`、`unknown`、`disabled`、`healthy` 順序排列並列出 Entity state；目前不是持久告警工作流。

滑鼠／觸控可直接選 view。鍵盤在 tabs 上支援 Arrow keys、Home、End、Enter 與 Space。View 選擇保存在瀏覽器 `localStorage`。

## Device inventory WebSocket

```js
const snapshot = await hass.callWS({
  type: "uninus_device_monitor/inventory",
  area_ids: ["greenhouse_a"],
  label_ids: ["critical-equipment"]
});
```

回應含 `schema_version: 2`、設備／Entity／區域／標籤、Registry provenance、可用性、UTC 時間戳、可解釋健康結果、安全 detail projection 與 orphan 分類。Card 在 HA state collection 改變後 debounce 重新取得完整 snapshot，並以 request generation 拒絕 stale response。Entity state/metadata 僅在 HA read permission 通過後投影；attributes 只允許 `friendly_name`、`device_class`、`state_class`、`unit_of_measurement`、`icon`，且字串／數值有界並可安全 JSON serialization。

## M4：數值規則與持久告警

> 本節記錄 M4 歷史基準，不是目前 service 選擇範圍。M4 已通過指定 Live HA 2026.10.2 的隔離驗收；目前開發候選已加入保存的監控集合及已註冊 service／靜態 data／target，編輯與儲存不執行 service。完整新流程實機驗收與 M6 發行尚未完成。

管理員登入後，Card 下方提供「持久告警 · 管理員」區塊。選擇「新增規則（預設停用）」後，設定唯一規則 ID、Entity ID、比較方式、門檻、持續秒數、冷卻秒數與嚴重度。儲存結果以後端回傳為準；同時有其他修改時會顯示版本衝突，不會默默覆蓋。

- `above`／`below` 使用嚴格 `>`／`<`；等於門檻不觸發。
- `range` 是「超出含端點正常範圍」：小於 minimum 或大於 maximum 才觸發。
- 無效數值、unknown、unavailable、Entity 消失會中斷待觸發計時，且不將既有 active 告警假裝恢復。
- 後端訂閱 state events 並每 5 秒檢查，因此持續時間到達後可能有最多一個 tick 的延遲；Dashboard 不必開啟。
- 新規則預設停用、通知預設不勾選。初版只允許 `persistent_notification.create`，不支援 actuator、script、scene、任意服務或模板。這是安全子集，不是通用自動化引擎。
- 儲存上限為 100 條規則、500 筆告警，超出時僅移除最舊 resolved 紀錄，不丟棄 active。
- 重啟保留告警與通知冷卻資訊；待觸發持續時間重新計算，未完成的通知標記 interrupted，不自動重送。
- 儲存失敗時停止判定／通知並明示 unavailable，不宣稱「無告警」。損毀／未知格式須操作人員檢查與修復；程式不自動刪除 `.corrupt.*` 證據。
- 管理員 Card 每 30 秒讀取持久告警 snapshot，並於規則寫入後顯示權威結果；即時 inventory 的刷新與它分開。
- M4 0.5.0 基準僅提供 active／resolved 留存；確認、人工解除、靜音與稽核屬 M5，本分支進度見開頭與 Task 3 驗證。

完整欄位、權限、安全與失敗語意見 [M4_CONTRACT](docs/M4_CONTRACT.md)。健康矩陣的 healthy 仍主要代表資料可用性，不等於數值條件安全。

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

完整階段、驗收條件與風險見 [ROADMAP](docs/ROADMAP.md)。M2 0.3.0 已於指定 Live HA 完成 integration 載入、136-device/966-entity inventory、served-byte checksum，以及 A/B/C 真實瀏覽器顯示與零水平 overflow 驗證。M3 0.4.0 已於指定 HA 2026.9.1 完成 config check、重啟恢復、integration 載入、schema v2 137-device/968-entity inventory、served-byte checksum，以及 A/B/C 在 1920×1080、3840×2160、430×932 的真實 detail dialog／零水平 overflow gate。M4 0.5.0 已於指定 HA 2026.10.2 完成獨立實機驗收，包括設定讀回、關閉 Dashboard 後判定、安全通知／冷卻、重啟、不重播、真正非管理員拒絕、雙 client 衝突、停止清理與 fixture 清除。M5 的處置／稽核仍延期；M6 已完成 release v0.7.0、升級／回滾演練與 Marketplace 提交（hacs/default catalog PR 待審）。不得把 M4 完成等同完整營運或正式發行。

## 授權

本專案採 [Apache License 2.0](LICENSE) 授權（與 UNiNUS 其他公開倉一致）；條款全文見 LICENSE 檔。
