# 完整修正候選：獨立品質／安全審查

**結論：APPROVE BY COMPOSITION（完整凍結候選，不僅兩檔 delta）。** `security_concerns=[]`、`logic_errors=[]`、`suggestions=[]`。未發現具體安全或邏輯缺陷。這不是出版、部署、實機驗收或發行授權。

## 凍結與承接

- HEAD：`d6254597ee904567d8cb25d6472d253e7360baf0`。
- manifest：`selected-goal-alignment-79s6nvv6/candidate.json`，SHA256 `64a2e94109d19ec2f7914237d682040fd19acac0146b92aab9aba2ec820e033e`。
- 開始／結束逐檔重算全部 **712** tracked；**7** 修改（2 executable/test、5 docs）、**705** 對 HEAD 未修改、**0** untracked、**0** 凍結漂移。執行前已留 `checkpoint.json`。
- Card SHA256：`b6aaa84504b6adbc9f5487a73203685bf73984dfcc2d98ea058c8aa15461fb8b`。
- browser test SHA256：`96799999296a6be196098cbca1a6a7309a95332c918b0c62881c0194c05e550b`。
- 完整七檔名稱／raw SHA、實際 diff 及證據 hash 留在 `verification.json`、`reviewed-delta.patch`；程式確認既有 browser test 全部原始行保留，沒有刪弱 assertions。
- 承接 `whole75-quality-completed-xumy4zfu` 已完成的整份品質／安全審查（包含其 whole74 根基與 Q3/Q4 修正結論），不是將 SPEC PASS 當成品質批准。其 report/verdict/verification 與四組 native quality 原始 command/result/log 都重新核對 SHA，52 cases/Core 的歷史執行不冒稱本次重跑。
- prior75 manifest SHA256 `e1fa50eee0ba0420dfac3814fd8325856a809b68097276850a9ea53b6f182e0a`；重新驗證 canonical-map 全 **75** 項和 archive inventory **22** members。使用 reviewed raw→canonical index 映射，沒有錯把 CRLF/LF 差異當成產品變動。prior75→HEAD 唯一 drift 為 CI TMPDIR 修正，另以 `ci-tmpdir-independent-jpuyytd2/verdict.json` 和 workflow raw SHA 綁定。HEAD→候選則只有明列七檔。
- current SPEC verdict SHA256 `099defc468d74b6c5d45e27508e6dd65f033b2d98476a076fd70f506fc773176` 及其新測試／獨立 probe 原始證據已核對；兩個審查結論分開。

## 實際 source review

直接讀取完整七檔 delta，以及 Card 的 authority capture/epoch/invalidation、hass setter、disconnect、denial、catalog paging/validation、draft/CAS/save、rule/native-service handlers、背景快照接受、focus/scroll、整段 render patch 和其相鄰程式，而非只讀實作者 GREEN。

1. catalog row index 在同一個 draft 完整載入後固定；source/search 只篩選，不重排或改綁 rows。每個新 checkbox node 僅綁一次，closure 捕捉 row、draft、dialog；重新顯示的 node 重新綁定，既存 node 不累加 listeners。取消後的新 catalog 即使順序相反也不會承接舊 node 的 row ownership。
2. modal 僅在現行授權、完整 catalog、idle scope 時保留；狀態、count、bulk/Save/Cancel disabled、錯誤及 checkbox 列同步更新。搜尋及來源原生控制項保持 connected，避免用補 focus 掩蓋 detach。
3. denial／角色或 transport 變更／DOM disconnect 原有 authoritative purge 優先於保留分支。draft identity、epoch、dialog ownership 及 flight gates 阻止 stale edits、late replies 復活權限或私有表單。
4. monitoring 與 rule CAS 保持各自開啟時版本；背景 snapshot 不偷 rebasing。scope write、rule validation/write gates 和原生 service event ownership 未被改動。設定／驗證／儲存不呼叫 service。
5. 新 reconciliation 用 textContent 處理錯誤／計數；catalog markup 仍由既有 escaping 產生。實測惡意 name 不產生 img/svg 或 script effects。
6. loading/error catalog 不能誤用 complete-preservation 分支；既有 fallback 與 native rule editor 邊界未擴充。沒有具體性能退化可構成 blocker；不追加任意 benchmark 或產品功能。
7. 五份 docs 修正優先目標、授權與實際部署狀態，明確區分 d625459 已部署和目前工作樹尚未部署；沒有把本次修補稱為已完成真實 HA shell 驗收。

## 本次實際執行

- Node20 契約 **192/192 PASS**，0 fail/skip/cancel，rc0。
- required Chrome 現有 affected browser suite **5/5 PASS**，0 fail/skip/cancel，rc0；包含 frozen regression 的連續可信輸入、無 trusted blur、caret、背景刷新等原斷言。
- 額外獨立 CDP **2 scenarios PASS**（430／1920），每個 **7 check groups**，不是宣稱另有14個 unittest：
  - 15次 reconciliation 後可信 Space 操作只 toggle 一次；同名不同 key 的 row 不混淆；惡意 catalog name escaped。
  - Cancel→新 draft→反序 catalog，舊 checkbox/search/cancel 事件無法改動或關閉新 dialog。
  - 原生 top-layer modal 的 Tab、背景 inert focus、可信 Escape 返回入口，零 monitoring writes。
  - catalog pending 時背景重繪仍禁止 bulk/Save；Cancel 後 late catalog reply 無法復活。
  - DOM disconnect 編輯中立即 purge；late catalog completion 無法恢復私有資料。
  - 同時保留 monitoring/rule draft 時，背景新版本不改原始雙 CAS；已 detach 的 native control 事件無效。
  - pending service validation 期間 transport disconnect，late result 不送 save、不 dispatch service、不復活 draft。
- Card／browser test syntax 與 `git diff --check` 由 finalizer 留原始 log/rc；只見一般 LF/CRLF 提示。
- 所有瀏覽器使用本次 owned scratch profile；suite capture env UNSET，TMPDIR/TEMP/TMP 指向 owned roots。未使用現有 browser profile、真實 HA、.222/.223 或實體設備。

## 重用而非本次執行

重新核對 current frozen consumed snapshot 與實作者 Node192、browser5（explicit/unset）及兩 Core affected bridge 各23的 command/result/log SHA／counts。完整 native212/Core、pure179/Python 3.11及3.14 的 canonical archive result/log 亦核對；未重新執行未變的整套 backend／pure foundations，不將其列入本次測試數。

## 產物與限制

本次只在 `C:/Users/ivanl/.hermes/cache/scratch/quality-focus-independent-mgom0ohk/` 新增 report、verdict、verification、checkpoint、delta、probe、結果、runner及原始 logs。未修改 repo、舊證據、SDK、使用者 profile 或任何 live/external state。獨立探針首次執行即通過；沒有將失敗測試改寫為綠色。

原生 Chrome 仍使用明確標示的 synthetic HA event-contract fixture，不是完整 HA frontend shell；原始 live 失焦反例與舊 RED 證據仍保留。本審查批准的是完整 hash-bound 候選的品質／安全 composition，不替代 parent 的新 exact-head CI、已授權 .223 部署後使用流程重驗／清理；不授權 commit、push、merge、release 或 deploy。
