# M5 可用原型：聯合候選驗證

**目前狀態：限縮原型已完成隔離串接，獨立JOINT SPEC與整體品質安全審查均PASS；17檔raw hashes與審查freeze一致。兩Core各140 PASS、完整Node／required Chrome172 PASS，另有獨立Auth／重啟退休／late-response反例檢查。此為提交候選的本機驗證；新精確head CI以PR#13檢查為準，不以舊cd4 checks代替。尚未合併、部署、發行或完成指定現場驗收。**

基準：`cd4e63b63ff6b42abdb960c83aa11d2b89277795`（先前test-only CI解阻已通過精確head checks）。本報告記錄新原型提交前的凍結候選；不能以cd4 checks冒充新功能CI。

## 範圍

只有既有告警確認、規則通知固定暫停1小時／取消、最多5筆基本操作紀錄。沿用原Card、權限及持久化架構。設備／incident獨立scope、自訂TTL、人工結案、recovery通知、進階歷史匯出及M6延期；不重開底層設計。

## 控制端實際整合與執行

- Backend從已保存實作恢復，不重做；整合11個授權檔案，排除舊plan／已發布Store test fixture。部分Python經既有工具CRLF→LF轉換，保留原raw SHA並驗證整份AST相同；見 `m5-rule-final-handoff/controller-integration.json`。
- Card四檔從已保存實作逐byte整合；出貨JS SHA256 `b4c8f50cb147a240d6916d6b91238b7dde786393a3c4265a47523448e95449d9`。與最後native／Node執行前snapshots完全相同，沒有因429重新實作。
- 初次整合候選的控制端完整矩陣根目錄 `m5-prototype-joint-final-d38znllu`：Core2026.9.1／2026.10.2各139 PASS；pure3.11／3.14各173 PASS；指定Node26.7＋required owned headless Chrome171 TAP PASS、0 fail/cancel/skip；active Ruff PASS。前後15個executables/test raw SHA相同，精確清單於results.json。這是初次SPEC前b4c8f50c…候選，不以它取代修後驗證。
- 初次SPEC新反例已保留在 `docs/evidence/m5-prototype-20261020/SPEC_INITIAL_FAIL.md`：舊Card刪最後規則可看history，但無cache的新Card被empty-rule guard擋住，非後端資料遺失。
- 修後root `m5-last-rule-fix-qh7nkend`：shippedJS僅移除一處empty-rule/cache conjunct，原權限／readiness／inflight／pending gates不變；永久native及Node測試有真RED→GREEN。新native完整兩Core各140 PASS。原SPEC adjacent probe未修改、兩Core各1 PASS。保留修後首次172中10fail的raw log，屬於舊ACK fake把合法新讀取誤派為mutation，不假稱已綠。
- 控制端root `m5-read-route-fixtures-8j07ah5e`：只在兩個舊ACK測試fake各補一行明確讀取回應；所有原斷言文字均保留。修前focused真TypeError，修後完整Node／required owned Chrome172 PASS、0 fail/cancel/skip。修後17檔凍結manifest在 `m5-prototype-corrected-4ty0mu9a/candidate.json`；shippedJS SHA256 `6e3594ea3da4ece955c9984cf4c44ca6a3867283a096ab54c640fa0acd91ef0d`。pure173所涵蓋的Python production與其pure tests未再改動，不重播不相干gate；完整native已涵蓋新native-test bytes。
- Native新增backend17及Card wire7案例包含真正AuthManager、註冊Service/WS、原生atomic Store與出貨Card handler，不以單純API mock當完整wire證明。各組有重疊，不相加成distinct總數。
- 控制端重跑最終Card真Chrome smoke：1920／430寬度均無overflow；取消暫停控制92×44，期限、操作者及紀錄可見。這是隔離本機DOM重播真正native snapshots，不是現場HA。

## 原始證據與限制

Backend原始24階段 `m5-rule-proof-20261019`；恢復／最終matrix／inventory／實際native JSON `m5-rule-final-handoff`。Card原始RED/GREEN與最終證據 `m5-card-proof-20261020`（native-final-v2-9、native-final-v2-10、node-final-v2、browser-smoke-final）。Card原REPORT.md為早期WIP歷史；其last-rule history缺口已在native-retirement-green及兩pin最終wire測試修復，不改寫舊報告。

已有的fixture/import/metadata錯誤照實保留、不算business RED；Card最後microsecond precision RED及修後實測均保留。新Store被unsafe shutdown取消的舊問題不因本原型重新泛化為所有shutdown stages或process destruction保證。

## Git發布位元對照

Git將9個Python／JSON／YAML／Node測試檔案的CRLF正規化成LF；沒有邏輯或值變更。保留受審raw與Git canonical兩組完整17檔SHA；Python完整AST、JSON值相同，所有9檔逐byte僅CRLF→LF。出貨Card JS受`-text`保護，仍與SPEC／品質受審bytes完全一致，不作位元豁免。

控制端從實際index以`git cat-file --batch`產生683個raw blobs，逐個驗證Git blob hash後，在該精確樹執行：兩Core各140 PASS、pure3.11／3.14各173 PASS、required Chrome／Node172 PASS零skip、active Ruff PASS。初次`git archive`因Windows checkout轉換不是raw blobs，測試前即識別，僅保留為非gate紀錄；沒有拿它冒充精確index驗證。35-entry `canonical-index-validation.zip`保留兩組hash、精確候選source及原始命令／logs。發布前限於EOL對照的獨立核對亦PASS（`m5-publication-bytecheck-iuromll_`）：完整17檔raw／index／frozen-tree對照一致，9檔僅CRLF→LF，另8檔位元相同；Python AST、JSON、YAML及所有既有斷言保留，明確組合既有完整SPEC與品質安全結論。原報告／verdict及其證據hash已核驗並保留在`canonical-bytecheck-pass.zip`，不把raw受審hash與canonical hash混為同一組。

## 剩餘交付gate

獨立規格重驗已PASS：`m5-bounded-joint-j9isyplr` 三個實際Card/native案例每Core各3 PASS，完整Node／required Chrome172 PASS、零skip；完整17檔前後hash與父端freeze相同。此結果明確組合初次完整SPEC的12個不變檔案審查，並非宣稱重跑所有舊基礎。控制端重算31個證據hash並逐entry讀回32-entry封存 `docs/evidence/m5-prototype-20261020/spec-corrected-pass.zip`。

另一位reviewer對完整17檔原型的品質安全審查已PASS：`m5-quality-independent-3p7udt92` 獨立查看實際source／diff／新檔，另以每Core各2個native反例及2組Card延遲／撤權反例驗證。完整native兩Core各140 PASS、Node／required Chrome172 PASS、active Ruff及JS／翻譯JSON／diff檢查通過，pure173未冒稱重新執行。首次reviewer probe的fixture建構錯誤及修正後結果均保留；未修改產品程式。控制端重算74個proof hash，75-entry `quality-pass.zip` 逐項讀回一致。

本機審查完成後，下一交付gate是新提交／推送的精確head CI與remote artifact bytes，不再做分層重複審查或重播未變更的舊大型歷史鏈。PR#13保留Draft，若CI失敗則保留該失敗並以具體診斷處理，不反覆rerun洗綠。

首次推送`116e00c5ee78490a294fc5da3a58798b1237287d`的新CI：兩個verify工作成功，但兩個ha-framework工作各跑140項、8個新bridge方法因`KeyError: NODE`未啟動而ERROR。已保留原run39361490185／39361496620 logs。根因是本機顯式傳入NODE，但原CI僅setup-node20、未宣告這個變數；只在isolated native step補literal `NODE: node`，不改任何產品檔案、既有測試或安全斷言，也不新增權限或外部輸入插值。使用該環境值的完整本機Core9.1 140項PASS；原失敗與修正證據見`ci-node-env-correction.zip`。修正後仍需新精確head CI，不能以本機綠或舊verify結果取代。

操作方式見 `M5_PROTOTYPE_QUICKSTART.md`。PR13保持Draft、Issue6保持open；不合併、部署、發行或控制實體設備。現場M4不動；隔離可用原型不等於完整M5完成。
