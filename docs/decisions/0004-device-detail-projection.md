# ADR 0004 — Permission-first 設備詳情與 dialog lifecycle

- 狀態：Accepted
- 日期：2026-09-07

## 背景

M3 要讓 A／B／C 三個監控 view 開啟同一台 Registry device 的 Entity 與診斷資訊，同時不能讓 Card 繞過 Home Assistant Entity read permission，亦不能把任意 attributes、credential 或無界 payload 傳到瀏覽器。詳情開啟期間仍可能發生 state refresh、scope 改變、設備刪除、card disconnect 與原生 dialog 非同步 close event。

## 決策

1. 延續 `uninus_device_monitor/inventory`，升為 schema v2；不新增管理員 Registry frontend command 或第二條 detail API。
2. HA adapter 必須先執行 Entity read permission filter，再讀取 state／metadata 並交由 pure inventory builder 投影。
3. Detail projection 僅接受明確且 type-checked 的 Registry 欄位、有效 timezone-aware UTC `Z` 時間戳；Entity state 與 safe-attribute scalar 另有明確長度／數值 bounds。Attributes allowlist 固定為 `friendly_name`、`device_class`、`state_class`、`unit_of_measurement`、`icon`。
4. Entity health 與 device aggregation 只使用 `health.py` 公開 helpers，輸出 stable level、reason code 與 rule ID。
5. Card 以 stable `device_id` 保存 selection。A／B／C 使用同一標準 HTML `<dialog>`，不得依賴 HA private frontend components。
6. Authoritative refresh 以 stable identity 更新已開啟詳情；設備消失、scope 變更、WebSocket failure 或 disconnect 時關閉 dialog 並清除 detail DOM。
7. 相同 `hass.states` 不重建 DOM。必要重繪保存搜尋 selection、控制焦點及 dialog scroll；原生 close intent 必須在 concurrent refresh／resize 前同步 reconciliation，延遲的舊 close event 不得清除新 selection。
8. Node contract tests 驗證 schema、safe rendering、keyboard/focus 與 async lifecycle；真實 Chrome gate 在 A／B／C、桌面／4K／430 px card 寬度開啟 adversarial detail 並 fail closed 驗證 overflow 與瀏覽器存在。

## 後果

- Card 只能看見帳號有權讀取且經 backend allowlist／bounds 處理的詳情。
- Detail 與監控 tile 使用同一 snapshot generation，避免獨立 API 造成 permission 或 freshness race。
- 全量 template rendering 仍存在，但以 no-op cache 與明確 UI state capture/reconciliation 避免丟失焦點、游標與捲動；後續若改成 incremental DOM，必須保持相同 contract tests。
- M3 health 是即時、可解釋狀態，不代表 M4 的持久告警 lifecycle。

## 未採用方案

- Card 直接呼叫 Device／Entity Registry private WebSocket commands：需要較高權限且 API 不穩定。
- 對外輸出全部 attributes 再由 Card redaction：敏感資料已離開 backend trust boundary，無法接受。
- 依 Entity ID 保存 selection：Entity 可重新命名且一個 device 可有多個 Entity，不是穩定設備身份。
