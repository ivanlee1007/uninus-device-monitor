# ADR 0005 — B1 自訂暫停 TTL（custom pause duration）

- 狀態：Accepted（M5-B1；2026-12-13）
- 日期：2026-12-13
- 範圍：docs/plans/2026-12-13-m5-backlog.md §B1

## 背景

規則通知暫停固定一小時（`pause_rule_notifications` 硬編碼 `duration_seconds=3600`）。
M5-B1 要求規則級自訂 TTL（秒／分／時）、暫停中顯示剩餘時間、到期自動恢復＋audit
記錄 TTL 來源，且舊 config entry 無 option 時回落 3600s（compat）。政策帳本
（`OperationPolicyEngine`）本身已支援任意 60..604800 秒的固定到期與到期結算
（`_settle`/`_expire`＋`expire_suppression` audit），唯一硬編碼在 HA adapter 層。

## 決策

1. **TTL 來源三層，解析順序固定**：
   - 服務呼叫明確帶入 `duration_seconds`（可選欄位，int 60..604800）→ `ttl_source="service"`；
   - 否則 live 讀取 config entry option `pause_duration_seconds`（有效整數）→ `ttl_source="entry_option"`；
   - 否則內建 3600s → `ttl_source="default"`（舊 entry 無 option 即走此路＝compat）。
2. **Options flow 用官方 `OptionsFlow`（非 WithReload）**：HA 2026.9.1 的
   `OptionsFlowManager.async_finish_flow` 對 plain OptionsFlow 只
   `async_update_entry(options=...)`、不排程 reload；engine 持有 entry 參照並在每次
   pause 呼叫時 live 讀 `entry.options`，因此選項修改立即生效且不需 reload 中斷。
   本整合無 update listener，與 `OptionsFlowWithReload` 的限制亦不相容。
3. **Audit 記錄來源**：`set_suppression` 的 parameters 擴為
   `{duration_seconds, ttl_source}`，`ttl_source` 為封閉 literal
   （`service`/`entry_option`/`default`，定義於純層 `operation_policy.py`）。
   `validate_document` 同時接受舊 shape `{duration_seconds}`，升級後舊 ledger
   不被 quarantine；純 engine API `ttl_source=None` 預設保持舊 shape，釘選純測試不破。
   HA adapter 路徑永遠明確帶入 source，native 測試釘選。
4. **到期自動恢復語義不动**：仍由 `_settle` 在 observation gate／snapshot 存取時
   結算，寫入原有 `expire_suppression` audit（parameters 不变）。B2 恢復通知契約
   （暂停期間不發、到期後恢復）完全相容。
5. **Snapshot 契約 9→10 keys**：rule-notifications WS snapshot、service response
   snapshot 與 not_loaded fallback 皆加 `default_duration_seconds`（整數，有效預設）。
   Card 以同一 validator 驗證兩條路徑，並用此值做按鈕 label 與精確確認運算
   （記錄 duration===已知預設 且 ttl_source∈{entry_option,default}；跨升级 replay 的
   legacy 列容許無 ttl_source）。
6. **Card 剩餘時間為顯示層**：render 時以 `Date.now()` 計算，隨既有 30s alerting
   poll 與任何 re-render 更新；remaining<=0 顯示「已到期；請重讀確認」。顯示只經
   權威重讀替換（保留既有「display only replaced after authoritative read」釘選
   行為）；不加自動重讀計時器，避免背景 WS 讀與既有計數測試 flake。
7. **不改版本號**：manifest/pyproject/const/CARD_VERSION 契約保持 0.7.4；版本
   bump 屬 release 步驟（外部副作用，逐項報備）。

## 未採用方案

- **Number entity（每規則input_number）**：需新平台與實體生命週期，超出 B1 最小
  契約；service 參數＋entry option 已覆蓋「規則級自訂」與「整合預設」兩需求。
- **規則定義內嵌 TTL 欄位**：改動 M4 規則 schema／card 編輯器／規則驗證，爆炸
  半徑遠大於 B1 範圍；留待未來卡評估。
- **Card 每次送出明確 duration_seconds**：會使 entry option 對 card 路徑失效
  （card 固定覆蓋），語義不一致；card 不送、由後端解析，確認運算仍精確。
- **OptionsFlowWithReload**：本整合無 update listener 可用其自動 reload；且 live
  讀取已使 reload 非必要，避免 options 修改造成監控中斷。
- **到期自動重讀 card**：與既有「顯示只經權威重讀替換」契約衝突，並引入計時
  flake；顯示層以「已到期；請重讀確認」誠實標記快取落後。

## 結果

- 舊 entry（無 option）與舊 ledger（無 ttl_source 的 audit 列）全部回落／可載入。
- TTL 來源可稽核：audit 列直接記錄 service／entry_option／default。
- B4（device／incident scope）可复用同一 `duration_seconds`＋`ttl_source` 契約。
- 殘留風險：card 剩餘時間最多落後一個 poll 週期（30s）＋顯示不自動重讀；
  以「已到期；請重讀確認」與既有权威重讀路徑覆蓋。