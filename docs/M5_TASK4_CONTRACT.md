# M5 Task 4：靜音、到期與人工結案契約

> **範圍優先順序更新：** 使用者已允許適度限縮、要求先交付可用原型並停止擴充。當期只曝光rule scope、固定1小時暫停／取消及基本紀錄；device／incident scopes、人工結案、恢復通知與匯出等延期，原有未接線支援可保留但不宣稱交付。以下完整設計是backlog，不是本次原型的額外必做範圍；以 [原型計畫](plans/2026-10-19-m5-usable-prototype.md) 為準。

> 開發契約，不是已實作／部署聲明。使用者已批准修改 backend 與 Card；維持 Draft PR #13、Issue #6 open，不合併、部署、發行或控制實體設備。基準 `3a5c71634866c02ed262a915e4c84e5d56b6eb5f`。

## 已固定的產品語義

- incident snooze、Device Registry ID mute、rule ID mute 只抑制尚未派送的新通知；不刪已送通知、不改條件、automation 或設備狀態。
- 各 scope 採 OR；展示主因順序 `incident > device > rule`，同時保留所有命中。清除一個 scope 不越過另一個 scope。
- 固定絕對 UTC expires_at，`now >= expires_at` 即到期。期限嚴格整數 60..604800 秒；只有全新成功 request 可以延長，相同 request replay 不重算期限。到期／取消靜音不補送舊通知、不重置 duration／cooldown。
- Device 使用服務端目前 `entity_id → Entity Registry → 現存 Device Registry` 關係；改名不變，A→B 改綁立即採 B 的 policy。已確認無 registry/device 關聯的 entity 可不命中 device scope，保留 M4 無設備來源的通知；registry 錯誤／dangling 或無法判定不是「未靜音」，須 fail closed。caller 不提供此關聯。
- **使用者明確選擇：規則一經編輯或刪除即終止其靜音；重建須重設。** 即使重用相同 ID／相同內容也不得繼承。實作須在所有合法 M4 rule writer 的共同邊界處理，不可只更新新版 Card。
- 人工結案只接受目前 source active 且 reason=condition_met，要求確認及非空原因；不修改 M4 resolved／summary。UI 必須明示「人工結案，條件仍異常」，不能顯示 healthy。
- closure 黏在當前 incident ID；取消靜音不撤銷 closure，沒有隱藏 rearm/reopen。真恢復後再 breach 的新 incident 自然重新武裝；保留 M4 rule_changed／rule_deleted 的終止語義，不把它們偽稱數值恢復。
- workflow precedence：source resolved > manual closure > effective suppression > acknowledgement > active。condition_status 永遠獨立；首次 ack／closure 人員、時間與原因不被後來重複動作覆蓋。

## 相容性及持久性

保留現行 M4 source schema 1、ack ledger schema 1、operations v1 feed 與 acknowledge_alert response 完全相容。新 policy／closure／其 audit 放同一獨立 candidate ledger，一次 verified save 後 publish；不要以兩個檔案冒充跨 Store 原子交易。新增 operations_v2 projection 與新原生 response-only services，必須待新 Card 配套後才宣稱可用。

Policy ledger 預定 exact keys：schema_version=1、revision、clock_floor、policies、closures、audit。每個 scope/target 至多一筆目前 policy；policy exact fields：policy_id、scope、target_id、actor_user_id、created_at、expires_at、request_id，policy_id=request_id。Closure exact fields：actor_user_id、closed_at、request_id、reason。reason 為不含控制字元、非空白的 literal，1..240 字元，不修補輸入。

ID 保留現有規則：incident/request/actor 為 32 位小寫 hex；rule `[a-z0-9_-]{1,64}`；device 為 canonical Registry ID（服務端查證），不用 display name／legacy pseudo ID。Policies 上限 incident 500／device 500／rule 100；closures 500；audit 最近 500。不得為新項逐出仍有效 mute 或 active closure。所有 projection、候選及回傳資料深拷貝。

鎖序固定 source → acknowledgement（需聯合 projection 時）→ policy；policy-only command 可 source → policy。保留 request 先比完整 actor/action/target/parameters/expected_revision fingerprint，再對新 request CAS／驗證目前目標。Exact replay 回原 operation + current projection，不重寫、不延長；不同 fingerprint 重用 request 拒絕且不洩露原操作者。取消／不確定 save 後 unavailable，不猜測落盤結果回滾。

時鐘以可信 server UTC 為前提，不保證在任意離線 rollback 後知道真實流逝時間。期限載入不加回完整 TTL；durable expiry／clock high-water 防止已持久到期 policy 復活。偵測時計異常或 expiry commit 不確定時封鎖外送／新寫入並明示不可用，不以提前 unmute 掩蓋異常。

## Runtime 接線時必須滿足的邊界

1. runtime 在第一次 tick 前已有 default-deny gate，policy 尚未載入／損毀不放行通知；條件評估及真恢復／summary 繼續。
2. Gate 在 M4 durable pending intent 與 service dispatch 間執行；source lock 已持有，只可再取 policy lock，不重取 source lock。context 必須含 incident/rule/entity；不從通知文字反推。
3. policy reject/unavailable 不從整個 evaluator 丟掉 observation；使用既有 schema 允許的 suppressed status，詳細原因另列。保留既有 completion/cooldown 消耗，不補送。
4. Gate awaited I/O 後、handoff 前重查 lifecycle/generation 與 registry binding；最後核對與 service handoff 間不再 await。已開始的服務不能撤銷，muting 成功只涵蓋之後的派送。
5. Rule mute 取消在 source CAS／目標驗證之後、source config save 之前 verified persist；失敗則拒絕 source mutation。若 policy 已取消而後 source save 失敗，維持取消、記為變更嘗試，不假裝跨檔回滾／成功。來源改變前 crash 可能多通知，但不能讓舊 mute 掩蓋新規則。後續 exact replay 不重建已取消的 policy。
6. 所有人工作業必須先解析真 AuthManager active、existing、non-system admin，再 runtime／target／Store lookup；不接受 caller actor/context。外部動作仍只用現有安全 notification allowlist。
7. 每個 policy ledger 同時只能有一個 canonical live engine owner；4C setup／unload／reload 接線須阻止舊、新 runtime 重疊持有寫權。Per-instance asyncio locks 與 injected Store 不提供跨 engine／跨 process CAS，不得把此限制說成已實作分散式鎖。

## 依序切片與完成界線

### 4A 純政策模型／判定（先做）

只新增 `operation_policy.py` 與 `tests/test_operation_policy.py`。實作嚴格 policy／closure／minimal source context 驗證、OR/順序、絕對到期、workflow precedence、manual-close eligibility，全部以真 assertion RED→GREEN。純函數不能宣稱解決 clock rollback／durable transaction；未接線，不註冊服務、不改舊 feeds／runtime／Card。

### 4B durable policy engine

Policy + audit + fingerprint + bounded expiry/clock state，同一 verified candidate；source-first lock、CAS／重送、capacity／prune／取消。加入 rule-boundary retirement 的 internal API；持久到期及系統 audit 不偽造 human。

### 4C runtime／原生 API

共同 rule writer retirement、startup gate、dispatch context／registry tri-state／最後核對；真 Core Store/AuthManager/Registry、原生 response/error、兩種 mute/dispatch 排序、crash windows與不重播。保留 v1 shape，新增 v2 與新 services／translations。

### 4D Card／完整 wire

新版 v2 strict parser、scope mute／clear／人工結案二次確認、實際按鈕 → 原生 Core → Store → handler、兩 Card CAS、ownership／pending gate、focus／buffer／scroll／geometry；修正舊 C 檢視說明。每一階段規格審查先、品質安全後，最後精確 head CI；所有 runtime gates 完成前不宣稱靜音功能已交付。
