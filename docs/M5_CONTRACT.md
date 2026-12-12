# M5 告警處置契約（開發中）

> **2026-10-20新產品目標優先。** 管理者先設定監控Entity清單（預設空白）、依MQTT等來源批次選入後逐項增修，以及選用HA已註冊service告警，已成為當期必要功能。下方舊的「僅確認／一小時暫停原型」與固定通知限制不再限制這三項開發；完整要求見[CURRENT_PRODUCT_GOALS](CURRENT_PRODUCT_GOALS.md)。其他延期項仍不追加。

> **當期交付已依使用者最新指示限縮為可用原型。** 只完成告警確認、該告警規則暫停通知1小時／取消、基本操作紀錄；設備／incident獨立scope、人工結案、恢復通知、進階歷史／匯出與M6延期。以下完整M5條目保留為backlog，不再當成本次原型必須全部完成的gate。權限、真實持久化、現有M4行為及不得假報成功仍保留。當期範圍／驗收以 [原型計畫](plans/2026-10-19-m5-usable-prototype.md) 為準；不自動部署、合併、發行或關閉完整M5的Issue6。

本文件是 Issue #6 的實作契約，**不是 M5 完成、部署或正式發行聲明**。基底為已通過實機驗收的 M4：main `856fd4ebf13d859a30348272776438d2a3dcff2b`。目前 `.223` 保留 M4；新工作只在 `feature/m5-operations-workflow`。完整實作步驟見 [M5 plan](plans/2026-10-18-m5-operations-workflow.md)。

## 完整範圍，不得以第一切片替代

- active／acknowledged／snoozed／resolved 的操作生命週期。
- 單設備及規則靜音，有限期限、到期及重啟後剩餘時間語義。
- 明確選擇的恢復通知；成功／失敗／中斷結果及可信操作人員稽核。
- 原生 Card 的確認、靜音、人工解除與歷史操作；保留選取、輸入與衝突提示。
- 多瀏覽器並行、持久冪等、過期請求不覆寫、不重複執行或倒退。
- 有界歷史／去重保留、分頁與匯出。
- 本機真 Core／真 Store、前後端 wire、指定實機管理員及真正非管理員等完整驗收。

## 首切片：純領域確認與稽核

此切片僅新增 `operations.py` 與純領域測試，尚不註冊 HA 服務／讀取端點，也不新增 Card 控制。完成該切片不表示使用者已可在 HA 操作 M5。

### 條件與處置分離

M4 的條件 Store 與判斷維持 schema 1、active／resolved，原有觸發、去重、通知安全子集、冷卻與摘要數值不變。確認不是數值恢復，不停止判定、不取消通知政策、不重新開啟 incident。

操作 ledger 為獨立文件，包含同一次原子 save 的確認 metadata 與稽核。對外操作 projection 才顯示 acknowledged；每筆同時提供 `condition_status`。真正來源 resolved 永遠優先，不能被晚到的確認回應重新變成 acknowledged。M4 舊 `alerting` feed 不會悄悄換成不相容 schema。

### 首切片資料格式

Ledger exact keys：`schema_version=1`、`revision`、`acknowledgements`、`audit`。

- `revision` 為操作 revision，不是 M4 規則 revision。嚴格整數，不接受 bool／字串，最高 `2**53-2`；無遞增空間即拒絕。
- 確認表以 32 位小寫十六進位 incident ID 為 key；值精確為 `actor_user_id`、`acknowledged_at`、`request_id`。使用者及 request ID 亦同樣嚴格驗證，不修補不合法來源值。
- audit 精確欄位：`request_id`、`alert_id`、`actor_user_id`、`action`、`expected_revision`、`revision`、`occurred_at`、`outcome`。首切片 action 只接受 acknowledge，結果 acknowledged 或 already_acknowledged。
- UTC 時間、欄位集合、唯一 request、revision 次序與仍保留的原始確認／audit 對應均驗證。格式錯誤或不支援文件整份 fail closed，不能偷偷當空白新文件再覆寫。
- 最近 500 筆操作是稽核及持久 request 去重視窗；確認表最多為來源 `MAX_ALERTS=500`。只清除來源已不再保留的 incident metadata，不移除保留中 active 的確認。
- Store transport 必須區分「不存在」與「損毀／不支援」。真正 HA Store 外層 envelope 的守門與檔案系統測試屬下一切片，不由純記憶體測試冒充完成。

### 鎖、持久性與冪等

1. 一律先取來源 `AlertEngine.lock`，再取 operations lock；跨 awaited save 保持鎖定，與真實恢復／規則變更序列化。
2. 狀態不可用、paused／stopped 不接受新處置。停止期間已確認完成的持久 commit 可完成一次，但來源不可用時不可回報可用成功；不可自行啟動來源。
3. 相同保留中 request ID、actor、incident 與 observed revision 的重送，回覆原始 operation 及**目前** projection，不另寫入。不同 fingerprint 重用 ID 直接拒絕，不暴露原操作者資訊。
4. 新 request 必須 CAS 比對操作 revision，且 incident 仍真實 active；missing／resolved 不可確認。超出去重視窗的舊重送帶舊 revision，仍被 conflict 拒絕。
5. 首次確認的操作者／時間不被後來確認覆蓋；新 request 對已確認 active incident 記錄 already_acknowledged。
6. workflow 與 audit 以同一候選 ledger 先儲存、後 publish。錯誤／取消時不樂觀顯示成功，停止後續寫入；不猜測磁碟是否完成而回滾。錯誤訊息不能含原始 Store 例外或敏感資料。
7. 投影／結果／傳給 Store 的資料均深拷貝，呼叫者不能修改引擎內部狀態。不可用時不回傳可操作的快取告警／audit。

## Task 2 的 wire 與權限（本機兩階段審查通過，尚未部署）

- 管理員專用讀取契約：`uninus_device_monitor/operations`。Envelope 為 schema_version、revision、source_revision、available、error、alerts、audit。
- 原生 `uninus_device_monitor.acknowledge_alert`：只接受 `alert_id`、`expected_revision`、`request_id`，採 response-only。原生 `call_service` 成功 result 外層是 `{context,response}`，其中 response 才是 `{operation,snapshot,replayed}`；不可把外層直接當 snapshot。
- Card 必須以 `callWS` 的 `call_service` 和 `return_response:true` 呼叫；不可用無回覆 `callService` 假設成功。
- HA adapter 只信任 `ServiceCall.context.user_id` 對應的真實、有效管理員。缺少 actor、`system_generated` 系統身分（即使 active／admin 為 true）、一般使用者、額外 caller-supplied actor 欄位，在目標／Store 讀取前拒絕。純領域 `actor_user_id` 參數不能直接暴露成任意客戶端欄位。
- M4 的 c003 實機拒絕證據不是 M5 服務權限證據；M5 必須另測真正註冊 handler 與實機帳號。
- 兩版 pinned Core 的實際 native error wire：service 授權拒絕是 `home_assistant_error`／`Unauthorized`（沒有 integration translation），不同於 read-feed 的 `unauthorized`；衝突／無效／不可用是 `service_validation_error` 加 integration translation_key `operation_conflict`／`operation_invalid`／`operation_unavailable`。額外欄位是 `invalid_format`，缺少回覆要求是 homeassistant 的 `service_lacks_response_request`。不應把所有 `home_assistant_error` 都當成權限失效，也不展示 raw exception。完整實際欄位見 [Task 2 驗證](M5_TASK2_VERIFICATION.md)。

## Task 4 分層契約

使用者已允許 backend／Card 實作，且明確選擇「規則編輯或刪除立即終止靜音，重建須重設」。詳細語義、source/policy 跨檔 crash 窗口、UTC 前提、v1 相容及接線順序見 [Task 4 契約](M5_TASK4_CONTRACT.md)。Task 4A 只完成未接線純政策模型與兩階段審查；見 [4A 驗證](M5_TASK4A_VERIFICATION.md)。不能稱作靜音／人工結案已可在 HA 操作。

## 後續設計門檻

靜音 scope 必須固定 incident／Device Registry ID／rule ID 與優先權；不是把 display name 當 identity。人工解除在數值仍異常時要有明確確認及 rearm 政策。恢復服務跨條件與操作 Store 的 crash window 必須先定義、直接測試，不能宣稱有兩個檔案就天然具有原子交易。系統動作的 actor 應標示 system，M4 舊資料未知操作者就保持 unknown，不補造歷史。

所有外部動作仍限既有明確安全子集；本階段不控制真實設備、不擴大成任意 `domain.service` 執行器。

## 合併／部署門檻

保持 Draft／Issue #6 open。每個新增行為先觀察真正 RED，再 GREEN；獨立規格審查先於獨立品質／安全審查。全套 Python／兩版 Core／Node／Chrome、實際前後端 payload bridge、精確 head CI 與授權實機測試均完成後，才能宣稱 M5 完成。這不等同 M6 正式 HACS 發行；不得提前建立 Release。
