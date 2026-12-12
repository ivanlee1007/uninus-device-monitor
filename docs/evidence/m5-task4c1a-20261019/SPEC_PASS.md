# Task4C1a 修正版：獨立 SPEC 審查

**SPEC PASS；沒有發現阻擋項。這不是品質／安全審查批准，也不是 runtime、mute-delivery、部署或發行批准。**

## 精確候選

- Repository: `C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live`
- adapter SHA256: `04b7f657dd7943b4383f6ad9c8a688f4a208659fad3f79f399f63a85bb1d44e4`
- framework tests SHA256: `eedfc8de73634a787956d31c380ded9b7da7e8d8d6ff7ee75b48761f4c2f41e3`
- const SHA256: `cf87a960eeb7606442f1063fb6b90b14b64a61af483cab3c21ce578ed768b38a`
- 起始／審查後三檔完全相同。const diff 僅兩個新增常數。4B engine/tests 保持凍結 SHA。

## 實際執行結果（各列分開，不作不相交總數宣稱）

| 工作 | Core2026.9.1 | Core2026.10.2 |
|---|---|---|
| 完整 native framework | 76 tests PASS / 0 skips | 76 tests PASS / 0 skips |
| 原獨立 adversarial.Extra + 全新 fresh_adversarial.Fresh | 8+8 tests PASS / 0 skips | 8+8 tests PASS / 0 skips |
| cycle01 原 RED / GREEN 快照重播 | 1 預期 business FAIL / 1 PASS | 1 預期 business FAIL / 1 PASS |
| cycle03 原 RED / GREEN 快照重播 | 1 預期 business FAIL / 1 PASS | 1 預期 business FAIL / 1 PASS |

原八個獨立 probes 透過 unittest loader 匯入執行，沒有呼叫可能改寫舊 evidence 的 __main__。原先三個真失敗案例（同內容 WriteError、SerializationError、Windows held-open rb 阻止實際 atomic replacement）全部通過；原檔 bytes 不變。Windows 原生 fault traceback 實際走 AtomicWriter → MoveFileExW → WinError5，並非模擬 filesystem。

新增八個獨立 probes：第一個 alias native failure 後排隊第二個成功且結果隔離；排隊 alias owner flip 不污染第一 owner 且 raw calls=1；取消排隊 alias 不提前還原 active observer；相等但不同物件的 payload 不算 owned attempt；兩次 native completion 不能冒充單次 receipt；既有 instance hook 在 caught／uncaught native fault 後精確恢復；不同 raw Store 的 lock／owner 不共用；重複 cancellation 等待 late unexpected native error 並恢復舊 hook、零 orphan loop diagnostics。

## SPEC 證據

- `operation_policy_store_ha.py:158-185`：同一 Store instance 的暫時 observer，且必須 task identity、payload object identity、entered=completed=1。觀察點位於真 Core `_async_handle_write_data` 捕捉吞掉錯誤之下；不是 logger capture，也沒有全域 Store monkeypatch。實際 inspect 兩個已安裝 Core pins 的 constructor/save/handler/write/executor/writer source，`storage.py` SHA 均為 `4d6b26e730eeea198196e2eb01ffc55432d9e79c06a65dca307ce664192e8025`。
- `:186-194`：native 成功後仍要求獨立 bounded physical readback equality 與 owner/stop 檢查；不是只靠相同既存資料。read-only／consumed no-write 不能成功。相同合法內容仍進真 native writer，不 blanket reject 或短路成功。
- `:49-51,85-104,141-144`：相同 raw Store aliases 共用 instance-local lock，caller cancellation drain 保持鎖到 owned I/O 結束。owner callback 保持各 wrapper 本身，非共用 owner state；hook 的 finally 還原既有 override 或刪除新 override。未提供不同 Store／跨 process CAS。
- `:197-203` 與 framework factory tests：真 Core Store version1/minor1、atomic_writes=True、private 預設 False；普通成功實際選到 native atomic writer。直接注入 real Store 仍通過。兩種 serializer mode 均被完整 framework 覆蓋。
- 其餘 frozen load/save/cancellation 要求逐段檢視，並由完整 framework 覆蓋：canonical identity、單次 binary descriptor MAX+1、strict envelope／UTF8／JSON／4B validation、corruption preflight、最後同步 owner/stop guard、獨立 candidate、未知 commit quarantine／explicit reload、source/ack bytes 不變。容量 fixture 兩 pin 均為1,868,792bytes < 8MiB；不將此例聲稱為任意輸入絕對上限。

## TDD／來源稽核

`audit_independent.py` 為本次新寫、未匯入實作者 audit 來替代驗證：

- 41 原始 snapshots 的 source/test/const 及 raw log SHA 全部符合原 tdd-index。
- 30 個 correction evidence runs 的完整三檔 bytes／metadata／raw log hashes、before/result 一致性、時間順序通過。
- 修正的兩個真正 RED→GREEN cycles 在兩 pins 各自 test bytes 相同、RED end < GREEN start；獨立重播共四個 RED／四個 GREEN。cycle01 RED 確為 `StorageError not raised`；cycle03 RED 確為第二合法 alias 誤被拒絕；不是 import／fixture／lint failure。
- 原31個 test methods 的 AST source segments 完整保留；新增9個，另外7個本來已綠，僅列 coverage，不冒稱 RED。
- 比對 correction 前受保護清單，只有 adapter/test 兩檔改動，585 檔相同。4B 兩個 SHA 完全符合指定值。

## 範圍與遇到的問題

所有新增檔、測試資料、TMPDIR/TEMP/TMP、輸出及快取路徑均在本次新 scratch。uv 使用 offline 已安裝依賴 cache；沒有網路、live HA、browser、credentials、devices，也沒有修改 repo、舊 evidence、installed Core、commit/push/merge/deploy。

獨立 replay bootstrap 先匯入 integration 才匯入 Core，產生已記錄的 voluptuous/probatio import-order RuntimeWarning；兩個 RED 均仍達到指定 business assertion，兩個 GREEN 均正常通過，沒有當成 RED 或藏掉警告。正式完整 framework／新 adversarial 執行沒有該 bootstrap 警告。native fault 日誌為刻意測試輸出，不表示 suite 失敗。

未重跑 pure Python／Node／Ruff：依父代理分工由父代理獨立執行；本結果只批准此候選 Task4C1a 的 SPEC，不替其他 gate 背書。

## 新 evidence

`C:/Users/ivanl/.hermes/cache/scratch/spec4c1a-fresh-msp38bg6/`

含 `run_review.py`、`fresh_adversarial.py`、`replay.py`、`audit_independent.py`、`initial.json`、`audit.json`、`const.diff`，以及每 run 的完整三檔 snapshots、before/result metadata、raw.log；重播另含實際 historical candidate 複本。Repository 與既有 evidence 無修改。
