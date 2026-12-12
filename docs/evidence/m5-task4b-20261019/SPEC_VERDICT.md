# Task4B fresh SPEC — PASS

本輪獨立審查僅關閉 provenance blocker；沿用前次已完成的完整 SPEC／行為矩陣結論，不是 quality approval，也不代表 HA filesystem／Auth／Registry／dispatch 或 live HA 證明。

## 真實證據來源與時間界線

- 以 SQLite `mode=ro` 開啟原始 `C:/Users/ivanl/.hermes/state.db`，逐欄比對 session `20261019_120856_1fea39` 的 91 筆原始 assistant tool_calls／tool replies，全部與 export 一致。不是相信 parent 衍生檔或其報告。
- 原始 JSONL SHA-256：`90615382a04431f8766c149da7ab919e03872967856925005da35c5fc3c5acc2`。
- 完整初始檔來自當時 read_file 回覆 116448（request 116447）及 116450（request 116449），各自連續 504／965 個 N| 行號。只移除行號、枚舉 LF／CRLF 與 EOF 換行；唯一符合 captured hash 的結果均為 LF＋EOF newline。
- 初始 engine SHA：`66cd7820884a683c817e3361f7c1e8d45f2ce81f70f58c01261a4cc429383b5c`；tests SHA：`05d1df53673821ee16bbe4fb0148b0346d70b9b598b50af6f731993bd4e08cd0`。AST 確認四個授權方法 body 均僅 `return None`。
- 本目錄 initial／八階段檔案是**現在從當時完整原始內容與 patch sequence 推導**，不是聲稱當時另存的 historical snapshots；所有 rerun logs 也是現在的獨立重跑。原始中間檔未保留的 artifact gap 仍如實存在，但完整當時內容＋成功 patch＋runtime hashes 已足以驗證 exact bytes，故內容 provenance blocker 已關閉。沒有豁免、倒填時間或重寫舊 TDD 敘事。

## 四輪順序與行為

| 操作 | 原始 RED request/reply | implementation request/reply | GREEN request/reply | 真正失敗原因 |
|---|---|---|---|---|
| set | 116459/116460 | 116461/116462 | 116463/116464 | Store writes 1 != 0 |
| clear | 116467/116468 | 116469/116470 | 116471/116472 | Store writes 4 != 3 |
| close | 116477/116478 | 116479/116480 | 116481/116482 | Store writes 1 != 0 |
| retire | 116485/116486 | 116487/116488 | 116489/116490 | Store writes 4 != 3 |

- 各 implementation 均在 RED reply 後、GREEN request 前；每對 RED/GREEN tests 全檔 SHA 相同。八次各一個 test，原始 returncode 依序 1→0；獨立 isolated mini-repo 八次重跑得到相同 Store assertion 與 1→0。
- set 真正呼叫 async_set_suppression（經 set_policy helper），檢查一筆 durable revision/audit、固定 expiry、精確 metadata、重播不延長、不改 source。
- clear 真正呼叫 async_clear_suppression，先建立三 scope，移除 source alert 後清除 orphan；檢查第 4 次寫入與 audit，其他 scopes byte/value 不變。
- close 真正呼叫 async_close_alert，檢查第 1 次 durable commit、literal reason、首次 metadata；第二 request 不覆蓋首次 metadata。
- retire 在 source.lock 內真正呼叫 _async_retire_rule_under_source_lock，檢查第 4 次 durable write、system audit、其他 scopes/source 不變、舊 receipt replay 不恢復 mute、重建 rule 後仍不繼承。
- 這些 RED 都不是 presence/callable assertion。更早的 presence-only RED 仍無效，本審查不替它補正。

## 重播、範圍與回歸

- 按原始 row 順序重播 12 個目標檔 patch；每個成功回覆均驗證。old_string match counts 除 116499 的 replace_all=True 為 3，其餘均為 1。未做 fuzzy repair 或改寫 behavior。
- 八階段共 16 個 source/tests SHA 全數逐一對上原始 terminal reply 中 metadata，也對上當時 runtime JSON。完整 hash 表見 manifest.json 的 stages。
- 另外重播原始格式化命令 116493、116505，使用 repository 原始 pyproject.toml（line-length=100），格式化前後 AST 相同；後續六個新 tests／event-wait patch 最終亦精確到 frozen candidate bytes。
- final engine SHA：`64ab3c7c797f7936740144c6c617709c0397482191016e2f550f848650357c3b`；tests SHA：`356cb350ec0eb108d90c1041676bc63300893e6c580b3768bd7f1023d767cb41`。實際 repo 前後內容未改。
- 只遮蔽四個授權 async 方法 body 的完整 AST 比較相等，因此 helpers／imports／signatures 及其他內容語義未改。
- 34 個原始 test cases 全保留；其中四個舊 case 僅由原始 patch 加上 event wait 的 2 秒 bound（不是原本 0.2 秒改成 2 秒），其 assertions 不變。34＋四個行為重做＋兩個已綠 supplemental coverage＝40。
- 現在的獨立 focused rerun：Python 3.11＝40/40，Python 3.14＝40/40，returncode 均 0。沒有把 supplemental 已綠 coverage 算成 RED。

## 寫入邊界與執行問題

僅本次新 scratch 目錄有寫入；實際 repo、DB、原始 evidence、parent derived artifacts 均未改，無 commit／deploy／API／Card／live HA／network／credentials／user browser 操作。依賴來自離線 uv cache。

核驗腳本早期自我校正包括：retire 的真實 baseline 是 4!=3；原始 trace 確有兩次 formatter；formatter 必須讀取原始 line-length=100；既有 event waits 是新增 timeout wrapper。均依完整原始 records 修正 verifier，沒有改被驗程式或測試，最後完整 verify.py 執行成功。修正後僅更正文內註解，未重跑覆寫已成功的 logs。

結論：**SPEC PASS；fresh SPEC 的唯一 provenance blocker 已以獨立、原始且同時期內容證據關閉。**
