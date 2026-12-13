# ADR 0006 — M5-B2 恢復通知（recovery notification）

- 狀態：Accepted
- 日期：2026-12-13
- 備註：編號假設 ADR 0005（M5-B1 自訂暫停 TTL，sibling 卡）已先行合并（派遣優先序 B1→B2）；若本卡先合并，rebase 時重新編號。

## 背景

告警規則從 active→normal 時，使用者只能靠告警紀錄翻轉自行推測恢復；M4 契約明確「Recovery resolves the active record」但不發送任何通知。M5 backlog §B2 要求：opt-in 的恢復通知沿用告警 service 通道、復用去重／冷卻政策、暫停期間不發，並定義與 B3（人工結案）的交互邊界。

## 決策

1. **規則級 opt-in 欄位 `notify_on_recovery`（bool，預設 false）**：加入 `RULE_FIELDS`；`validate_rule` 接受任何「base 欄位＋monitored_key／notify_on_recovery 兩個可選欄位的任意組合」的歷史 shape（v1 無 monitored_key、pre-B2 無 notify_on_recovery 皆可載入），標準化後輸出永遠是完整 key set。未選 `action` 時欄位 inert（無通道即無通知），不額外做跨欄位驗證。
2. **告警紀錄欄位 `recovery_action_status`**：與 `action_status` 同值網域（none／pending／succeeded／failed／suppressed／interrupted），只存在於 resolved 紀錄（active 告警必須為 none，validator 強制）。pre-B2 storage 的舊 alert 缺少此欄位時 in-place normalize 為 "none"（升級不 quarantine，與 rule 相同待遇）。
3. **共用 service 通道**：恢復通知直接沿用規則的 `action`（同一服務、同一 data/target、同一 dispatch 路徑），不新增 service、不新增 action 種類；HA 端 `_dispatch` 的權限／generation／policy 複查完全復用。
4. **共用 cooldown 窗口（dedupe 政策復用）**：恢復 dispatch 前檢查同一個 per-rule `cooldown_started` 錨點——距上次任何通知嘗試（告警動作或恢復動作）不足 `cooldown_seconds` 時直接記錄 `suppressed`、不派遣、不保留冷卻錨點；否則走與告警動作相同的 durable intent（pending＋保守 UTC 錨點 253402300799）→ dispatch → completion（含 restart 後 pending→interrupted）。「轉一次發一次」由告警狀態機保證：resolved 後的 steady normal 沒有 active 告警，永不重發。
5. **只認條件式恢復（B3 邊界）**：只有 `reason="recovered"`（值回到正常）會觸發恢復通知；規則編輯／刪除經 `_resolve()`（rule_changed／rule_deleted）不發。B3 人工結案將來以非 recovered 原因結案（且 closure 後 workflow projection 的 `notification_suppressed` 為 true），天然落在本通知路徑之外——此邊界已寫入 M4_CONTRACT 並由純測試釘選。
6. **暫停抑制**：規則暫停（`pause_rule_notifications` policy gate）對恢復通知與告警動作完全相同——gate 拒絕 → `suppressed`、零呼叫；lifecycle pause／stop 使 dispatch 前的恢復 intent 失效（interrupted、零呼叫）。恢復後新告警與新恢復照常。
7. **operations ledger 契約隔離**：`OperationEngine._snapshot` 投影時 strip `recovery_action_status`——operations 確認 ledger 是獨立 strict read contract（card 端 `exact()` 14 keys 釘選），B2 事實只留在 alerting 契約；與 card `_rememberResolved` 的 whitelist import 同一紀律。
8. **Card 契約**：snapshot validator 同時接受 13 keys（pre-B2）與 14 keys（B2）rule shape；`recovery_action_status` 存在時驗證值網域。規則編輯器新增 opt-in checkbox、規則列表顯示「恢復通知：開啟／關閉」、告警列表顯示「恢復通知結果」。save payload 永遠帶 `notify_on_recovery`（durable snapshot equal 比對需要完整規則）。
9. **版本號不動**：feature PR 維持 0.7.4（release 為外部副作用，逐項報備）；card 以 `?v={VERSION}` 快取，契約變更未 bump 版本時舊快取 card 會 fail-closed 拒新 snapshot（不遺失資料），部署時需注意 cache bust。

## 後果

- 未 opt-in 的規則行為零變化（零呼叫）；舊 storage／舊 client shape 全部可載入，升級不中斷。
- 恢復通知與告警動作共享 cooldown：告警剛發完就恢復時，恢復通知會被抑制（記錄為 suppressed）——這是「復用冷卻政策」的明確語義，不是 bug。
- B3 實作時：人工結案不得復用 recovered 原因；結案後的新觸發開新 incident，其恢復通知照常適用本契約。
- 測試：pure 6 案例（transition 單發／steady normal 不重發／未 opt-in 與無 action 零呼叫／cooldown 共用／rule_changed 不發／pending restart→interrupted／legacy shape normalize＋strictness）、native 5 案例（real-core 單發＋durable、零呼叫、cooldown 抑制、legacy storage 升級載入、暫停抑制＋resume 後恢復）、card 契約 2 案例＋既有釘選更新（save payload、equal 比對、geometry fieldCount 14→15）。