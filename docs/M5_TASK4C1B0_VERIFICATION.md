# M5 Task4C1b0 驗證：legacy source／ack I/O 排空

**最新狀態：GuardedStore與政策Store的STOP／registration cleanup修正已通過控制端完整聯合回歸及fresh JOINT SPEC→獨立品質安全雙審。最終Guarded source9401fa…／27-test檔3362ca…及完整四檔hash、115／173／163矩陣見 [聯合驗證](M5_STORE_STOP_JOINT_VERIFICATION.md)。提交後精確head CI以PR#13 checks為準；尚未接入policy runtime或部署。以下94／100-test候選與先前PASS／FAIL皆為原始歷史，不改寫。**

## 範圍與凍結候選

基準 HEAD `e091aa85b326676dd6430bd7344f431072438851`。只改既有 `GuardedStore`，新增18個 native tests：

| 檔案 | 工作樹 SHA-256 |
|---|---|
| `custom_components/uninus_device_monitor/alerting_ha.py` | `499fe898f4773ccb0264666a5ce829b74ca4bbb1b173b26ee9bd21140470c063` |
| `tests/ha_framework/test_guarded_store_lifecycle.py` | `3947f06b7193051382fafd91430f2956fa8e593fc2997fae4a62e8da8bd3c864` |

上表為Q1失敗候選，原始bytes已封存。中間修後source SHA `49bfb0b20acf33f567e666f1f58fbf4eb5a751396e07b1cd2dc03fe583367357`，lifecycle tests SHA `3fe2baa61e6cf63029e34889240efd441b0b781de7419d2aca674a62708831fd`：使用公開HA task API、明確 eager_start=False；新增6項native STOP／firstexecutor／ack／legacyfake測試，原18方法不變。實作方兩pins100／原quality probes5、自測pure173／Chrome163全綠，尚非獨立批准；完整證據於 `m5-q1-fix-dds9wrmy/REPORT.md`。

控制端後續新 scratch `guarded-q1-parent-fixed-hmckbsre` 已獨立跑兩pins的 Guarded24、原品質4＋原STOP1，各組0 skip，修前原STOP assertion現在通過；兩檔hash前後不變。新增24組無shutdown-warning；原5-probe runner的STOP cleanup仍有既有SDK final-write task-running warning，完整保留，不冒稱所有輸出無警告。此為限定Guarded候選的focused驗證，不是政策Store修正後的joint完整矩陣或雙審。實作／focused logs與snapshots已封存於 `q1-correction-selfcheck.zip`、`q1-corrected-parent-focused.zip`，entry hashes見 `q1-correction-inventory.json`。

`AlertRuntime` 至檔尾與 GuardedStore 前方原始內容不變；25個原有測試檔不變。Approved4C1a policy Store／tests、4A／4B、source／ack domains、setup／unload、Card、CI、schema、services 未修改。既有非 terminal identical-write swallowed-error 語義不是此切片的修復範圍。

## 行為

以下是原實作的已測邊界，不是完整真 STOP 保證。獨立品質發現 `_async_own` 的 raw `asyncio.create_task` 不在 `hass._tasks`；兩個 SDK 都會把該 child 的 executor futures 分入 background。真正 `hass.async_stop(force=True)` Stage2 會取消這些 futures，導致 physical atomic writer 尚未完成就釋放 source lock、清空 operation tracking，並跳過 readback。這不是 process／event-loop destruction 或 shutdown timeout；原 baseline 相同 probe 可通過。

控制端新路徑 `m5-4c1b0-q1-parent-red-givped6a` 在 Core2026.9.1／2026.10.2 都重現 `caller escaped active physical I/O during actual Core STOP`。原品質 [FAIL verdict](evidence/m5-task4c1b0-20261019/QUALITY_INITIAL_FAIL.json)、probe／baseline control／logs及兩檔凍結 bytes 均已封存，見 `q1-failure-inventory.json`。先修正 framework-aware task ownership、補完整 native STOP tests，再 fresh SPEC→quality；不削弱原契約或把問題推給未完成 lifecycle。

- 完整 load/save transaction 在第一次 yield 前有明確 task ownership，涵蓋 preflight、native executor、後置 diagnostics／readback。重複取消不取消 child；實際結束並取回 final exception 後，才傳回第一次 caller CancelledError。保留原 mutation cancellation quarantine。
- `GuardedStore.async_drain()` 只排空呼叫本體開始時已擷取 operations；等待中反覆取消仍等實際 settlement。它**不關閉 admission，也不等待後來的新操作**。
- diagnostics await 後、native save 前同步重查真 CoreState `stopping/final_write/stopped`：零 raw calls／staged data／final-write listener；既存相同 bytes 亦不能偽裝成功。後續 native FINAL_WRITE 不可為這次拒絕寫入；已進入 native executor 才 STOP 的寫入保持 owned 並排空。
- 保留原 order／result／error identity／corruption evidence。Windows Core corrupt rename 可能因原生 pathname 保留原檔；測試接受實際原檔或 residue 的 byte-exact 結果，不修補 SDK 路徑或冒稱 rename 成功。

## TDD 與實作證據（獨立 SPEC 已核驗）

原根目錄 `C:/Users/ivanl/.hermes/cache/scratch/m5-4c1b0-impl`，含 `REPORT.zh-TW.md`、`TDD-INDEX.json`、`TDD-INDEX.zh-TW.md`、32 runs 的完整 pre-execution source/test snapshots、commands／time／hash／raw logs。四條 genuine business cycles：06→07 source save、10→11 corrected-contract load、12→13 scaffolded drain、14→15 terminal refusal。

保留01–05 cache/bootstrap failures（不是RED）；08／09新增 load test 的錯誤 legacy reload availability 預期，以10／11完整重做，不改原 domain engine；18／20新增 corruption coverage 的平台 log 預期錯誤均保留。其餘立即通過的新 tests 是 supplementary coverage，不冒稱 RED。既有 source engine reload cancellation availability 契約未改寫。

## 控制端獨立實跑

新證據目錄 `C:/Users/ivanl/.hermes/cache/scratch/m5-4c1b0-parent-verify-ar9jksrb`（`results.json`、`static.json`、每列 raw logs），不是沿用實作方輸出。

| Gate | 實跑結果 |
|---|---|
| Pure Python3.11／3.14 | 各173 PASS，0 skips |
| Native Core2026.9.1／2026.10.2 | 各94 PASS，0 skips（原76＋新18） |
| Node26.7＋required owned headless Chrome | 163 PASS，0 fail/cancel/skip |
| Active Ruff `custom_components tests`、owned format、diffcheck | PASS |
| 兩個候選 AST／compile、危險呼叫掃描、原25test檔及變更區域核對 | PASS；沒有把靜態掃描當安全批准 |

各列有重疊，不相加作 distinct total。全庫仍有62個既存 immutable Task3 evidence Ruff diagnostics，不宣稱 global clean。新 native cases 捕捉 event-loop handler，要求沒有 orphan／late-child 診斷；預期注入的 provider errors 原樣保留。

## 審查與未完成界線

獨立 [SPEC PASS](evidence/m5-task4c1b0-20261019/SPEC_PASS.md)：兩個 pin 各94 framework／各3新增對抗測試，全部0 skip；四條 RED→GREEN 的完整 snapshots 均在兩 pin 原樣重播，驗證1280次 snapshot SHA，review前後1370個舊證據檔不變。額外探測混合成功／晚發失敗 drain、body-invocation capture、commit後 readback 阻塞與 source／ack雙鎖、第一次空取消訊息、diagnostics切換terminal state，未有 orphan／late-child diagnostics。08／09契約修正及18／20 corruption harness錯誤均獨立核查，沒有冒充 RED。品質／安全已在 SPEC PASS 後另派；本頁不提前批准該 gate。

原始32 runs／完整40檔 snapshots、logs、索引與 runner、控制端回歸、兩份 discovery及獨立SPEC已byte-exact封存於 `docs/evidence/m5-task4c1b0-20261019/`。`archive-inventory.json`逐entry記SHA；所有ZIP均讀回核對。未封存可重建SDK/cache/browser/temp複本，native retained corruption實體證據另保留；沒有刪改原始失敗或舊證據。

這是 canonical runtime 接線前的 corrective prerequisite，**未接新 drain 至 runtime teardown**，不提供 single-owner／epoch／跨process CAS／admission closure。完整 lifecycle＋首次tick前政策載入＋Registry三態＋真正無yield dispatch gate＋共同 rule writer retirement仍未完成；v2服務／Card／recovery／歷史匯出與指定.223實機驗收亦未完成。PR#13保持 Draft、Issue#6 open，未合併、部署或發行。
