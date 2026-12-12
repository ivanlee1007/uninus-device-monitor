# M5 Task4C1a Policy Store Verification

**最新狀態：確認的真 STOP Stage2 缺陷已修正，並通過控制端完整聯合回歸及 fresh JOINT SPEC→獨立品質安全雙審。最終四檔hash、115／173／163矩陣及證據見 [聯合驗證](M5_STORE_STOP_JOINT_VERIFICATION.md)。本頁舊批准、重開反例與中間自測均為歷史；提交後精確head CI以PR#13 checks為準，不使用舊e091 checks批准新bytes。仍未接線／部署。**

新缺陷證據：[production-factory調查](evidence/m5-policy-store-stop-20261019/DISCOVERY_CONFIRMED.md)。控制端另於 `policy-stop-parent-red-xb43990o` 原樣重跑兩 pins，每 pin五個 lifetime violations 均重現：實體executor未完時 caller已取消、source／policy／alias鎖釋放，寫入 observer也過早還原，postwrite readback未執行。Engine quarantine不足以修復提前解鎖。修正範圍／雙審門檻見 [STOP correction plan](plans/2026-10-19-m5-policy-store-native-stop-correction.md)。

以下04b7…候選與PASS報告為原始歷史，保留原文／bytes，不替代對新反例及新候選的批准。早期切片只新增policy adapter／tests及兩個常數，並沒有接線；後續GuardedStore的獨立修正亦不豁免政策Store本身的缺陷。

中間歷史記錄（當時尚未聯合獨立審查，現由上方最新狀態取代）：Store SHA `42c76c590558b0325f43c8f3535c62eed76e38d49798f794c3c25af92b03f39c`；新增獨立 `test_policy_store_native_stop.py` SHA `2df265f47774fb52b8492aa5686cc36389efa656b5e89f5dc73d76264991d26b`，12項native cases，原40項整檔不變。使用公開task API＋eager_start=False，並於建立失敗時關閉未啟動coroutine；兩pins112／pure173／Node163案例為實作方結果。另有GuardedStore建立失敗cleanup小修待完成後，才凍結joint矩陣與fresh雙審。

**數字釐清：163是測試案例數，不是Chrome版本要求。** 實作方 `m5-policy-stop-fix-1w55gzvz/REPORT.md` 把Chrome163當版本gate為誤讀；原報告保留不改寫，沒有此新增門檻，也不需升級瀏覽器。要求仍是指定現有Chrome的自有headless測試、163 distinct TAP cases與0 fail/cancel/skip。

## 歷史修後候選（當時雙審 PASS，現因新STOP反例重開）

- Adapter SHA-256 `04b7f657dd7943b4383f6ad9c8a688f4a208659fad3f79f399f63a85bb1d44e4`。
- Tests SHA-256 `eedfc8de73634a787956d31c380ded9b7da7e8d8d6ff7ee75b48761f4c2f41e3`；const hash 未變。
- 同一 Store instance／task／payload 的原生寫入完成觀察，加上獨立磁碟 readback 同時成立才成功；合法相同內容仍走原生寫入，失敗不因舊 bytes 相同而成功。Observer 在 drain／finally 後還原，同 raw Store 的 adapter aliases 共用 instance-local lock，不冒稱跨 Store／process CAS。
- 修補 evidence：`C:/Users/ivanl/.hermes/cache/scratch/task4c1a-correction-6w1khvl2/REPORT.md`。兩輪 genuine RED→GREEN（兩 pins）：同內容原生 WriteError 沒有轉為 StorageError、alias 併發第二個合法寫入被錯誤拒絕；其餘七項已綠補強僅算 coverage。原31個 test method 原文與歷史41份 snapshots／logs 保留。
- 控制端 Python3.11／3.14 pure 各173、Core2026.9.1／2026.10.2 各76、Node／required Chrome163，全部0 skip；active Ruff／format／compile／whitespace 通過。驗證前後三檔 hashes 相同。Logs：`C:/Users/ivanl/.hermes/cache/scratch/task4c1a-corrected-parent-iirf9i01/`。

獨立 [fresh SPEC PASS](evidence/m5-task4c1a-20261019/SPEC_PASS.md)：兩 Core pins framework各76、原8＋新8 adversarial各16，0 skip；三個同內容寫入 fault blockers 實際關閉。兩輪修正的四個 business RED／四個 GREEN 已獨立重播，41原 phases／30 correction runs／31原 test methods／585 protected files 均核驗。不是品質、安全或 runtime 接線批准。

原始完整三檔 snapshots／logs 已 byte-exact 封存於 `docs/evidence/m5-task4c1a-20261019/`；`initial-tdd-41-phases.zip` 明確包含全部41個原始 phase，其他 archives／entry hashes 見 `archive-inventory.json`。可由基準 Git commit 重建的 checkout 複本與 caches 明確排除；不是刪改原始證據。

獨立品質／安全 [PASS](evidence/m5-task4c1a-20261019/QUALITY_PASS.md)：兩個 native Core 完整framework各76／新增對抗各8，全數0 skip。非阻擋建議：receipt observer 使用 Core 私有 `_async_write_data` 順序；變更支援版本時必須保留真 native compatibility tests 並重新審查，不能把兩個已測版本推廣成任意新版保證。

CI 的 framework step 顯式建立 `${{ runner.temp }}/uninus-device-monitor-tests`，並同步設定 TMPDIR／TEMP／TMP，配合新測試的 owned temporary-root 契約；沒有修改受審三檔來迴避環境差異。Adapter／tests 的 Git blob 與受審 bytes 完全相同；const.py 遵循既有 Git text 規則，僅 CRLF→LF，工作樹 SHA `cf87a960…`、Git blob SHA `6c7a135dac2c4ea7b04166d81217cf23d54aeee192d1446950176cd87d6f7619`，AST 完全相同，詳見 `source-normalization.json`，未偷換受審 hash 或擴大 production whitespace 例外。候選批准只限 Store，不代表 lifecycle／Auth／Registry／通知 gate／mute delivery。

## 初版候選（SPEC BLOCKED，保留歷史，不代表目前程式）

基準 `ba366a96426f39d6b6eb3ddcb8a165985766ef10`。

- `operation_policy_store_ha.py` SHA-256 `1571fc3cf984b4877fd685714d3c08f0ac933a95eb670031b5ff972dd01cdfff`。
- `tests/ha_framework/test_operation_policy_store.py` SHA-256 `40b267d0cd6e32c7848b550b8cb66dafb5805ea1343829fc11e4bb16acf57702`。
- `const.py` SHA-256 `cf87a960eeb7606442f1063fb6b90b14b64a61af483cab3c21ce578ed768b38a`。

契約見 [4C plan](plans/2026-10-19-m5-task4c-runtime.md)。Factory 使用原生 Store version1／minor1／atomic_writes=True／private=False，key 固定 `uninus_device_monitor.operation_policies`，單檔上限8MiB。讀取僅解析 bounded descriptor 捕獲的 bytes，不再呼叫 Core cached load。保存後由實體磁碟 envelope 驗證候選，不以 async_save 返回 None 冒充落盤。

停止／final-write／owner 失效在 raw save 前同步拒絕；取消時排空真正 executor／readback 後才傳回 cancellation，既有 domain engine 負責 quarantine／明確 reload。不是 speculative rollback，也不提供跨 process CAS。單一 canonical owner 的 setup／unload／reload 接線仍待後續。

## 實測矩陣

| Gate | 控制端實際結果 |
|---|---|
| Python3.11／3.14 full pure | 各173通過，0 skip |
| Core2026.9.1／2026.10.2 full framework | 各67通過，0 skip；含新31項 Store tests |
| Node26.7／required owned Chrome | 163 pass，0 fail/cancel/skip |
| Active Ruff／三檔 format／compile／whitespace | 通過 |

控制端 evidence：`C:/Users/ivanl/.hermes/cache/scratch/task4c1a-parent-c1mk3xlw/`；驗證前後三檔 hashes 相同。完整 pure 的容量測試約100–132秒，不把較早短 timeout 當作通過或程式缺陷。

## TDD 與實體儲存證據

原始限流前 valid-envelope load RED 保留：`C:/Users/ivanl/.hermes/cache/scratch/task4c1a-bwy4ewho/20261019T063649825640Z-01-load-RED/`。這是真正呼叫 async_load 後回傳 None 的 assertion failure，不是 import／方法不存在。

實作者完整證據 `C:/Users/ivanl/.hermes/cache/scratch/task4c1a-final-tjpp2w_h/`：18 RED、18 GREEN、5 already-green coverage，完整三檔 bytes／命令／hash／時間／raw logs。實作者在隔離 checkout 逐階段重播41/41，不能取代獨立 SPEC／quality review。

真 Core fixtures 涵蓋 atomic replacement／Windows MoveFileExW 失敗、Core swallowed write/serialization error、反覆取消排空與鎖保持、保存後 readback failure 的未知提交、reload receipt replay 不重寫／不延長。容量邊界 fixture 實際 Core 編碼1,868,792 bytes；不把單一 fixture 宣稱為任意外部檔案的絕對最大尺寸。實際 factory constructor 沒有以測試專用 private=True 取代。

Whole-repo Ruff 的62項既存診斷僅在 immutable Task3 evidence drivers；未修改，也未宣稱全 repo clean。

## 未完成範圍

本切片沒有 import 至 production setup，沒有單一 owner lifecycle、startup default-deny／實際 policy decision、rule writer retirement、Registry resolver、v2/native service 或 Card 操作。這些仍依4C1b／4C2／4C3／4D順序完成；PR#13保持Draft、Issue#6保持open，不合併、部署或發行。
