# ADR 0009：進階歷史／匯出——統一時間線、float-safe keyset 分頁、可重現匯出位元組

- 狀態：Accepted
- 日期：2026-12-13
- 編號說明：0005–0008 已被未合併的 M5 B1–B4 PR 佔用；B5 取 0009 避免平行 PR 互撞編號。

## 背景

B5 範圍（docs/plans/2026-12-13-m5-backlog.md §B5）：告警／operation 歷史查詢（時間範圍、規則、scope 過濾）＋CSV/JSON 匯出（含 audit 鏈）；card 入口＋WS command（admin 權限）。驗收：匯出 bytes 可重現（sha256 記錄）；過濾正確性 native 測試；大筆數分頁 cursor 必須 float-safe（M6_RELEASE flake 根因：`(created+300)-created` 在 binary float 下可能 < 300——不可把邊界精確的浮點差放到 >= gate 上）；權限斷言（非 admin 拒絕）。

既有三個持久帳本各自唯讀投影（alerting snapshot、operations snapshot、rule_notifications snapshot），沒有統一歷史查詢或匯出。保留語義均有界：告警紀錄 ≤500（最舊 resolved 先淘汰）、acknowledge audit ≤500、policy audit ≤500。

## 決策

1. **單一讀取面、三帳本、統一時間線**：新純模組 `history.py` 將告警紀錄（whitelist 12 欄＋kind）、acknowledge audit 列與 policy audit 列結成確定性全序：(parsed UTC datetime, kind rank alert=0/acknowledge=1/policy=2, tiebreak)。Tiebreak 每列唯一（alert id／request_id／system 列用 `sys:`＋16 位零填充 revision）。無 wall-clock、無隨機：同一過濾紀錄集合永遠渲染相同順序與相同位元組。

2. **float-safe keyset 分頁（M6 flake 教訓）**：cursor 為不透明版本化 token（base64url(JSON `[version, ISO time, kind rank, tiebreak]`)），無伺服器端 session 狀態——restart 與紀錄淘汰後仍可用。往下一頁以「parsed datetime（整數微秒精確）＋字串 tiebreak」的嚴格全序比較續行；**任何路徑都不計算邊界精確的浮點差再對 >= gate 比較**。邊界上的紀錄恰好被服務一次。Pure 測試釘選： adversarial float-clock 形態（(created+300)-created < 300）、大量同時間戳紀錄、頁大小 1..500 全覆蓋、跨頁不重不漏。

3. **過濾 AND 合成；scope 是政策維度**：時間範圍含兩端（[start, end]，datetime 精確比較）；`rule_id` 過濾該規則的告警，以及經 alert 連結到該規則的 acknowledge／incident policy 列（alert 已被淘汰→無法鏈結→排除，絕不猜測）；device scope 政策列永不視為 rule-linked。`scope` ∈ {rule, device, incident} 只回傳符合的政策 audit 列——告警／acknowledge 紀錄沒有政策 scope 維度，scope 過濾生效時排除（card scope note 已說明）。

4. **匯出位元組可重現；sha256 由伺服器對精確 UTF-8 位元組計算**：JSON＝單行緊湊規範形式（sort_keys、separators、allow_nan=False、ensure_ascii=False、無尾換行）；CSV＝固定 25 欄表頭（永遠存在）、LF、最小引號、稀疏欄空字串、巢狀 dict 轉緊湊排序 JSON cell、數字用最短 round-trip 形式。無時間戳、無隨機檔名：檔名為固定配對（uninus-history-export.json／.csv）。匯出不分頁（完整過濾集；帳本上限使紀錄 ≤1500）。Golden fixture sha256 釘選於 pure 測試（json 1905 bytes／csv 1381 bytes）。

5. **Admin-only WS、fail-closed、house lock order**：`uninus_device_monitor/history` 與 `uninus_device_monitor/export` 要求 active 非 system admin（與 operations feed 相同 admission），授權先於任何 runtime/target lookup。Handler 以 alert→operations→policy 鎖序（house 序：source→operations→policy；engine 的 snapshot 方法為同步、不再取鎖）讀取三份文件，使一次查詢看到一次原子帳本狀態。三帳本必須全部可用，否則 available=False＋封閉錯誤字彙、空紀錄、無部分匯出。未知 WS 鍵→framework invalid_format（strict schema，官方契約）；網域違規→validation_error；內部錯誤去識別化。

6. **告警紀錄投影採 whitelist**：歷史／匯出只投影既有 12 欄告警 schema＋kind。未合併 M5 分支引入的 alerting-only 欄位（如 B2 recovery_action_status）不會洩漏進匯出契約；要收錄即為明確的契約變更。與 operations ledger 的 whitelist 紀律一致。

7. **Card 入口 admin-only、隨需載入、驗證後下載**：管理員告警區內「歷史／匯出」面板；`_validateHistory`／`_validateExport` 嚴格驗證（封閉鍵集、封閉錯誤網域、單調時間線檢查鏡像伺服器全序、CSV 表頭／列數與 JSON payload 一致性、byte_length == TextEncoder 長度）。匯出驗證：WebCrypto 可用（secure context）時 card 端重算 sha256，不符即 fail-closed 不下載；不可用（http-LAN 非 secure context）時顯示伺服器 sha256 並明確標註「未用戶端校驗」——可用性取捨，已文件化。分頁僅「下一頁」（無上一頁；新查詢重設 cursor）。權限撤銷清除全部歷史狀態（house revocation 紀律）。歷史不做背景輪詢（避免 background-WS flake；與 B1 決策一致）。

8. **版本維持 0.7.4**：僅新增 card 區塊；無 snapshot 契約鍵變更。舊快取 card 只是缺少入口（無 fail-closed 風險）；部署快取策略於 release 時處理。

## 結果

- 三個帳本對管理員彙成單一可重現稽核面；sha256 讓位元組可驗證（伺服器→card→下載三點一致）。
- Keyset cursor 對 M6 float flake 類免疫；有界帳本使匯出有界（最壞 ~1500 筆，JSON < ~1MB，遠低於 WS 訊息上限）。
- 保留限制沿用：歷史深度＝有界帳本深度（各 audit ≤500 列；resolved 告警 ≤500）。長期封存／歸檔不在本卡範圍（ROADMAP 既有成本備註）。
- scope 過濾排除告警紀錄的語義已於 ADR、M4_CONTRACT 與 card scope note 三處文件化。

## 未採用方案

- Offset 分頁（頁碼／偏移）：並發寫入下會漂移、重疊或遺漏，且偏移即浮點風險面——改用 keyset。
- 伺服器端 session cursor（如 monitoring_catalog 的 uuid→offset）：restart 即失效、多一份 per-user 狀態；無狀態版本化 token 更簡單且對淘汰免疫。
- 匯出內嵌 wall-clock／匯出 ID：破壞位元組可重現——拒絕。
- 分帳本多段 CSV：破壞單表解析器——改用固定稀疏欄 super-set。
- 僅 card 端算 sha256（無伺服器雜湊）：伺服器雜湊才是可重現性錨點；card 端驗證是 defense-in-depth。