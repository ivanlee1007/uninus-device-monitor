# M5 實機驗收證據（.223 驗證機）— 2026-12-12

環境：Home Assistant 2026.12.x @ `http://192.168.1.223:8123`（驗證機）；
工作樹 `D:/UNiNUS Projects/uninus-device-monitor-m5`，branch `feature/m5-operations-workflow`，HEAD `3e2c21a`。

## 部署核對

| 層 | 本地 bytes | .223 served/running | 結論 |
|---|---|---|---|
| Card JS | `3e2c21a` sha256 `53386dc8…` | sha256 `53386dc8…`（HTTP 200） | **已部署一致** |
| Backend `alerting.py` | `3e2c21a`（leading-digit regex 放寬） | 磁碟檔已修復（mtime 2026-12-12 11:14:54 GMT、33191 B）；主機層重啟後 leading-digit action save_rule 探針 **ACCEPTED** | **已部署且驗證生效** |

Backend 探針方式：WS `uninus_device_monitor/save_rule`（disabled rule、threshold 9999 不觸發、探測後即刪）。

## 測試矩陣（修復後基線）

- pure Python：179/179 PASS（Py 3.14.9）
- card contracts：192/192 PASS（Node 26.12.1）
- browser（geometry＋selected-scope）：5/5 PASS（Chrome）
- native ha_framework（HA 2026.9.1 venv）：212/212 PASS（background exit 0）
- `3e2c21a` 新增迴歸：`tests/card.selected-scope.test.cjs`＋`tests/test_alerting.py` 各 +20 行（leading-digit catalog/action）

## C 階段 live 驗收結果

1. **規則保存／重開持久化**：m5c-zero／m5c1-setvalue／m5c-owner 經 shipped card UI 保存成功；WS 重讀一致。
2. **Owner 撤權拒絕路徑**：U2（`udm_m5_owner`，system-admin）存 `m5c-owner` → 刪除 U2 → set A=85（>80）→ alert 開啟但 `action_status: failed`、目標 B 維持 42.0（dispatch 被拒、註冊服務未呼叫）。**通過**。
3. **非管理員拒絕**：U3（`udm_m5_viewer`，admin=false）於 `/profile/dashboard` WS 探針：`monitoring_catalog`／`save_monitoring`／`save_rule` → `unauthorized`；`monitoring` 讀取 → success。**通過**。
4. **Catalog leading-digit bug（C 階段發現之真 bug）**：.223 實 catalog 含 `script.1627266428150`／`script.1628653681611`，旧 regex 整份 catalog fail-closed（UI「無法讀取註冊服務」）。Card 層修復已部署（hash 一致）；backend 層待部署。部署後 live catalog 重驗未做（資源與 dashboard 已於清理移除；由 `3e2c21a` 迴歸測試覆蓋）。

## 清理基線（驗收後）

- rules：`[]`；alerts：全部 resolved（含歷史 m5c*／udm_live_aq8_create）
- monitoring：confirmed=true、entities=0（還原空基線）
- Lovelace resource `…/uninus-device-monitor-card.js?v=0.6.0`：已刪（51 條、ours 0）
- Dashboard `udm-m5-accept`：已刪（list 無該項）
- 臨時帳號 U2／U3：已刪（`config/auth/delete`）
- 隔離瀏覽器情境分頁：已關閉
- persistent notification：本輪規則動作均為 `input_number.set_value`，未經 PN 路徑；`/api/notifications` 非 core REST 端點（404），未另行盤點

## 殘留與發現（後續 slice／用戶動作項）

1. **Backend `alerting.py` 已驗證生效**：主機層重啟後，leading-digit action 之 save_rule 探針 ACCEPTED（需先將來源注册进監控清單）；configurator `#modal_restart` 於無 supervisor 之 core installation 仍為 no-op，重啟須主機層執行。
2. **YAML 層 Helper 殘留（已知、接受）**：`input_number.udm_m5_accept_a/b`（config_entry_id=None、REST 無 config entry → 源於 live `/config/configuration.yaml`；File editor 不可達）。**2026-12-12 用戶決策：不刪除，接受為已知殘留**（閒置無害实体；删除步驟仍記錄於項目 8 備查）。值：A=0、B=42。
3. **發現②（finding-orphan）**：C view orphan 列硬編碼「未知」，不讀 backend health 投影；屬獨立 slice，延後修復。
4. **環境觀察（非本整合）**：非管理員 session 於 .223 Lovelace 頁面 reproducibly 凍結 renderer（2/2；起於非管理員存取 admin-only dashboard；fallback dashboard 不含本 card）。WS 層拒絕已於非 Lovelace 頁驗證通過。
5. **舊 alert 記錄**：`udm_live_aq8_create`（resolved）等歷史 alert 記錄仍存於 alerting store（僅記錄、無規則）；未清除（屬歷史證據）。
6. **探針方法學修正（重要）**：save_rule 之 monitored_key 必須在「當前監控清單」內，否則一律 `validation_error`（與服務名 regex 無關）；save_monitoring 需附新 `catalog_id`，且 catalog 為分頁（200/頁、total 1218），候選列於 `rows`。本輪先前「backend PRE-fix」結論即為這兩點混淆產物，已作废；正確探針序列＝monitoring_catalog → save_monitoring(带 catalog_id) → save_rule 探針 → 還原。
7. **目錄拓撲發現（重要，影響後續部署）**：.223 的 `config_dir=/config`（REST /api/config），但 File editor（configurator）根目錄為 `/homeassistant`。觀察一致於：`custom_components/` 兩邊共用（上傳的 card/backend bytes 確為 runtime 所用），但 `configuration.yaml` 為兩份不同檔案——File editor 所見 189 行版本無任何 input_number 區塊（live 版才有 helper 定義）。推論 helper 源於 live `/config/configuration.yaml`；該檔 File editor 不可達 → 刪除需主機層編輯（見項目 2 步驟）。
8. **Helper 手動刪除步驟（主機層）**：`grep -n "udm_m5_accept" /config/configuration.yaml` → 刪除對應 `input_number:` 區塊兩筆 → `ha core check`（或 Developer Tools → Check Configuration）確認無誤 → 重啟 HA → 確認兩 entity 消失。還原基線時已將 A 設回 0（探測用 55 已還原）。
## finding-orphan slice 部署與 live 驗證（e429272、2026-12-12）

- 修復：C view 未歸屬 Entity 列改讀後端健康投影（`health.level` → STATUS_META 標籤＋最多 3 個 reason code），取代硬編碼「未知」。TDD：card.test.cjs 新增契約測試（RED 見硬編碼、GREEN 後通過）；contracts／geometry／selected-scope／operations／browser 全 EXIT=0；CI exact-head success。
- 部署 .223：File editor 上傳至 `custom_components/uninus_device_monitor/www/`（注意：card 在 www/ 子目錄；第一次誤傳至包根目錄的 stray 檔已於同日刪除）。served sha256 `8054eed8…` == 本地 e429272 bytes。
- Live 驗證：於 HA 頁直接 `import()` 已部署模組＋真實 hass 掛 card（self-cleaning，未建 dashboard/resource）；先將 helper `input_number.udm_m5_accept_a` 注册進監控清單（無設備 → orphan、health level `healthy`、無 reasons），C view orphan 列渲染 `input_number.udm_m5_accept_a — 健康`（舊碼會渲染「— 未知」）。驗證後監控清單還原為空（rev 24、entities 0）、card 元素移除。
- 教訓：File editor 上傳目標資料夾＝當前浏览資料夾；card.js 必須在 www/ 下上傳。
