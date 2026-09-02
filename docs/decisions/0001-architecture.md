# ADR 0001：單一儲存庫、後端權威與 bundled card

- 狀態：Accepted
- 日期：2026-09-02

## 背景

產品需要一個獨立 Home Assistant Dashboard panel view，由單張 custom Lovelace card 提供 A/B/C 模式；健康與持久告警必須在後端，不能只存在瀏覽器。

## 決策

1. integration、card、測試與文件置於同一 repository。
2. card 由 integration 的 `www` 目錄與 static path 提供。
3. 健康判定維持純 Python domain，與 HA adapter 分離。
4. 未來告警 persistence/state machine 由 integration 單獨負責；card 只讀 state、呼叫 service。
5. Phase 0 使用手動 Lovelace resource；自動註冊延後到有 HA 實機矩陣測試時。
6. panel view 使用標準 Lovelace dashboard/view，而非 monkey-patch HA native panel。

## 結果

- 單一版本可同時管理 backend/frontend contract，開發與 HACS 包裝較直接。
- 純 evaluator 可在沒有 Home Assistant 套件的本機/CI 執行。
- 使用者目前多一個手動 resource 步驟；這是避免未驗證 storage mutation 的刻意取捨。
- integration 與 card 的 release/cache key 必須保持同步。

## 未採用方案

- 前後端拆成兩個 repository：Phase 0 增加版本協調與發行負擔。
- card 內維護 alert history：重載即遺失且多 client 不一致。
- 直接覆寫原生 HA 頁面：升級脆弱且難以乾淨移除。
