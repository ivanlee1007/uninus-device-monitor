# M5 Task 2 本機驗證（2026-10-18）

**狀態：Task 2 本機後端已通過回歸、獨立規格重審及獨立品質／安全審查，可納入程式提交。** 候選為 0.6.0，尚未部署或完成整體 M5。程式提交及精確 head CI 以 Draft PR #13 的實際紀錄為準。

## 實作範圍

- `operations_ha.py`：獨立 operations 真 HA Store、管理員專用 read WebSocket、原生 response-only `acknowledge_alert`。
- GuardedStore 以 optional expected-key／validator 泛化，原 M4 預設不變；包含外層 envelope、損毀 residue、大小及實際磁碟讀回，辨識 Core 吞掉／延後寫入。
- 操作者由真正 HA AuthManager 及 ServiceCall context 取得，不接受 client actor；缺少、失效、停用、一般使用者拒絕，不先查 target／Store。
- Setup／unload 持有正確來源、matching-pointer cleanup、refused-unload resume；停止／暫停期間即使已持久 commit，也不回傳可用 service success。
- manifest／const／pyproject／Card VERSION 為 0.6.0 候選。Card **僅改 version／header metadata，沒有 M5 確認按鈕或新介面**。
- 已核准 `operations.py` 沒有修改；現場仍是已驗收 M4 0.5.0。

## 控制端實際重新執行

| 測試邊界 | 結果 |
|---|---|
| Dependency-free Python | 101 tests，OK |
| 真 Core 2026.9.1 | 30 tests，OK |
| 真 Core 2026.10.2 | 30 tests，OK |
| Node 26.7.0／Chrome | 88 tests，88 pass，0 fail／cancel／skip |
| Ruff、diff whitespace | OK |
| Task 1 operations.py 比對 HEAD | 無差異 |

兩版 Core 的原生 wire 逐欄位比對相同；控制端 raw logs、結構化 totals 與實作 RED／GREEN 記錄位於 [`evidence/m5-task2-20261018/`](evidence/m5-task2-20261018/)。這次真 Core 已測試新 operations adapter，不再只是既有 M4 基線；但**仍不是 Live HA／真人 c003 驗收**。

Core 原生 corruption postfix 在 Windows 含不合法冒號；測試僅固定 postfix clock 為合法 fixture，真正 JSON 損毀偵測、Core rename、第二次啟動及 GuardedStore residue 拒絕仍由原實作執行，不以假的 rename 代替。

真實檔案系統寫入失敗測試故意用目錄阻擋 atomic replacement，Core 會記錄 expected PermissionError／WriteError；最終測試仍 OK，且操作 revision 維持 0、來源未改。不能把測試中的預期錯誤當成 live 故障，也不能只看 Store 回傳就宣稱成功。

## 已捕捉的原生 wire（不是手工編造回應）

完整欄位見 `native-wire-contract.json`。

- `hass.callWS(call_service)` 的成功 result 是 `{context,response}`；真正操作結果在 `response={operation,snapshot,replayed}`。Card 不能把外層直接當 operations snapshot。
- 衝突／無效／不可用：`service_validation_error`，translation_domain=`uninus_device_monitor`，key 分別為 `operation_conflict`／`operation_invalid`／`operation_unavailable`。
- 非預期錯誤：`home_assistant_error`，integration key=`operation_failed`，不回傳原始例外。
- **原生 service Unauthorized 是 `home_assistant_error` + message=`Unauthorized`，沒有 integration translation 欄位。** 不可假設等於 read WebSocket 的 `unauthorized`。
- Read-feed 拒絕是 `unauthorized`；多餘 actor／context 欄位是 `invalid_format`。
- 忘記 `return_response:true` 是 `service_validation_error`，domain=`homeassistant`，key=`service_lacks_response_request`。

## 初次規格審查：BLOCKED（歷史；修正後已獲重審 PASS）

審查者以真 Core 2026.10.2 的 `AuthManager.async_create_system_user(..., group_ids=[GROUP_ID_ADMIN])` 建立隔離的 system_generated=true／is_active=true／is_admin=true 身分，經真正已註冊的 ServiceRegistry 呼叫確認，得到成功結果與 ledger revision 0→1。原 guard 只驗證存在／active／admin，沒有拒絕 system_generated，違反僅允許可信真人操作者的契約。

此直接重現優先於上表原有 30／101 tests 全綠；不能以套件綠燈忽略具體權限缺口。修正限定為服務 guard 在 runtime／target lookup 前拒絕系統使用者，以及真 AuthManager 系統管理員、lookup sentinel、Store／source 不變的回歸測試。修正後必須重新執行兩版 Core、獨立規格重審，再進品質／安全審查。

## 權限修正回歸

僅修改服務 guard 與對應 Core 測試：在任何 runtime lookup 前拒絕 `user.system_generated`。真正 AuthManager 的 system administrator 及 system nonadmin 均經原生 ServiceRegistry 拒絕，lookup sentinel 為零，ledger／audit／source 及實際檔案不變；正常真人管理員仍成功。

修正代理先取得實際 `Unauthorized not raised`、revision 0→1 及 lookup／檔案變更的 RED，再取得 focused 4 tests GREEN。控制端另外重新執行：Core 2026.9.1 與 2026.10.2 均 31 tests OK，見 `parent-post-fix-validation.json`；修正 RED／GREEN 和原始結果以 `m5-t2-system-user-*` 保存。綠燈不能取代獨立審查。其後獨立規格重審已 PASS：原 system administrator 攻擊被拒，lookup 0 次、revision 0、真磁碟與來源不變；另測真人提交後 system admin 重送同 request，以及已刪除真人管理員，均在 lookup 前拒絕，revision 維持 1、磁碟不變。原 blocker 已由審查者關閉，才能進入品質／安全審查。

## 待完成

- [x] 系統身分漏洞的真正 RED／GREEN、兩版 Core 及獨立規格重審 PASS。
- [x] 規格 PASS 後獨立品質／安全審查 PASS：security_concerns=[]、logic_errors=[]；原始 verdict 見 `quality-review.json`。另實測已落盤後取消請求，確認不產生成功回應，重載後冪等重送不再次寫入。
- 納入程式提交與精確 head CI，以 Draft PR #13 的 commits／checks 為動態 gate；固定文件不替代該驗證。
- 原生 Card wire／確認介面、其餘 M5 靜音／恢復／歷史與完整實機驗收。M5 尚未完成；不合併或發行。
