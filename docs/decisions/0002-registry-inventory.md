# ADR 0002 — Registry-backed inventory 與權限邊界

- 狀態：Accepted（M1；Live HA gate 已通過）
- 日期：2026-09-02

## 決策

1. 設備主鍵使用 Home Assistant Device Registry 的 `device_id`；Entity ID 只作關聯欄位，不作設備識別。
2. Inventory 是 request-time snapshot，不建立第二份 registry cache。Registry 更新、Entity 改名或設備刪除會在下一次 WebSocket request 反映，避免 cache 失同步。
3. 對外介面為 `uninus_device_monitor/inventory` authenticated WebSocket command，schema 固定帶 `schema_version`。
4. 非管理員先按 HA `POLICY_READ` 過濾 Entity，再只保留至少有一個可讀 Entity 的設備及其相關 Area／Label；不得以 custom command 繞過 HA 權限。
5. 沒有 `device_id` 或仍指向已刪除 Device 的 Entity 明確放入 `orphan_entities`，不建立假的設備。
6. Device／Area／Label 篩選類別間採 AND，同類別多值採 OR；Area/Label 比對包含設備、Entity 與有效 Area 的聯集。

## 理由

Registry ID 比 Entity ID 穩定，適合後續告警、確認與歷史關聯。Request-time snapshot 對目前規模足夠，且比自行維護事件同步 cache 更容易正確處理改名與刪除。WebSocket 可提供結構化、可版本化回應，也能在後端集中套用權限。

## 後果

- M2 card 必須透過此 command 取得 inventory，不能直接呼叫管理員 registry commands。
- 目前每次 request 都走訪 registry/states；50-device/150-Entity pure build 已有可重現效能測試。若未來規模造成瓶頸，再以相同 schema 導入事件驅動 cache。
- Live HA 已以非管理員帳號驗證 command 可用且權限縮限生效；M1 可進入合併與關閉流程。
