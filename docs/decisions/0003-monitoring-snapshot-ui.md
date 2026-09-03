# ADR 0003 — 單一 snapshot 的監控檢視與重新整理策略

- 狀態：Accepted
- 日期：2026-09-03

## 背景

M2 需要在同一張 Lovelace card 提供色彩矩陣、區域泳道及告警指揮台。三個 view 必須呈現一致計數與健康狀態，並在 HA state 改變後避免顯示過期資料。M1 inventory 是 request-time、具權限縮限的 versioned WebSocket snapshot。

## 決策

1. A/B/C 共用 card 內唯一的 inventory snapshot，不各自查詢或直接讀取 registry。
2. Card 正式資料來源固定為 `uninus_device_monitor/inventory`；M0 `entity_ids` 只在 WebSocket 失敗時提供明確標示的 legacy fallback。
3. 設備即時健康由 snapshot 內 Entity `state`、`availability` 與 disabled 資訊，以單一前端分類函式計算；所有 view、摘要、篩選與排序重用同一結果。
4. HA `states` collection 變更後 debounce 一次完整 snapshot refresh。每次排程立即遞增 generation；只有目前 generation 的 response 可以 commit，避免 stale response 覆蓋。
5. View 選擇以 `localStorage`、可配置 `storage_key` 保存。`default_view` 接受 A/B/C 與 matrix/zone/command aliases，`allow_view_switch: false` 可固定 view。
6. 響應式判斷同時使用 card 自身 `ResizeObserver` 與 CSS media query；所有 grid child 可縮至容器寬度，不建立水平 scroll surface。
7. 狀態不得只靠顏色：每項同時提供文字、形狀與 ARIA label。View navigation 使用 tablist/tab semantics 與 roving tabindex。

## 後果

- 三個 view 不會因獨立 fetch 或獨立分類而產生計數差異。
- State storm 最多在 debounce window 後觸發一次新 request；request-time snapshot 同時反映 state、registry 與 permission 變化。
- 前端即時分類不是 M4 持久告警。C view 必須明示沒有確認、解除及歷史功能。
- Local fallback 只能呈現 configured Entity，不能宣稱是完整設備 inventory。

## 未採用方案

- 每個 view 各自查詢：增加負載並可能顯示不同世代資料。
- 在 `hass.states` 上逐項 patch 現有 snapshot：可能遺漏 registry/permission 變動。
- 只使用 viewport media query：panel、sidebar 與 card grid 中的實際可用寬度可能不同。
