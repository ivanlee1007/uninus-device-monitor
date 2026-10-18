# M4 驗證分層與 Live HA gate

本文件是驗收清單，不是部署完成紀錄。未經使用者核准，不變更正式 HA、重啟主機或啟用現場規則。

2026-10-18 已獲授權的指定測試站驗收、實際證據與最終清理狀態見 [M4 Live HA 紀錄](M4_LIVE_20261018.md)。本輪實機項目均已通過；最終 exact-head CI、合併與關閉 Issue 另以 GitHub 實際紀錄為準。

## 本機／CI

```bash
python -m unittest discover -s tests -v
uvx ruff check .
python -m compileall -q custom_components tests
node --check custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js
REQUIRE_BROWSER=1 node --test tests/*.cjs
git diff --check
```

- Pure Python：真實 alert engine／validation／持久化狀態轉移；使用可控時間與 storage。
- HA adapter：stub 模擬 HA API 與 temporary-file roundtrip，不能稱為 HA framework integration test。
- 跨語言：Card 真實表單 payload → Python AlertEngine → authoritative snapshot → Card。傳輸與 action dispatcher 為模擬，不是 WebSocket 服務實機證據。
- Chrome：載入 shipping JS、操作原生表單、驗證窄寬／桌面／4K 幾何與鍵盤／重繪；不代表 Live Lovelace 主題或帳號權限實證。

## 真實 HA Core 隔離框架測試

不連線至正式 HA，也不啟動 HTTP server。另建 Python 3.14 環境後執行：

```bash
python -m pip install homeassistant==2026.9.1
python -m unittest discover -s tests/ha_framework -v
```

`tests/ha_framework/` 不加入 `__init__.py`，避免主要 dependency-free suite
誤載入 HA。CI 的獨立 `ha-framework` job 執行同一組測試。

- 使用真正 HomeAssistant Core、state event bus、Store 實體檔案及 ServiceRegistry。
- 以全新 Core instance 讀回既有 Store，驗證 active、冷卻與不重播通知。
- 經真正 ActiveConnection、WebSocket schema/decorator/serializer 驗證管理員儲存／讀回、設定衝突、高風險動作拒絕與非管理員拒絕；僅傳輸 sink 為記憶體收集。
- 在真正 Core Store 的磁碟寫入邊界注入 WriteError，驗證 Core 吞掉錯誤後仍禁止通知。
- 真實 Store 損毀處理、實際註冊的 TimerHandle callback 與停止後 handle cancellation／事件清理；timer 測試手動觸發已註冊 handle，不等待真實 5 秒。
- WebSocket 成功路徑使用非 owner 的 administrator group，並逐次確認新增回應數及 matching message ID。
- 通知 service handler 是隔離 fixture，不發出真實通知；沒有完整 bootstrap/config flow、sensor platform 載入或原生 Lovelace 驗證，不能當作 Live HA gate。
- Windows 本機可執行上述 Core primitives；完整 runner 匯入受 Unix-only `fcntl` 限制，不以假模組繞過來宣稱完整主機驗證。

## 指定 HA 隔離驗收（已核准並完成）

先確認備份、可還原版本、測試 Dashboard 路徑與 fixture 清理方式，再進行：

- [x] 記錄 HA、HACS、安裝版本與 resource URL；保留現有部署檔案和設定備份。
- [x] 建立不對實體設備發命令的數值 fixture；確認可設定正常、超標及 unavailable。
- [x] Config check 通過；依核准流程部署與重啟；驗證 integration config entry 和 summary sensor 載入。
- [x] 比對 served JS hash／version 與指定 commit；不可只看 HACS 顯示版本。
- [x] 從真實 Dashboard 點入管理員規則區，新增停用規則、重新開啟、確認完整讀回。
- [x] 以非管理員呼叫 alerting/save/delete，確認後端拒絕且沒有規則與歷史洩漏。
- [x] 僅啟用無 action 規則，關閉所有 Dashboard；超標保持到持續時間後再開啟確認 active。
- [x] 正常範圍邊界不觸發、兩側超標觸發；無效／unavailable 不假裝 recovered。
- [x] 通知測試需另行確認：僅核准 `persistent_notification.create`，不可接現場 actuator、script 或 automation。
- [x] 回復正常產生 resolved；冷卻期間再次超標保留告警但不重複通知。
- [x] 重啟前建立 active 與 pending 情境；重啟後保留 active、重算 pending、不重播已送或不確定通知。
- [x] 兩個管理員頁面同時編輯；真正設定衝突不得覆寫。持續 telemetry 不得造成設定儲存飢餓。
- [x] 在原生 number 欄位輸入負號／小數／指數並穿插刷新，不能改變值或輸入位置。
- [x] 在真實 HA 的桌面、4K、430px 檢查 A/B/C、detail、規則表單、告警列表與可到達的按鈕。
- [x] Reload/unload/reload 不產生重複 listener、tick、sensor 或通知；檢查 system log。
- [x] 損毀／不可寫測試僅在複製的隔離環境執行；不破壞正式 Store 來製造測試。
- [x] 清除 fixture、測試規則、測試通知及臨時 Dashboard；重新列出確認不存在。
- [x] 以時間、commit、測試帳號權限與 browser evidence 留下結果；未過 gate 不關閉 Issue #5。

## 本機執行紀錄（2026-10-18；不是 Live HA）

本機整體重新執行結果：Python pure/adapter **75 passed**、真正 Core suite
**5 passed**、Node 行為／跨語言與 Chrome geometry **88 passed，無 skipped**。
Ruff、Python compile、JS syntax、JSON 及 `git diff --check` 通過。

新增回歸覆蓋：延遲 intent 寫入與積壓樣本不得造成通知連發、active alert
跨紀錄來源／名稱／嚴重度不一致須拒絕、無關規則 save/delete（含 I/O 期間）
不得使持續時間飢餓，以及 pause/resume 不得恢復舊 intent 的動作。

待改善的非阻擋 UI 邊界：在原生 number input 僅輸入 `-` 等未完成數值後，
手動切換比較方式／通知選項會重建相關表單，可能丟失瀏覽器內部未完成輸入；
背景 polling／state refresh 會保留原生輸入節點。空白值仍被驗證拒絕，
不會默默儲存不同數值；此處不宣稱已修正所有手動切換的編輯體驗。

## 非本輪交付

M5 的人工確認／解除／靜音、操作稽核、匯出，以及 M6 的正式 HACS 發行／回滾演練仍有各自 gate。GitHub CI 成功不等於任一 Live HA gate 完成。
