# ADR 0007 — M5-B3 人工結案（manual close / resolution）

- 狀態：Accepted
- 日期：2026-12-13
- 備註：編號假設 ADR 0005（M5-B1）與 0006（M5-B2）皆未合併時本卡取 0007；若 B1/B2 其後合併造成編號重疊，rebase 時重新編號（兩份 ADR 都保留）。

## 背景

M4 契約的告警只有兩種終點：條件恢復（recovered）或規則變更／刪除（rule_changed／rule_deleted）。管理者無法手動結案一個「已處理、但條件可能仍作用中」的持久事件；M5 backlog §B3 要求 service＋card 入口的人工結案（admin only、可信 actor）、結案後不再升級、新觸發開新 incident、稽核歷史不刪，並定義與 B2 恢復通知的交互（結案不發恢復通知）。

既有基礎：`operation_policy.py`（pure）已定義本設計的全部語義釘選——`can_manual_close`（僅 active＋condition_met 可新結案）、`validate_closure`（actor/closed_at/request_id/reason，reason 1..240 code points、無 Cc/Cf/Cs）、`project_workflow`（closed→workflow_status resolved、resolution_kind manual、condition_status 保留、notification_suppressed）；`operation_policy_engine.py` 已實作 `async_close_alert`（closures map＋close_alert audit chain＋replay/first-metadata-wins）並由 pure 測試釘選。B3 的範圍是將這些接到原生 service、card 與文件。

## 決策

1. **結案是 policy ledger 的 closure entry，不改告警紀錄**：條件紀錄（AlertEngine）繼續追蹤條件（condition_status 保留）；結案事實存在政策 ledger 的 `closures`（incident-ID keyed：actor_user_id／closed_at／request_id／reason）。workflow 決策與條件真相正交——「管理者已處理」不等於「條件已恢復」，這正是 `project_workflow` 區分 workflow_status／condition_status 的原因。不引入新的 alert status 值、不改 ALERT_FIELDS。
2. **資格（eligibility）**：僅 active＋reason=condition_met 的事件可新結案（`can_manual_close`，既有釘選）。source_unavailable 事件不可人工結案（條件真相未知，結案等於宣稱系統無法證實的恢復）；已 resolved／不存在的 alert_id 拒絕。`confirm_condition_active` 必須恰為 true（操作者明確確認條件可能仍被觸發）；audit parameters 釘選此值。
3. **admin only＋可信 actor**：原生 `close_alert` service（response-only）與 pause/resume 相同 admission 模式——`call.context.user_id` 重新載入使用者、拒絕 system／inactive／非 admin；admission 在取得 source＋policy 雙鎖之後、`_prepare`（可能持久化到期維護）之前執行（`async_close_alert` 新增 `admission=None` keyword，鏡像 `async_set_suppression`；既有 pure 測試零改動）。wire 上出現 `actor_user_id` 等任何多餘欄位 → vol.Invalid；持久化 actor 永遠來自 context。
4. **Idempotent replay＋first-metadata-wins**：相同 request_id＋指紋（action/target/parameters/expected_revision/actor）→ replay 原收據、不產生新 commit；不同 request_id 對已結案事件 → outcome `already_closed`，原 closure metadata 保留（先到的 metadata 贏）。收據在事件後續變成不合資格（如 source_unavailable）後仍可 replay——已承諾的收據不因條件變化被丟棄。
5. **新觸發開新 incident（reopen 語義）**：結案不動告警紀錄，因此不消耗規則的 active slot；結案事件自然恢復 → resolved(recovered)，closure 在紀錄保留期間存活；恢復後再違規 → 新 alert（新 id）、不在 closures、可獨立結案。結案後條件持續違規：零 dispatch、紀錄不改寫（條件追蹤無聲繼續）——「結案後不再升級」的具體內涵。
6. **稽核完整、不刪除**：結案 append-only——close_alert audit row（revision chain、actor、parameters {confirm_condition_active, reason}）＋closures entry；任何路徑都不刪除歷史。保留語義沿用既有 bounded ledger：audit 最多 500 列；closures 鍵於仍保留的 alert 紀錄（source 紀錄被 MAX_ALERTS 淘汰時 closure 一併消失——既有 bounded-history 行為，B3 未改變）。
7. **與 B2 恢復通知的交互（結案不發恢復通知）**：
   - 結案不是條件轉換：不 resolve 告警紀錄、不 queue 任何 dispatch → 結案本身零通知（native 測試釘選：結案前後 dispatch spy 零增加、source snapshot 不變）。
   - B2（PR #42，未合併）的恢復通知只在 active→normal 的條件轉換（reason=recovered）發送。B2 程式碼已預留本邊界註解（「the future manual close … never notify (B3 line)」）。
   - **Rebase 契約（QA/後合併者必讀）**：B2 現行實作對「已結案但仍 active 的事件」之條件恢復仍會發恢復通知（若 opt-in）。B2 卡自身驗收要求「suppressed while paused or after manual close」——合併 B2＋B3 後，恢復路徑必須查 policy ledger closures：已結案事件的恢復記錄 `recovery_action_status="suppressed"`、零 dispatch。B3 的 closure 側已由本卡釘選；恢復側的 suppression 檢查落在 rebase/QA（B2 的 recovery block 在 alerting.py `async_evaluate` 的 `not breached` 分支）。
8. **Card 契約**：`_validateRuleNotifications` 接受非空 closures（incident id 32-hex、exact 4 keys、utc closed_at、reason 與後端 validate_closure 同網域——1..240 code points、無 Cc/Cf/Cs；banned-class ranges 由 Python unicodedata 產生、單一 /u regex 精確比對——無 /u 時 surrogate range 會誤殺所有 supplementary 字元）與 close_alert audit rows（target scope=incident、outcome closed/already_closed、parameters 釘選）；未知 action 仍 fail-closed。結案按鈕僅對 eligible（active＋condition_met＋未結案＋政策 feed 新鮮）事件顯示；原因 input 必填；五鍵 wire（alert_id/confirm_condition_active/reason/expected_revision/request_id）；response 收據確認（operation 與 durable audit row 全欄位相等、actor==card user、closure 存在；already_closed 保留原 metadata 不誤判）；conflict → 重讀政策 feed、不自動重送；未確認收據 → 政策 feed fail-closed。結案狀態顯示「已手動結案 · actor · closed_at · 原因」（escaped）；歷史列表加 close_alert 標籤；scope note 更新（不再宣稱「不提供手動解除」）。
9. **版本號不動**：維持 0.7.4（release 為外部副作用，逐項報備）。**Cache bust 注意**：pre-B3 快取 card 要求 `closures === {}`——B3 後端部署且有人結案後，舊快取 card 的政策區塊會 fail-closed（錯誤 UI、不遺失資料、不影響確認功能）；部署時需更新 resource query 或重加資源（與 ADR 0006 決策 9 同類）。

## 後果

- 舊 storage／舊 client shape 全部可載入（closures 空 map 為既有合法值）；未合併的 B1/B2 熱點（backlog EOF、CURRENT_PRODUCT_GOALS bullet、prototype 測試檔、ADR 編號）照 hotspot 註記處理：後合併者 rebase 時兩卡交付都保留。
- 結案不撤回已送出的通知、不影響暫停／確認功能；三個操作（acknowledge／pause／close）各自獨立的 durable ledger，互不改寫對方紀錄。
- 測試：native 11 案例（admin-only＋auth-before-lookup、可信 actor＋結案零通知＋source 不變、spoofed actor/unknown fields 拒絕、wire strictness、eligibility（source_unavailable/resolved/unknown）、replay＋first-metadata-wins＋ineligible 後仍可 replay、stale revision conflict、新 incident＋停止升級＋結案事件可再結、restart 後 closures/audit 完整、audit chain 完整、wire metadata＋WS call）、pure 1 案例（admission 先於任何持久化、revoked → 零寫入）、card 4 案例（closures/close_alert 驗證矩陣＋240 code points 邊界、按鈕資格矩陣、五鍵 wire＋收據確認＋escaped 顯示、blank/conflict/tampered 不自動重送）。