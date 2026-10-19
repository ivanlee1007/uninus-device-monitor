# M5 Store STOP 修正：聯合凍結候選與驗證

**提交前gate快照：控制端獨立完整聯合回歸及fresh JOINT SPEC→另位獨立品質安全雙審均PASS。提交後精確head CI以PR#13 checks為準，不以舊e091 checks替代。尚未接線／部署；這不是完整M5批准。**

基準HEAD `e091aa85b326676dd6430bd7344f431072438851`。舊4C1a批准已因實證STOP反例重開；早期PASS／FAIL及所有故障紀錄原樣保留，不被本頁改寫。

## 最終凍結四檔（raw SHA-256）

| 檔案 | SHA-256 |
|---|---|
| `custom_components/uninus_device_monitor/alerting_ha.py` | `9401fa5f8b1720ee63e5c0d99ebcee201a9ffee0ef5870e0502d71677e9dd205` |
| `tests/ha_framework/test_guarded_store_lifecycle.py` | `3362caa4380944c67233df45c3f43e0e12e793332c17f6081193eb8dbe2ca0c5` |
| `custom_components/uninus_device_monitor/operation_policy_store_ha.py` | `42c76c590558b0325f43c8f3535c62eed76e38d49798f794c3c25af92b03f39c` |
| `tests/ha_framework/test_policy_store_native_stop.py` | `2df265f47774fb52b8492aa5686cc36389efa656b5e89f5dc73d76264991d26b` |

原25個tracked test檔不變；政策Store原40 methods整檔raw SHA仍 `eedfc8de73634a787956d31c380ded9b7da7e8d8d6ff7ee75b48761f4c2f41e3`；4B引擎raw SHA仍 `739e3994ccc3b9b58b02f4d0e16a45baf0cee4d12e59c98247ff6d9275f0858f`。GuardedStore前綴及AlertRuntime起至EOF與HEAD經合法EOL比較完全相同。沒有改setup／unload、source／ack domain、Card、CI、const、schema或services。

## 修正界線

- Legacy source／ack完整transaction ownership、captured drain及terminal-state原生前置拒寫。
- 兩個Store都以公開HA task API＋明確eager_start=False，在首次executor前完成framework登記；避免raw asyncio child的executor被Core Stage2當background取消。
- 建立task失敗時關閉未啟動coroutine、原樣傳遞錯誤，實際Native API拒絕不降級成untracked fallback；保留明確legacy fake的原有fallback。
- 政策Store既有native exact-attempt observer／實體readback／alias共享mutex、bounded strict reader、同內容失敗拒絕、unknown-commit及quarantine語義保留。
- Stage2實證不推廣為所有後續shutdown stage、任意timeout、loop/process destruction或斷電安全。原STOP probe cleanup的SDK task-running warning保留；不宣稱所有輸出無警告。

## 429後接續與失敗證據

最後cleanup代理在寫完修正、兩pin RED→GREEN及多項回歸後才429，沒有重做或丟棄。原始根目錄 `guard-cleanup-final-20261019`，runner `guard_cleanup_runner.py`；source/test snapshots、run.json、raw.log皆保留。新增3個registration-error variant方法，原24方法保留。

該runner未設定NODE，而且outer程式沒有回傳child exit；其兩個full115 runs實際各5項Card bridge FAIL，不能因tool exit0冒充PASS。控制端讀回raw logs後，以指定Node26.7及同一凍結程式重跑，沒有改程式／測試來消除失敗，所有115項通過；原nodeless FAIL仍保留供SPEC查核。這不是新的business RED。

## 控制端獨立聯合回歸

新根目錄：`C:/Users/ivanl/.hermes/cache/scratch/m5-joint-stop-parent-cjq9r10n/`，完整commands/results.json/static.json及每列raw logs。

| Gate | 實際結果 |
|---|---|
| Core2026.9.1 | 115 PASS，0 skip |
| Core2026.10.2 | 115 PASS，0 skip |
| PurePython3.11 | 173 PASS，0 skip |
| PurePython3.14 | 173 PASS，0 skip |
| 指定Node26.7＋requiredowned headless Chrome | 163 TAP cases PASS，0 fail/cancel/skip |
| ActiveRuff、四檔format、AST/compile、diffcheck | PASS |
| 原25tests、原policy40／4B、允許區域、不安全AST呼叫掃描 | PASS，未當成安全批准 |

驗證前後四檔工作樹hash不變。提交索引時發現既有Git filter只將GuardedStore由CRLF轉成LF：reviewed raw `9401fa…`完整保留，canonical index SHA為 `15978f451f2ff352bcbf8dea3527cdbca36834e7156228994e7515dbbfce21c6`，整份AST完全相同；其餘三檔與所有evidence逐byte相同。這不是替換原批准hash或擴大production whitespace豁免；精確mapping及首次byte-exact assertion失敗原因見 `evidence/m5-task4c1b0-20261019/publication-normalization.json`。控制端另將精確canonical index blobs（不是CRLF checkout）匯入全新隔離tree，兩個Core pins各115／0 skip再通過，原始logs見 `evidence/m5-task4c1b0-20261019/canonical-index-native.zip`。提交／remote仍須對照canonical Git blob驗證。**163是案例數，不是Chrome版本門檻**；不需要升級Chrome。各列有重疊，不相加為不同案例總數。全repo62個舊immutable Task3 Ruff diagnostics仍為既存範圍，不宣稱global clean。

## Fresh JOINT SPEC：PASS

Reviewer報告 `m5-joint-spec-independent-i01i0hne/REPORT.zh-TW.md`，已封存於 `docs/evidence/m5-task4c1b0-20261019/joint-spec-pass.zip`。控制端逐entry重算852筆reviewer SHA，ZIP讀回一致；再從原24-method snapshot與最終27-method檔逐method比較AST，原24項全保留。四檔raw SHA仍與本頁相同。

Reviewer獨立執行兩pins各native115／原quality4＋actual STOP1／原policy5 scenarios，以及registration新增12 error-operation combinations；四條修正鏈各在兩pins重播，8對RED→GREEN、16 processes、24 test executions，0 skips。舊guarded manifest204及policy manifest1305 entries全部重算符合。各組可能重疊，不能相加成distinct案例總數。

歷史policy registration RED當時只保留2026.10.2；本reviewer以同份snapshot bytes在2026.9.1另行重現，不偽稱當時雙pin執行。reviewer自身CoreState字串比較初錯與舊RED WinError32 cleanup輸出原樣保留。完整spec與provenance不等於quality批准。

## 後續revision gates

Fresh joint SPEC與另位獨立quality/security（`deleg_7eae2000`）均PASS，security／logic／suggestions皆空。控制端已實際執行其artifact verifier、重算79筆manifest與四檔hash，封存ZIP逐entry讀回核對。原報告、verdict、probes及完整commands/logs見 `docs/evidence/m5-task4c1b0-20261019/joint-quality-pass.zip`／`JOINT_QUALITY_REPORT.md`。

品質reviewer獨立兩pins各native115、原quality4＋actualSTOP1、新對抗5 methods及原policy5 scenarios，0 skips；新增涵蓋coalesced loads＋兩caller／兩drain取消、late readback error＋三drains、body開始才capture、兩adapter creation error、queued alias取消＋晚發readback quarantine。安全檢查含實際新增文字及16個證據ZIP的所有member名稱／可解碼文字；92個pattern matches均為與原tracked Card test完全相同的synthetic secret-rejection fixture，沒有輸出憑證。沒有把pattern silence當批准。

控制端可提交並推送此工程切片，再驗證新精確headCI；CI通過前不宣告publication gate完成。不擴充成全shutdown stages／process destruction保證，也不宣稱Windows本機執行等於Linux CI已跑。

這不完成canonical owner／lifecycle／bootstrap readiness／Registry三態／真正policy gate／共同rule retirement／v2服務／Card／recovery／歷史匯出／指定.223 live驗收。不合併、部署或發行，PR13仍Draft、Issue6仍open。
