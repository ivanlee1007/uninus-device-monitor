# Independent SPEC／目標對齊審查

## 結論
**SPEC PASS — APPROVED BY COMPOSITION（整份修正後候選，非僅 delta）**。
未發現阻擋三個既定產品目標的偏差。此結論限 SPEC，不代替另一個 context 的 quality/security、新 exact-head CI、修補部署或完整 Live gate；未授權任何 publication。

## Hash-bound 審查主體
- Repository: `C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live`
- HEAD: `d6254597ee904567d8cb25d6472d253e7360baf0`
- Freeze: `C:/Users/ivanl/.hermes/cache/scratch/selected-goal-alignment-79s6nvv6/candidate.json`
- Freeze SHA-256: `64a2e94109d19ec2f7914237d682040fd19acac0146b92aab9aba2ec820e033e`
- 712 tracked 全數前後符合 freeze；705 對 HEAD 未變，恰好 7 modified tracked（Card + browser test + 5 docs），無 untracked。
- Card: `b6aaa84504b6adbc9f5487a73203685bf73984dfcc2d98ea058c8aa15461fb8b`
- Browser test: `96799999296a6be196098cbca1a6a7309a95332c918b0c62881c0194c05e550b`

## 審查發現／目標對齊
1. **預設空白、明確保存 Entity、共用 source CAS：保持。** Production delta 僅 monitoring handler 安裝與 renderer 的 modal reconciliation；沒有修改 backend、身份鍵、scope、schema、GuardedStore 或 CAS save。獨立瀏覽器 probe 在讀取 revision 更新為19後仍送原草稿 expected_revision=0，精確兩個 identity keys／catalog_id；conflict 不偷偷 rebase／retry。
2. **管理者明確探索完整來源，再批次細修：保持並修復可用性。** 保留 complete／authority／非 inflight 閘；持續連接 modal、search、source、list，局部同步 rows／checkbox／counts／buttons／error，新增 row 一次綁定原生 change。來源讀 draft snapshot，不以 domain、名稱或 device union 選入。獨立四 Entity probe 故意放入名稱含 MQTT、實際 zha 的 Entity，確認 mqtt 搜尋批次只選 a/b，再來源切換單選 c、移除 b，得到 a/c。future expansion 的 backend 語義未變。
3. **預設 PN 或 registered HA service、靜態 data/target、opt-in／trusted current owner：保持。** 相關 backend 與 rule editor 未變；原 browser test 的每一既有行（含斷言）程序化證明為新檔 subsequence，沒有刪減。現有 native-service form focus／Save／Cancel／no call_service assertions 新跑通過。獨立 late save 回覆發生在 identity／admin 喪失後，不恢復 monitoring draft/modal/private metadata；stale input 不復活內容，沒有 service dispatch。
4. **Cancel、鍵盤、錯誤與空清單：符合。** 獨立 CDP 逐字輸入 Alpha（每字 trusted input、零 blur、同 node/modal、caret連續），中途 background refresh；選取範圍替換為 AZa 後 caret=2、0 rows；conflict/error add/remove 使用 escaped text，Cancel後 stale事件無復活。既有 Escape、Tab、rule-editor、geometry gates 亦通過。
5. **文件只修正現況與優先順序，無 scope creep。** 逐份讀取5個 diff及 current goals：保留三項原目標、Ack／固定3600秒暫停清除／最近5筆；沒有重啟人工結案、自訂TTL、設備incident scope、進階history/export或M6。新目標／新計畫優先於舊全站inventory、PN-only與原型計畫；明列 d625 隔離部署完成但修補未部署、剩餘 Helper/service/owner/cleanup Live 未完成、Draft未release、舊CI不批准新bytes。歷史文件與 immutable archives 未被重寫。

## Composition 依據
- 前次整份75檔 SPEC: `C:/Users/ivanl/.hermes/cache/scratch/spec-q3q4-independent-kjqnq6x3/verdict.json`；原 candidate SHA `e1fa50eee0ba0420dfac3814fd8325856a809b68097276850a9ea53b6f182e0a`。
- 前次完整 quality: `C:/Users/ivanl/.hermes/cache/scratch/whole75-quality-completed-xumy4zfu/verdict.json`，只重用歷史未變部分，不據此批准新 JS。
- 驗證 canonical-proof.zip inventory 22 members 的每一hash；canonical-map的75個 reviewed_raw hashes 全對上原受審manifest；對 HEAD canonical blobs 比較，唯一差異為既有獨立審查通過的 CI TMPDIR fix。其 verdict workflow hash亦重新核對。避免把CRLF→LF當新backend改動。
- HEAD→目前候選完整 inventory 已核實，所有 backend、Auth、dispatch、Store、Python tests、原生 bridge／HTML fixture未變，僅上述bounded 7檔。讀 production完整受影響 methods及render路徑、test全文，而非依實作者GREEN摘要。
- 重用未重新執行：原生完整每Core212、pure Python3.11／3.14各179；archive原始command/result/raw log與計數、rc=0已核對。不把這些列入本輪新跑數。

## 本輪真正新執行
- Node20 contracts：**192/192 PASS**，0 fail/cancel/skip。
- Required Chrome（scope browser＋geometry）：**5/5 PASS**，0 fail/cancel/skip，capture環境變數unset且TMP均owned。
- **獨立 scratch CDP probe：2/2 viewport scenarios PASS**（430、1920；每個5組檢查，總10組，不當作10個test-runner cases）。與作者單一Entity probe不同，使用4個Entity、交錯來源／重複filter／native selected-range replacement／CAS conflict／late Save after authority loss。
- Card與test syntax、git diff --check：各rc=0。
- 本輪新增 probe SHA: `dc95d54e187d196a8a1f214981389cf6f1a3448471a6242a6b7946b3a7e40575`。
- Probe results SHA: `a68ca741e99d024d75bdebe5bcf9553654f6120ed99348402f0cdbe57c8c765d`。

## 核對但未重跑的修補 gates
逐一讀before/result/raw log、重算result/log hash、核對每組6個snapshot與目前檔hash：contracts-final192；browser-final-2與browser-final-unset各5；native Core2026.9.1與2026.10.2各23。它們符合freeze內gate receipts，不冒充本context新執行。雙Core23實測是受影響 shipped Card/native wire，不是完整212重跑。

## 原始FAIL與限制
- baseline最終test replay兩個width在第一個trusted字元均發生native blur；snapshot hash核對、source normalized與HEAD相同、test與最終GREEN同hash。這證明DOM斷線／焦點連續性缺陷，不把standalone會自行refocus的結果說成完整HA shell永久失焦重現。
- 實機counterexample及非admin/scope proof已讀，未觸碰live。最終修補仍需授權後native HA shell重驗，不宣稱Live gate通過。
- 本獨立probe第一次失敗是自有fixture expectation錯誤：搜尋首字A也匹配Beta，應3列而非2；保留 `probe-initial.cjs`、`probe-initial-harness-failure.json`。只改scratch expectation後全通過，未改production。
- Archive驗證第一次假設raw log最後必為OK，實際native log在unittest OK後另輸出wire capture；改為驗證獨立OK行＋rc0＋result passed，不改或濾除原log。
- 沒有repo/code/live/publication寫入；只在本審查owned scratch建立probe／receipt／report。

## Artifacts
Root: `C:/Users/ivanl/.hermes/cache/scratch/spec-focus-independent-f4qaelsl/`
- `checkpoint.json`（昂貴命令前freeze核對）
- `verification.json`、`supplement.json`（完整inventory／composition／gate receipts／hashes）
- `probe.cjs`、`probe-results.json`、`chrome-430.log`、`chrome-1920.log`
- `fresh-contracts/raw.log`、`fresh-contracts/result.json`
- `fresh-browser/raw.log`、`fresh-browser/result.json`
- `REPORT.md`、`verdict.json`

下一個gate：另一個獨立context針對相同freeze做quality/security；之後由parent處理exact-head CI與授權範圍內Live修補驗收／清理，不重做未變基礎。
