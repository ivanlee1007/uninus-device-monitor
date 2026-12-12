# Task4C1b0 獨立 SPEC review — PASS

**結論：SPEC PASS，無阻擋項。這不是品質核准；品質 review 應在本報告之後獨立執行。**

報告絕對路徑：`C:/Users/ivanl/.hermes/cache/scratch/m5-spec-review-hby6a9cm/REPORT.zh-TW.md`

## 已審候選與範圍

- Repo：`C:/Users/ivanl/.hermes/cache/scratch/device-monitor-m4-live`
- baseline HEAD：`e091aa85b326676dd6430bd7344f431072438851`
- 全文讀取 `alerting_ha.py`（463 行）、新增 lifecycle tests（576 行），並檢查 source/ack caller、原始 native 調查、實際安裝 SDK 與 snapshot 差異。
- `custom_components/uninus_device_monitor/alerting_ha.py` SHA256：`499fe898f4773ccb0264666a5ce829b74ca4bbb1b173b26ee9bd21140470c063`
- `tests/ha_framework/test_guarded_store_lifecycle.py` SHA256：`3947f06b7193051382fafd91430f2956fa8e593fc2997fae4a62e8da8bd3c864`
- 結尾再次核對，兩檔均仍符合 frozen2 SHA。production diff 僅 GuardedStore/local helpers，增加 56 行。
- `GuardedStore` 前綴與 `AlertRuntime` 起至 EOF 經 CRLF/LF 正規化後完全等同 baseline。其餘 tracked 非 docs 檔逐一比較 baseline；原 25 個 tests 檔未改動。source/ack domain、4A/4B、setup/unload、Card、CI 沒有變更。
- policy Store SHA：`04b7f657dd7943b4383f6ad9c8a688f4a208659fad3f79f399f63a85bb1d44e4`；其 native40 test SHA：`eedfc8de73634a787956d31c380ded9b7da7e8d8d6ff7ee75b48761f4c2f41e3`，均完全相符。
- parent docs inventory（不是 executable immutability 違規）：修改 `docs/plans/2026-10-19-m5-task4c-runtime.md`；新增 `docs/plans/2026-10-19-m5-task4c1b0-legacy-io-drain.md`、`docs/M5_TASK4C1B0_VERIFICATION.md`。狀態截圖文字保存在 audit/final-verification JSON；parent 後續 docs 寫入不在本次 executable freeze 範圍。

## 獨立實際執行

實際 Python：**3.14.5**，不是從系統預設版本推測。兩個 SDK 都由 offline uv 正常 shared cache 選取，未複製巨量 cache、未修改 SDK。每次執行各自建立新 TMPDIR/TEMP/TMP；PYTHONPATH 指向對應 repo/snapshot、tests、ha_framework 與 reviewer scratch；`PYTHONDONTWRITEBYTECODE=1`；NODE 使用指定 Node26.7 路徑。未使用 live HA、瀏覽器、裝置或憑證。

| 獨立命令類別 | Core2026.9.1 | Core2026.10.2 |
|---|---:|---:|
| framework discover | 94 PASS，exit0，0 skip | 94 PASS，exit0，0 skip |
| reviewer adversarial | 3 PASS，exit0，0 skip | 3 PASS，exit0，0 skip |
| 原生 corruption 保留證據 probe | PASS，exit0 | PASS，exit0 |
| SDK source/version probe | PASS，exit0 | PASS，exit0 |

framework 命令，cwd 為 repo：

```text
uv run --no-project --offline --python 3.14 --with homeassistant==2026.9.1 python -m unittest discover -s tests/ha_framework -q
uv run --no-project --offline --python 3.14 --with homeassistant==2026.10.2 python -m unittest discover -s tests/ha_framework -q
```

獨立 adversarial 命令（相同 cwd，reviewer scratch 已加入 PYTHONPATH）：

```text
uv run --no-project --offline --python 3.14 --with homeassistant==2026.9.1 python -m unittest test_adversarial -v
uv run --no-project --offline --python 3.14 --with homeassistant==2026.10.2 python -m unittest test_adversarial -v
```

詳細 command、cwd、時間與環境請見各 run `before.json` / `result.json`；原始完整輸出在 `output.log`。`final-verification.json` 程式化彙整所有執行及真實 assertion failures，沒有將重疊執行數相加宣稱獨立 coverage。

### 超出既有 assertions 的 adversarial probes

1. 同一 GuardedStore 同時有成功 load 與晚發失敗 load；建立 drain coroutine 後再進入第二個工作、之後才執行 drain body。重複取消 drain，先釋放成功項仍不得返回；晚發錯誤結束後才回傳第一次取消訊息。原 caller 保留同一個 StorageError 物件，成功 caller 不受影響；後續 load 仍可進入，證明 drain 不關閉 admission。
2. source、ack 各自真實 native atomic commit 完成後，在 physical readback 已成功但 executor 尚未返回時攔住，之後注入晚發 StorageError。caller 第一次為無訊息 `cancel()`、第二次帶訊息：必須保留第一次空 args。驗證 source lock（ack 加上 ack lock）、Store drain 均保持到 readback executor 完全 settle；實體檔案已 commit，但 source/ack 原 mutation quarantine 生效，不樂觀發布未知結果，ack 不改動 source snapshot。loop handler 沒有 orphan/late-child diagnostics。
3. diagnostics executor 尚未返回時切換實際 `CoreState.final_write` / `stopped`，並重複取消 caller。等待 diagnostics settle 後保留第一次取消、raw save call_count=0、`_data` 與 final-write listener 皆 None；真正發送 FINAL_WRITE 後仍無實體檔案。既有 native18 tests 另涵蓋 stopping、允許的三個狀態、entered-native 後 STOP、source/ack atomic barrier、全部 load/save executor 邊界與空 drain。

## 四條 genuine RED → GREEN：完整 snapshot 獨立驗證及雙 pin 重播

- 32 個 run 的 `before.json` 各含 40 個 source/test 檔；**1280 次 snapshot 檔案 SHA 檢查全部相符**。
- 每個 result 的 snapshot hash manifest 與 before 一致。所有非 candidate snapshot dependencies 與 baseline 相符（僅合法 CRLF/LF 比較）；沒有用目前候選替換舊 stage。
- `06` production 與 baseline 相同；`15` production 與 frozen2 候選逐 byte 相同。每條 genuine pair 的測試檔逐 byte 相同；只靠 production 更改由紅轉綠。
- 各 stage 的完整 `snapshot/` 複製到 reviewer 新 scratch，再用兩個 SDK pin 個別重播。沒有在 repo、舊 snapshot 或 SDK 寫入。
- 執行格式：`uv run --no-project --offline --python 3.14 --with homeassistant==PIN python -m unittest test_guarded_store_lifecycle -v`，cwd 為 `replay-PIN-STAGE/`。精確的 16 條命令及 cwd 全列於 `final-verification.json` records 與個別 before/result。

| stage pair | 兩個 pin 的 RED 真實失敗 | 兩個 pin 的 GREEN |
|---|---|---|
| 06-source-RED → 07-source-GREEN | 1 test，exit1；caller escaped actual atomic executor | 1 PASS，exit0 |
| 10-load-RED-corrected-contract → 11-load-GREEN | 2 tests，exit1；load escaped entered preflight executor | 2 PASS，exit0 |
| 12-drain-RED → 13-drain-GREEN | 3 tests，exit1；cancelled drain escaped entered native save | 3 PASS，exit0 |
| 14-terminal-RED → 15-terminal-GREEN | 4 tests，exit1；六個 terminal/existing subcase 全部實際失敗（raw staging 或應拒絕卻成功） | 4 PASS，六個 subcase 通過，exit0 |

以上均檢查 traceback/assertion 與完整 snapshot 原始碼，不僅看 exit code。12 已有可呼叫 no-op scaffold，失敗點是 drain 提早逃出 entered executor，不是 method 存在性。

### 證據分類與修正契約

- 01/02 cache-copy timeout、03 expired bootstrap 沒有實際測試結果；04/05 是 cache metadata harness failure，全部不計 RED。
- 08 真正在 preflight ownership assertion 失敗；後方錯誤的 reload availability 預期尚未抵達。
- 09 ownership assertion 已通過，失敗於新增測試錯誤要求 legacy reload cancellation quarantine。
- 比對 09→10 全文差異：production 只移除 load ownership，測試改正最後的契約預期，未修改 AlertEngine。10→11 測試逐 byte 不變，僅加回 whole-load ownership，雙 pin 重現 RED→GREEN。因此這是可驗證的重做，不是 waiver，也不聲稱原引擎 reload cancellation availability 已修好。
- 18/20 corruption 失敗是錯誤要求 Windows native rename 後的 storage log；完整原始失敗與 JSON parse diagnostic 仍保留，不計 RED。
- 其餘新測試為 immediate-green coverage，不回溯宣稱 TDD RED。
- 舊 before/result/log/snapshot 共 **1370 檔**在 review 前後 SHA 再比對全部不變。`oldhash.json` 保留起始 hash，`final-verification.json` 記錄結果。

## SPEC 判定理由

- whole load/save transaction 在 public coroutine 第一次 yield 前建立並登記 inner task；preflight/diagnostics/native/readback 均在該 owned task 中，原順序、envelope/size bounds、錯誤與 corruption residue 邏輯未重寫。
- `asyncio.wait` wait loop 捕獲反覆 caller cancellation，不 cancel child、不安裝 shield late-error callback；取得 final result/exception 後才傳遞第一個 CancelledError（包含空／非空訊息），source/ack caller 因而保留原 locks 到實際 I/O settle。
- `async_drain` 在 body 開始擷取工作，等待 snapshot 但不限制後續 admission，不序列化無關 load；retrieval 不偷走原 caller 的 result/exception。空集合無 I/O。
- diagnostics await 完成後，使用實際 CoreState enum 同步拒絕 stopping/final_write/stopped，與 raw save 之間沒有 yield；identical existing bytes 也不能使拒絕變成功。拒絕前沒有 native staging/listener。已進入 native executor 才 STOP 的寫入依然完成並 readback，沒有 rollback/retry。
- 實際 SDK source 驗證兩個 pin 的 CoreState 繼承 Enum 而非 StrEnum；is_stopping 不含 stopped。native async_save 會先 stage `_data`，stopping 分支安裝 final-write listener；因此 candidate 的拒絕位置正確，不是以事後 physical equality 冒充拒絕。
- dependency-free FakeHass lazy import 路徑保留；沒有用 fake 取代 native tests。未額外跑 parent 已覆蓋的 pure173/Node163，也不將 parent 結果冒充本 reviewer 執行。
- 原生 corruption 獨立 probe 在兩 pin 均實際取得 WinError87（Core ISO `:` rename target），原 corrupt 檔完整保留、沒有 `.corrupt.*` rename 成果。保留下來的真實檔案位於 `corruption-PIN/TMPDIR/retained-corruption/.storage/independent-corrupt`；SHA256 `6cae46014bd2af8a358c061c8e3b3b572ed3c4936648ca3faff9147da056f392`，含 JSON parse diagnostic 與實際 OSError 輸出。未修補 native pathname、未 global filesystem mock。

## 邊界、檔案與遇到的問題

- 本 slice 不解決 canonical owner/epochs/setup/unload/policy gate，也未連接 runtime teardown 到 Store drain；這些不在此次 PASS 範圍。既有 source reload cancellation availability 及非 terminal swallowed-identical-error 問題保持原契約，不宣稱全面 lifecycle 解決。
- 只在本 reviewer scratch 建立 runner、adversarial/corruption probes、複製 replay snapshots、logs、JSON 與本報告；沒有修改 repo production/tests/SDK/舊證據，沒有 commit/push/merge/deploy。
- reviewer 初始 audit 對 Card 只單邊做 CRLF 正規化造成一次 harness assertion；改為兩邊一致 canonical comparison 後消失，沒有修改 Card 或任何 repo 檔案。其餘測試執行沒有阻擋問題。
- 這是 SPEC gate，不作 lint/global-quality 核准，不宣稱 global Ruff clean；既有 immutable Task3 diagnostics 不在此修復。

重用程序：先封存 raw hash 與 baseline dependency inventory → 全 snapshot hash/chain 比對 → 新 scratch 原樣重播 pair（檢查 assertion，不只 status）→ 雙 pin native/adversarial → rehash 舊證據與 frozen candidate → 分開標示 SPEC 與品質結論。實作於 `review_run.py`、`finalize.py`，供父代理重現。
