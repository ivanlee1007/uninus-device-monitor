# M5 Task 4B 未接線持久政策引擎驗證

**狀態：使用者已明確選擇「重做四項」，沒有豁免。四項業務實作已逐項重新取得行為 RED→GREEN；前一候選 SPEC 已 PASS，但品質發現 Q4B-1。修後候選已通過控制端完整回歸、原始 blocker probes、fresh SPEC（含24次 exact-stage 獨立重跑）及獨立品質／安全複審；安全、邏輯與建議清單均空。精確 head CI 的權威狀態以 Draft PR #13 checks 為準；本切片未接線或部署。舊 SPEC 的歷史證據缺口不重標為通過：01、02、03、05、08 僅為存在性 scaffolding；其餘 10 組才是行為 RED，18 個首次即綠 methods 僅為 coverage。** 只新增 `operation_policy_engine.py` 與 `tests/test_operation_policy_engine.py`；既有 runtime／API／Card／CI／4A 未改，不能宣稱 HA 已提供靜音／人工結案。

## Q4B-1 修後候選（SPEC／品質安全均 PASS）

Engine SHA-256 `739e3994ccc3b9b58b02f4d0e16a45baf0cee4d12e59c98247ff6d9275f0858f`；tests `89a9da7d7a0aad5f6775952135da4dfebd33e7c70a29274ed12e3a2bef7fece2`。集中使用 `_settle()` 在每次保存後重驗時間、來源及 newly-due expiry；每次 maintenance save 至少移除一筆 policy，最多原有 N 次 save 加最後一次無 I/O 檢查（N≤1100）。不延長 TTL、不覆蓋原 human receipt、不回滾已驗證 commit；最終 maintenance 淘汰 replay receipt 時回 Conflict 而非重執行。

六輪新 assertion RED→GREEN（兩個 Python 各輪都有完整 source/tests bytes 及 raw logs）涵蓋 snapshot 跨下一筆 expiry、set 保存後時計倒退、每次保存均推進時計的有限 drain、CAS 等待全部維護、retirement 保存倒退及最終 projection 淘汰 receipt。證據 `C:/Users/ivanl/.hermes/cache/scratch/task4b-q4b1-hrqzca_e/INDEX-release.json`，不以修 fixture／lint 的失敗充當 RED。

控制端新測 Python 3.11／3.14 pure 各173、Node／required Chrome TAP 163、Core 2026.9.1／2026.10.2 各36，全部無 skip；active Ruff／format／compile／tracked-code diff／whitespace 通過。另以自有副本重跑原 reviewer 的2個 blocker＋6個 adversarial，兩 Python 各8通過，原19個證據檔 hashes 未改。控制端目錄 `C:/Users/ivanl/.hermes/cache/scratch/task4b-q4b1-parent-yf2zess_/`、`C:/Users/ivanl/.hermes/cache/scratch/task4b-q4b1-parent-probes-y4taibwb/`。Core／Card 仍只是既有功能回歸，不是新增接線證明。

最終獨立 [SPEC PASS](evidence/m5-task4b-20261019/SPEC_Q4B1_PASS.md) 與 [QUALITY／SECURITY PASS](evidence/m5-task4b-20261019/QUALITY_Q4B1_PASS.json) 均覆蓋上述精確 hashes。品質代理在兩個 Python 版本各跑 focused55／full173、原 probes8／新增對抗8，全數0 failure/error/skip；另有 seeded120操作 reference-model sequence，不加總重疊 suite。品質證據 `quality-q4b1-pass.zip`，其餘檔案與 entry hashes 見本目錄 inventories。所有舊 BLOCKED 判定／raw failures 保留，不因新版本通過改寫歷史。

## 四項重寫候選（Q4B-1 修補前；不是目前候選）

Engine SHA-256 `64ab3c7c797f7936740144c6c617709c0397482191016e2f550f848650357c3b`；tests `356cb350ec0eb108d90c1041676bc63300893e6c580b3768bd7f1023d767cb41`。四項 set／clear／close／retirement 真實 API 行為先經 Store 寫入次數 assertion RED，再實作各方法通過 GREEN。舊 34 tests 保留，新增 4 個 redo tests 與 2 個首次即綠 coverage，focused 40。證據 `C:/Users/ivanl/.hermes/cache/scratch/task4b-fresh-redo-zs6tnzab/`。

控制端新測：Python 3.11／3.14 pure 各158、required Chrome／Node TAP 163（fail/cancel/skip皆0）、Core 2026.9.1／2026.10.2 各36無 skip、active Ruff／format／compile／tracked diff／whitespace 通過。Node 必須明設指定26.7.0路徑，且明設 `--test-reporter=tap` 才能以 TAP 計數；第一次 default reporter 計數器失敗保留原log，未改寫為通過。

控制端 logs：`C:/Users/ivanl/.hermes/cache/scratch/task4b-redo-parent-6j4a8_7s/`、`C:/Users/ivanl/.hermes/cache/scratch/task4b-redo-parent-followup-yburrjg3/`。驗證前後 candidate hashes 相同。重寫完成後才作 forensic AST 比較：排除明確授權四個方法 body，整個 module AST 與歷史候選相同，證明 imports／signatures／common helpers 未變；沒有以歷史方法內容作為新實作參考。

### 中間版本來源證據補充（已獨立核驗 PASS）

原 redo runner 只存 metadata／hash／log，沒有當時的 source/tests 檔案副本；不能把這個缺口說成原本已有 snapshots。後續從唯讀 session DB 找到當時完整 `read_file` 結果與逐步 `patch` 內容，匯出原始91筆工具 request/result 紀錄。控制端由原始 read 結果還原初始四個 `return None`，再依原 patch 順序推導四次 RED／GREEN 的 bytes；全部8階段的 source/tests SHA 皆精確符合當時 runner metadata，每對 tests SHA 相同。推導檔是**現在根據同期已捕獲內容產生**，不是當時已保存的檔案，也未修改原 logs／metadata。

補充目錄：`C:/Users/ivanl/.hermes/cache/scratch/task4b-redo-contemporaneous-trace-77firi2l/`。原始 DB export SHA-256 `90615382a04431f8766c149da7ab919e03872967856925005da35c5fc3c5acc2`；derived manifest `f82ac7a52f828e7bee70f008adae1aafdbca086a64394271476ca07bd0d179c9`。獨立 reviewer 已唯讀逐欄核對91筆原始 records，獨立推導全部16個 source/tests SHA，並在 isolated mini-repo 重跑八階段，確認四對真實行為 RED→GREEN。初始／最終 AST 證實只改四個授權方法 body；兩個 Python focused 各40通過。[SPEC PASS](evidence/m5-task4b-20261019/SPEC_VERDICT.md) 已關閉此 provenance blocker；不是品質、安全或實機核准。

## 歷史候選及契約（重寫前，不代表目前工作樹）

基準 `345e16f6155d27f53b9e0ed027b8466703a3ad41`。Engine 工作樹 SHA-256 `09ecfa9b01b96de8d25d1eeac55f9936ecb494a43883058423e32537d637997c`；tests `05d1df53673821ee16bbe4fb0148b0346d70b9b598b50af6f731993bd4e08cd0`。

契約見 [4B plan](plans/2026-10-19-m5-task4b-durable-policy.md) 及 [Task 4](M5_TASK4_CONTRACT.md)。獨立 ledger exact keys：schema_version、revision、clock_floor、policies、closures、audit。使用 source→policy 鎖序、CAS、完整 fingerprint／保留 receipt、固定 expires_at、同一候選的 policy＋audit 保存後 publish。失敗／取消不猜磁碟 rollback；未知結果 quarantine 後明確 reload。

批次到期各政策產生 bounded system audit row、同次 save，持久移除後才發出 inactive projection。時計倒退檢查使用觀察 high-water 與已持久 floor；無法證明任意離線 rollback，維持可信 server UTC 前提。Rule retirement 是持有 source lock 的內部方法，尚未接入 source common writer。

## 重寫前實測邊界（新候選須全部重跑）

| Gate | 實際結果 |
|---|---|
| 新 focused suite（實作者） | 34 tests，無 skip |
| 完整 pure（控制端） | 152 tests OK，無 skip |
| Node 26.7／owned required Chrome（控制端） | 163 pass、0 fail/cancel/skip |
| Core 2026.9.1／2026.10.2（控制端） | 各 36 OK，無 skip；只是既有 wire/runtime regression |
| Active-code Ruff、compile、diff（控制端） | 通過 |

Whole-repo Ruff 有既存 62 個 immutable Task3 driver 診斷，不列為新增 policy regression，也不宣稱整個 repo lint clean。既有 tracked source/tests 的 `git diff HEAD` 為空。

## TDD 及證據界線

實作者 raw evidence：`C:/Users/ivanl/.hermes/cache/scratch/task4b-6faeaf849a1246438c52bb02cc212abc/`；控制端獨立重跑：`C:/Users/ivanl/.hermes/cache/scratch/m5-t4b-parent-jk1l0sne/`。`01` scaffold 存在性 assertion 不能當作政策行為 RED；其餘 assertion cycles 與首次即綠的補充 coverage 須按 `evidence-index-final.json` 分開核對，不以標籤加總測試數。初次 portable Chromium timeout 日誌保留；最後以實際可用 Chrome、獨立 profiles 完整通過。

Store 是 injected latest-value transport；本切片沒有證明 HA 實際 policy Store filesystem durability。真 GuardedStore／AuthManager／Registry、startup notification gate、source writer retirement、原生服務／v2 feed、Card 二次確認與完整實機驗收仍待 4C–D，不合併、部署或發行。
