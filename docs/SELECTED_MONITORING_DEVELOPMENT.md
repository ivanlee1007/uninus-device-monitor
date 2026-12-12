# 指定監控範圍與 service 告警：交付狀態

## 最新狀態（2026-12-12）

M5C 主線已合併進 main：PR#13（`290043b`，指定監控清單＋已註冊 service 告警）與 PR#14（`29f62c1`，C view orphan 列改讀後端健康投影）。`.223:8123` 實機驗收與清理已於 2026-12-12 完成，逐項證據見 [m5-live-acceptance-20261212](evidence/m5-live-acceptance-20261212/REPORT.md)：

- leading-digit catalog／action 修复（`3e2c21a`）部署 .223 並於主機層重啟後 live 探針 ACCEPTED；card 與 backend 雙層 bytes 核對一致。
- Owner 撤權：U2 存規則→刪 U2→觸發→alert 開啟但 dispatch 被拒、目標值未動。
- 非管理員（U3）：catalog／save_monitoring／save_rule 原生 WS 全 unauthorized；monitoring 讀取 success。
- 規則保存／重開持久化、監控清單基線還原、resource／dashboard／臨時帳號／隔離分頁清理完成。
- orphan 列 live 渲染：helper 注册進監控清單後 C view 顯示「— 健康」（後端 health.level），取代硬編碼「未知」。
- 2026-10-21 節「仍須完成」清單（Helper 保存／重開／持久化、安全 service 通知、owner 撤權、AQ8／Helper／頁面／resource／通知／loopback 清理）已逐項由本輪驗收與清理閉環。
- 已知殘留（用戶決策接受）：YAML 層 `input_number.udm_m5_accept_a/b`（live `/config/configuration.yaml` 定義、File editor 不可達；刪除步驟見 REPORT 項目 8）。
- 探針方法學教訓（save_rule 需監控來源在清單內、save_monitoring 需新 catalog_id、catalog 分頁、card.js 在 www/ 子目錄、configurator restart 於無 supervisor core 為 no-op）已記錄於 REPORT。

剩餘產品範圍仍依 [CURRENT_PRODUCT_GOALS](CURRENT_PRODUCT_GOALS.md) 明列延期：完整 M5 backlog（確認／靜音／解除／歷史／匯出等）與 M6 HACS 發行。兩者具外部副作用或範圍擴張，未經用戶明確指示不自行啟動。

## 舊狀態（2026-10-21，保留歷史）

目前有效產品範圍只有 CURRENT_PRODUCT_GOALS 的三項新要求及明列保留功能；舊全站盤點、僅PN allowlist、完整M5/M6均不重新加入。沿用已保存的實作、審查與測試證據，不從零重做。

- 已出版 `e595b35` 產品實作、`d625459` CI TMPDIR 修正；獨立出版核對完成，後者 push39450094272／PR39450101313 共四 checks SUCCESS。下方原先「待出版／CI」及舊1742部署敘述保留歷史，不作目前狀態。
- 已獲新版明確授權並在隔離 `.223:8123` 部署 exact23檔，逐檔 SHA、設定檢查、重啟離線／恢復、entry loaded及 served Card bytes 核實。未操作正式站或實體設備。
- 真實 Card：初始監控空白；主動探索1028個候選，MQTT批次94→逐項減為93→Cancel後 source仍revision0／unconfirmed／空白。真實非管理員 OAuth登入及原生 HA frontend／Card載入成功，探索、保存及私有operations原生 WS均 unauthorized；原管理員登入未受影響。
- 原生輸入發現搜尋失焦，已完成兩檔最小工作樹修補；實作者證據 `monitoring-focus-repair/REPORT.md`：Node20契約192、browser5（含連續可信鍵盤輸入、游標、刷新／取消／CAS／撤權）及雙Core受影響 shipped-Card bridge各23 PASS。這些是修補工作樹證據，尚待獨立SPEC→quality delta審查與新 exact-head CI；不是已部署／實機通過聲明。
- **仍須完成**修補部署後指定 Helper保存／重開／持久化、安全service通知及owner撤權、相關保留功能實機驗收，最後清理本輪AQ8帳號、Helper、頁面/resource、通知與loopback。PR#13仍Draft，未merge/release；不追加延期功能或重做未變基礎。

### 以下為2026-10-20整份候選受審時的狀態（以本節上方更新為準）

三項產品要求已實作：預設空白、由管理者明確保存的 Entity 監控集合；主動探索後依 MQTT 等 Entity 整合來源批次選入並細修；預設 persistent_notification，加上管理者明確設定的已註冊 HA service／靜態 target／data。普通 inventory、health、summary 與告警評估限於保存集合，不因未來探索自動擴大。

完整候選已通過**獨立規格及另一位品質／安全審查**。最新受審候選共75個輸入，manifest SHA256 為 `e1fa50eee0ba0420dfac3814fd8325856a809b68097276850a9ea53b6f182e0a`。歷史 FAIL／REJECT、限流中斷與 fixture 錯誤原始證據保留，並未改標成通過。

- 最終完整 native 回歸：Core2026.9.1、2026.10.2 各212 PASS，零skip。
- 最終 pure 回歸：Python3.11.15、3.14.5 各179 PASS，零skip。
- Node20.19.0 契約192與必要 Chromium browser5 PASS：按未變的實際消費輸入重用收據，**不是**最後75個Python／文件輸入的整份快照重跑。
- 修後獨立規格複驗：每個Core pin各50個distinct case PASS；獨立品質／安全複審：每個pin各52個distinct case PASS。這些與完整矩陣重疊，不相加。
- 排隊等待source／ack／policy鎖後的權限重驗、受保護資料讀取、receipt／expiry維護之前的拒絕、觀察到的Entity重建與寫入期間身份失效均有native及實際出貨Card橋接證據。GuardedStore類別未修改。

實作與審查證據索引（控制端managed scratch原始資料，不是可攜路徑）：`q3q4-operational-fix/REPORT.md`、`spec-q3q4-independent-kjqnq6x3/{REPORT.md,verdict.json,verification.json}`、`whole75-quality-completed-xumy4zfu/{REPORT.md,verdict.json,verification.json}`；先前完整whole品質REJECT保留於 `whole-quality-final-_fihth2b/`。出版時另記錄工作樹→Git canonical bytes與exact-head CI，不把工作樹批准直接當成遠端內容批准。

尚待出版內容核對、GitHub exact-head CI及新版隔離實機驗收。這不是合併、發行、部署或真正HA frontend驗收完成聲明。測試站仍是舊1742候選；先前部署授權不擴張為新版部署授權。原生測試使用真Core／Auth／ServiceRegistry／Store與出貨Card，但DOM及本機transport為fixture；native-control事件契約並非真HA frontend元件驗收。state-only Entity在離線期間未觀察到的同名替換仍不能保證穩定身份。

## 以下為恢復開發的歷史檢查點

以下數字與「尚待」敘述僅保留原始開發時序；目前狀態以本文件最上方為準。目標依 CURRENT_PRODUCT_GOALS 與 2026-10-20-selected-entities-service-actions 計畫，沒有因代理限流退回舊的全站盤點／僅PN行為。

## 已恢復的實作

先前兩位實作者被HTTP429中斷，但修改及原始證據仍在，沒有重做：source document2與共用CAS監控清單、管理者主動catalog、MQTT來源分類及分頁、stable registry identity、selected-only inventory／health／summary、規則綁定與private action owner、registered service驗證／Context dispatch、避免generic service重入source鎖死；出貨Card已有空白設定入口、來源批次／手動增修／Save/Cancel、service/target/data編輯與共同authority防護。

## 控制端恢復時實際重跑

- `monitor-backend-proof/32-parent-resume-focused`：在Core2026.9.1環境執行14項PASS（含2項pure選取預設案例，以及12項原生scope/service案例）。命令、Python執行前完整bytes、rawlog與exit已保存。這不是兩個Core版本完整回歸。
- `card-scope-evidence/14-parent-resume-focused`：出貨Card新增功能23項Node契約PASS、零skip。這不是HA實機或真正native frontend控制驗收。
- `scope-resume-diagnostics-len5jm98/node.log`：完整Node含原回歸及新增scope/browser共197項，73 PASS、124 FAIL、零skip。多數舊fixture尚未提供新monitoring read／Source2，部分舊全站fallback斷言與新需求衝突；尚不能把全部失敗都認定fixture問題。
- 同根`pure.log`：pure完整回歸120秒未完成，已終止owned process group；沒有完成數或PASS結論。下一步以verbose／分檔定位未完成等待，不能拿timeout當behavioral RED。

原始後端階段01–30及前端階段01–13的RED/GREEN／browser證據保留；仍待獨立審查確認完整性，沒有改寫歷史log。

## 已完成的恢復與回歸

上述197項有124失敗及pure timeout是恢復時的歷史狀態，不是目前仍未排除的阻擋。接續工作沒有重做原實作，現在的同一候選已通過：

- HA2026.9.1及2026.10.2完整原生回歸，各161 PASS、零skip。
- Pure Python3.14.5及3.11.15完整回歸，各179 PASS、零skip。
- Node26.7.0完整Card／required Chrome矩陣197 PASS、零fail/cancel/skip；含原新增23項。
- 原生service撤權／policy/Auth-await競態、target schema、private identity/owner crosslinks、刪除後reader拒絕及重新選入後rename修正，皆另有真RED→GREEN。
- Card產品JS與原新增23項維持恢復時的bytes；124個舊失敗由明確scope／Source2 fixture遷移及已取代斷言調整解決，沒有重新開放全站fallback。

後端證據 `backend-resume-proof/FINAL_REPORT.md`與phases40–43；前端 `card-fixture-migration-7dtof67c/REPORT.md`與final-verified。控制端已重算42個Python source/test hash及15個前端輸入hash，全與目前對應檔一致，並核對raw TAP197/197；GuardedStore class AST與HEAD相同。綁定收據 `selected-controller-bind-zsaqu1b1/binding.json`。這些矩陣有重疊，不相加成distinct總數。

## 目前剩餘交付gate

實際出貨Card→registered Core/Auth/ServiceRegistry→Store的新監控清單／自訂service bidirectional bridge正在補齊；既有兩邊各自全綠不替代這個新使用流程。橋接完成後凍結完整候選，再由獨立JOINT SPEC→另一位quality/security審查；不重播無關舊基礎鏈。Chrome證據仍屬本機／synthetic native-control event contract，不是實際HA frontend或實機已驗收。

尚未更新GitHub新候選、合併、發行或部署新目標。舊1742測試站部署／重啟及owned fixture清理狀態不變，不能當作新功能實機已通過。
