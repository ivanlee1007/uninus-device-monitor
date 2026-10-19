# Task4B Q4B-1 Fresh Independent SPEC Review

**SPEC PASS — 僅限 unwired Task4B；不是品質核准、HA 接線或部署證明。**

## 冻結候選與範圍

- Repo: `C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live`
- HEAD: `345e16f6155d27f53b9e0ed027b8466703a3ad41`
- Branch: `feature/m5-operations-workflow`
- Engine SHA-256，審查前後一致：`739e3994ccc3b9b58b02f4d0e16a45baf0cee4d12e59c98247ff6d9275f0858f`
- Test SHA-256，審查前後一致：`89a9da7d7a0aad5f6775952135da4dfebd33e7c70a29274ed12e3a2bef7fece2`
- 全文讀取 engine 655 行、tests 1714 行、frozen 4B plan、Task4 contract，以及依賴 pure policy validator/source/loader。未修改 repo、舊證據、credentials、browser、HA 或設備；無 network、commit、push、merge、deploy。

## SPEC 結論

無具體未解 blocker。

- `_settle` engine:408–430 在 source→policy locks 內每輪 `_admit`、重新取 clock，expiry save 後回到下一輪再驗證。每次有 I/O 的成功輪次至少移除一 policy、無新增；entry N≤1100，因此最多 N saves + 1 次最終無 I/O clock sample，不以持續時計前進構成無限 drain。
- `_prepare` :432–449 先 fingerprint，再完整 settle，再核對 receipt retention 或新 CAS；新 target probe 在 CAS 後。新 CAS 不會使用中途 maintenance revision。
- set/clear/close :486–616 只在 verified human save 後 publish，由 `_result`→`_projection`→`_settle` 重查時計、到期和 source。已提交 human receipt、首次 closure、固定 expiry 保留；maintenance failure/rollback 回空不可用投影或 domain error，不猜測回滾。
- explicit expiry :451–455 與 internal retirement :618–641 均使用完整 settle；retirement 已持 source lock 時只取得 policy lock。retirement save 後亦 settle，不保留舊 rule mute 或改寫 Source/ack。
- final replay projection :478–484 可能新增 expiry rows 並 prune receipt；事後 retention check 拒絕 expired replay，不重新執行命令。
- async snapshot :643–655 只有 settle 完成後才提供 available projection；同步 `_snapshot` 是私有建構器，不是額外 public read API。來源不可用時無 operable cached data。取消仍採未 shield 的 plain awaited Store，不增加背景 I/O；第二輪 maintenance 的 repeated cancel 實測 provider cleanup 完成前兩鎖仍持有。
- 本輪亦覆核 strict ledger/root/nested validation、history/crosslinks、audit/pruning/caps、時鐘 high-water、deep copy、sanitized errors、current-target admission 與 source/ack 不變性。4C canonical single-owner 是未來 runtime 限制，未誤認為 4B 跨 instance/process CAS。

## 實跑結果（每個 interpreter 分開計算，不加總重疊 coverage）

| Suite | Python 3.11.15 | Python 3.14.5 |
|---|---:|---:|
| Full pure | 173 pass / 0 skip | 173 pass / 0 skip |
| Focused engine | 55 pass / 0 skip | 55 pass / 0 skip |
| Original reviewer probes（原 defect 2 + additional 6） | 8 pass / 0 skip | 8 pass / 0 skip |
| Fresh independent adversarial probes | 7 pass / 0 skip | 7 pass / 0 skip |

所有上列最終 runs failures=errors=0。Fresh probes 包括 17 次連續跨 deadline saves 的有限 drain、第二輪 expiry Source pause / unknown commit、第二輪 maintenance repeated cancellation、clear/close save 後 rollback、完整 settle 後正確新 CAS / 絕對期限、空 ledger 無 I/O 有限 sample。

原 reviewer **兩個原 defect probes**，透過 unittest loader 在自己 scratch 的舊 `64ab...` engine exact stage 重跑：兩 Python 各 2 tests / 2 assertion failures / 0 errors / 0 skips；相同 probe 對最終候選各 2 pass。從未執行舊 probe 的 `__main__`。原 quality 目錄全部 19 files 前後逐 byte SHA 相同。

## Genuine TDD provenance

- `INDEX-release.json` 六 cycles × 兩 Python × RED/GREEN = 24 原 run artifacts，逐一核對 source/test snapshot content SHA、raw log SHA、command metadata、return code、capture≤start≤finish。
- 每個 cycle RED→GREEN test bytes 完全相同；兩 interpreter snapshots 同 SHA；六個 method 的 AST 亦與最終候選測試相同，沒有修測試來製造 production GREEN。
- 所有 RED 為已進入真實 public/internal action 的 1 behavioral AssertionError，0 import/fixture errors、0 skips，非 module/callable existence scaffold。
- 另以 exact stage source/test snapshots 複製到自己的 isolated trees，六 cycles × 兩 Python × RED/GREEN **24 次獨立 targeted reruns**：每 RED 1 assertion fail、每 GREEN 1 pass，0 errors/skips。六個 production deltas 已實際逐段檢閱。
- 先前已驗證的四項 redo 歷史不重寫、不豁免、不以本輪綠燈取代；本輪驗證新增六 fix cycles。

## 審查 harness 事件（不是 candidate blocker / production RED）

1. 首次 isolated full-suite copy 漏掉 hacs.json/pyproject.toml/.github metadata，兩 Python 各 2 FileNotFoundError；補齊未改 bytes 的 metadata 後 full 173/173。原 logs 保留。
2. 新 reviewer supplementary probe 最初假設 interrupted maintenance 後 Source resume 自動解除 quarantine；契約允許 fail-closed + explicit reload，因此更正自己新增的 expectation，確認 quarantine/reload 後 drain。原 probe bytes、失敗 logs 保留，不算 genuine TDD RED。

## 證據索引

- `VERDICT.json`：機器可讀結論、全部 counts、candidate hashes、scope、harness incidents。
- `tdd-audit.json`：24 原 TDD artifacts 核對及 assertion 摘要。
- `runs.json`：focused/full 初跑、original 8 probes、24 stage reruns；每 run 子目錄保留 command.json/raw.log/result.json。
- `additional-runs.json`：completed full suites、原 defect 舊候選重現、初版 fresh probes。
- `fresh-corrected-runs.json`：fresh 7 probes 最終雙 Python 結果。
- `original-quality-before.json` / `original-quality-final.json`：19 原 files 不變性。
- `initial.json` / `final-hashes.json`：候選前後不變性。

只建立本 fresh scratch 內的副本、review probes、runner、hash manifests、原始 logs 和 verdict。未執行或宣稱 Core/Card 品質 gate；那些 regression 由 parent 處理，實際 HA Store/Auth/Registry/dispatch gate 證明仍屬未接線的 4C。
