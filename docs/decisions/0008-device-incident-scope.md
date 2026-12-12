# ADR 0008 — M5-B4 設備／incident 獨立暫停 scope

- 狀態：Accepted
- 日期：2026-12-13

## 背景

M5-B4（docs/plans/2026-12-13-m5-backlog.md §B4）要把暫停／抑制 scope 從 rule 擴到
device 與 incident：`scope=device` 只暫停該設備的全部規則、其他設備不受影響；
`scope=incident` 只暫停該 incident；同設備 sibling 連帶暫停為可選項；並與 B1 自訂
TTL（PR #41，未合併）交互。pure ledger 與 engine 自 scaffolding 起已接受三種
scope（`validate_policy`、`project_workflow`、`_current_target`），但 HA 服務層寫死
`scope="rule"`、notification gate 只檢查 rule policy、`device_exists` 未接線、Card
驗證器拒绝非 rule 記錄（fail closed）。本卡補齊这条链，不动正式站 `.222`。

## 決策

1. **Wire 向後相容**：`pause_rule_notifications`／`resume_rule_notifications` 新增可選
   `scope`（缺省＝`rule`，即舊 wire）、`device_id`、`incident_id`；`rule_id` 降為可選。
   _vol_ schema 只宣告鍵（`object`、不 coercion）；恰好一個目標欄位且與 scope 相符、
   識別碼型別（rule＝`[a-z0-9_-]{1,64}`、device／incident＝32 位小寫十六進位）等严格
   檢查全部在 pure 層 `resolve_suppression_target`（operation_policy.py），失敗＝
   `ServiceValidationError(operation_invalid)`。未知鍵仍由 schema 拒绝（vol.Invalid）。
2. **include_siblings 為 pause 專屬、rule scope 專屬、必須恰好 `true`**：resume wire
   不宣告此鍵（出現＝vol.Invalid）；pause 搭配 device／incident scope＝operation_invalid；
   `false`／非布林＝operation_invalid（與 B3 `confirm_condition_active is True` 同一紀律）。
3. **sibling 旗標只存 audit parameters（稀疏）**：set_suppression 的 parameters 要式為
   `{duration_seconds}` 或 `{duration_seconds, include_siblings: true}`（僅 rule target）；
   policy 列維持 B4 前 7 鍵不变（snapshot contract 零變更、Card 無需吃新鍵）。
   旧 ledger 的 duration-only 列继续有效，不隔離（與 B1 ttl_source 同一 compat 紀律）。
4. **Gate 於 dispatch 時以「目前 Registry 真值」解析設備**：rule policy（自身規則）、
   incident policy（`context["incident_id"]`）、device policy（觸發規則實體的
   `entry.device_id`）任一命中即抑制；sibling 連帶＝帶旗標的 rule policy 之目標規則
   實體與觸發實體同設備時抑制。設備解析失败／無設備（orphan）＝不比對任何 device
   scope（退回 B4 前行為，Registry 異常不得静默暂停無關通知）。設備暫停因此自動
   涵蓋該設備「現時與未來」的規則；incident 暫停只認该 incident id，結案／恢復後
   的新 incident 是新 id、不受暫停。
5. **sibling 旗標由 audit 列回查**（`request_id == policy_id`）：audit 修剪（>500 列）
   後旗標遺失＝退化为不連帶（該 policy 仍暂停自身規則）；核心 rule／device／incident
   抑制不受影響。
6. **Admission 與權限**：device 入帳前经 `device_exists`（Device Registry 成員、
   异常＝拒绝）；incident 入帳前须為 active alert（`_current_target` 既有語義）。
   所有 scope 共用 control() 的 admin admission（先於 target lookup），非 admin＝
   Unauthorized；native 測試断言 device／incident／sibling／resume 全部拒绝。
7. **Card 双 shape 验证**：policies／audit targets 接受 rule／device／incident（目標
   型別依 scope），唯一性改以 `scope:target_id` 鍵（32-hex rule id 與 device id 可
   合法共存）；set_suppression parameters 接受稀疏旗標（且僅 rule target）。每規則
   暫停顯示／toggle 查詢加 scope 守卫（device policy 的 target_id 不得被誤判為該
   規則已暫停）；歷史列加 scope 标签（・裝置範圍／・事件範圍）與 ・含同設備 標記。
   Card 自身 toggle 仍為 rule scope、固定 3600、四鍵 wire（receipt 檢查不变）。
8. **TTL 交互（B1 rebase contract）**：main 上所有 scope 沿用固定 3600（compat 回落）；
   native 测试钉住「裝置 policy 自行到期→該設備恢復、其他設備全程不受影響」。
   B1（PR #41）合併後 rebase 時，三層 TTL 解析（service > entry option > 3600）
   套用到所有 scope——engine API 本即 per-policy duration，scope 正交；届时
   validate_document 的 parameters 要式扩展为 {duration_seconds, ttl_source?,
   include_siblings?} 闭集（B1＋B4 双扩展合并），本卡测试中拒绝 ttl_source 的
   断言须随 rebase 更新。

## 後果

- 暂停语义为「联集」：device／incident／rule／sibling 各自独立入帳，任一命中即抑制；
  resume 只清除单一 scope 的 policy，其余 scope 的暂停仍生效。
- 规则编辑／删除只 retire rule scope（`retire_rule` 既有語義）；device／incident
  policy 不受規則寫入影響，依自身 TTL 到期。
- 已知边界（文件化、不修）：incident policy 到期後若 alert 已 resolve，resume 該
  target 会因 `_current_target` 要求 active 而 operation_invalid（incident 已不可
  操作，政策亦已到期）；rule scope 因規則持久而無此情形。
- Card 快取舊版時：新 shape 的 device／incident policy 会让旧 Card 的严格验证
  fail closed（整個規則通知區塊顯示無法使用；不影響其他區塊、無資料風險）。部署時
  需 version bump／cache-bust（與 B1 相同的 releases 紀律，另案報備）。

## 未採用方案

- 旗標写进 policy 列（第 8 鍵）：gate 读取较直接，但扩大 pure `validate_policy`／
  `project_workflow`／Card 三层契约，且 project_workflow 会把旗標洩进无关投影；
  audit parameters 才是「使用者請求」的稽核本分。
- 一次服務呼叫 cascade 多筆 policy（衍生 request_id）：違反 ledger 一次請求一筆
  receipt 的 idempotent replay 模型，拒绝。
- gate 时间预先解析設備並写进 policy：Registry 真值会漂移（實體改綁設備），
  与 `project_workflow`「CURRENT registry-derived canonical device ID」的既有
  语義矛盾；gate-time 解析才是一致真值。
- area／config-entry 階层的 sibling 連帶：超出「同設備 sibling」的既有产品语義
  （inventory 文件一詞一義），不追加。