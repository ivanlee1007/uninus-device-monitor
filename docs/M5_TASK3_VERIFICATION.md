# M5 Task 3 Card 候選驗證（2026-10-18）

**狀態：獨立 SPEC 及品質／安全審查均 PASS，無阻擋性安全或邏輯問題。原權限撤銷、角色降權、初始化 fallback 及 pre-config TypeError 均經原始與新增獨立探針確認修復。此為本機工程切片；精確 head Node20 CI 必須另由 PR checks 驗證，不代表完整 M5、部署或發行批准，後端未改。** Draft PR #13 已推送的後端基準仍是 `aa63a6a`。此切片不代表完整 M5，版本仍為未發行的 0.6.0 候選。

## 變更邊界

- 真正出貨的 Card 在原持久告警清單加入穩定 incident ID 的確認操作；區分待確認、已確認但條件仍作用中、已解除，並顯示 actor／時間。
- 獨立且有界的 operations feed 驗證、原生 `{context,response}` 解包、持久結果／request／actor／target／revision 核對、安全錯誤與無 mutation 自動重送。
- Epoch／scope／identity／pending owner、完成式 polling、未結束服務的 gate、相同 revision 下的來源恢復優先；保持真實規則表單及數值輸入 buffer、focus／dialog／composed-tree scroll。
- 新增共享無副作用測試 harness、operations 測試、真 Core bridge 與合成 Chrome harness；Core CI job 明確安裝 Node 20。
- **正式 Python／backend／Store 相對 `aa63a6a` 均無差異**。沒有靜音、延後、人工解除或完整歷史介面，沒有接觸 Live HA。

## 控制端重新執行

| 邊界 | 實際結果 |
|---|---|
| 純 Python | 101 tests，OK |
| Core 2026.9.1 | 36 tests，OK |
| Core 2026.10.2 | 36 tests，OK |
| Node 26.7.0＋必要 Chrome | 最新 163 tests／163 pass，0 fail／cancel／skip |
| Ruff、diff whitespace | OK |
| 最新出貨 Card 工作樹 SHA-256 | `67a8b39eb56217d3d346a5d36bf7ed0f2de987c138dba81d8f39555caba997f1` |

上述工作樹 hash 是審查快照，不冒充 Windows 換行正規化後的 Git blob hash；正式提交／部署仍須另核對出貨 Git bytes。全部原始證據位於 [`evidence/m5-task3-20261018/`](evidence/m5-task3-20261018/)，最新重跑見 `config-readiness/parent-validation.json`；根目錄 `parent-validation.json` 是初始候選的歷史基線。

新 operations Node cases 由既有 `tests/card.test.cjs` 明確 require，因此既有 CI 的 Card contract gate 會執行，不是只在本機額外列檔才有跑。實際執行數仍由 runner／精確 head CI 確認。

## 實際跨層橋接

每個 pinned Core 有五案：成功確認、兩張 Card 的 CAS 衝突、權限失效、舊 operation／較新 current projection 的 replay，以及真 Store 寫入失敗且規則草稿保留。

路徑為真正 Card 按鈕產生 payload → 原生已註冊 call_service → ServiceRegistry／AuthManager／真 Store → 未修補欄位的原生 `{context,response}` → 真正 Card handler。JSON proofs 分別保留於 `m5-t3-core-bridge-2026.9.1/` 與 `m5-t3-core-bridge-2026.10.2/`。

Node VM／DOM 及傳輸仍是隔離 harness；沒有做 Live HA 登入／網路權限驗收。不可將這些五案稱作真正非管理員帳號的實機證據。

## 瀏覽器邊界與截圖範圍

實作者報告及 Node browser gate 檢查 A/B/C × pending／acknowledged／resolved／error × 1920／3840／430px，共 36 個 profile；報告最大水平 overflow 0，新確認動作最小 92×44px。實際 native 數值 input 的節點、focus、未完成負號 buffer、繼續輸入 `-5`、scroll 650→650 與更新後按鈕 binding 均有 probe。

三張 `m5-t3-synthetic-local-*.png` 明確標示本機合成資料，不是 Live HA。控制端檢視手機／桌面圖：可見範圍未見按鈕重疊或水平越界，文字能區分「確認不等於解除」。這些是刻意使用長欄位、捲動到中段的邊界截圖；頂／底端部分紀錄不在鏡內，時間可能換行，不能宣稱每筆完整入鏡或以固定 viewport 留白判斷正常初始 Card 外觀。標準部署體驗仍屬後續實機 gate。

## 最新獨立規格結果

報告及隔離證據保留於 `evidence/m5-task3-20261018/spec-pass/`。原始 authority 75/75、原 pre-config denial Node／Chrome 各 5/5、原初始化 Chrome 4/4 均通過；repository 初始化矩陣 Node／Chrome 各 34/34，另寫獨立相鄰探針各 27/27，queue／direct／deferred stale-stage 7/7。這些 gate 互有重疊，不能加總成獨立案例總數。所有 runner 均無 skip；原始證據八份與出貨 Card hash 前後未變。SPEC PASS 只允許進品質／安全審查，不是提交、合併、發行或實機驗收批准。

## TDD／審查歷程（歷史失敗與修正，不是目前未修 blocker）

實作者索引 `m5-t3-handoff.json` 記錄 16 個行為 RED→GREEN；第 08 次為 harness scrollbar-width 不符，明確不算真正行為 RED。先做獨立規格審查，再做獨立品質／安全審查；有 blocker 就新增具體回歸、修正、重審。

初次規格審查的獨立合成 transport 探針已重現：先有 pending 確認，再令 M4 alerting read 回覆 unauthorized，operations 仍保留、canOperate 仍 true、兩個 poller 未停止；晚到成功回覆會安裝 acknowledged，另一案仍能送新 call_service。這是前端權限撤銷／晚到回應缺口，不表示後端真人權限 guard 被繞過；沒有 Live HA 操作。修正須共享明確權限拒絕處理、同步清 privileged data／owner／pollers，且保留未結算 write gate直到服務真正結束、不重送。

上列 111／36 項綠燈是修正前基線，不能覆蓋此直接失敗證據；須真正 RED→GREEN，再獨立規格重審，通過後才品質／安全審查。

修正僅碰 Card JS 與 operations Node tests：M4 明確 unauthorized 共用既有撤權路徑，清兩份 privileged snapshot／草稿、撤銷 owner、停兩個 poller，保留尚未結算服務的 gate。一般 transport 失敗不視為撤權；觀察到身份／連線恢復仍需 fresh snapshots，不能繞過舊未結算 write。原缺口與連線恢復各有真正 assertion RED／GREEN。

修正代理因其 no-browser 限制只執行到 115 cases／113 pass／2 skip，該結果沒有關閉 browser gate。其後控制端明確 REQUIRE_BROWSER=1，正確 CI 入口重跑 **115 pass／0 fail／0 skip**，並重跑兩版 Core 各 **36 tests OK**；實際結果與 raw logs 見 `parent-post-fix-validation.json`。原始 backend Python 相對 aa63a6a 仍無差異。

第二次獨立規格審查已確認 read-denial 修復與 115 項／0 skip，但直接重現同根缺口仍存在於 `_mutateAlerting()`：save_rule／delete_rule 回覆 unauthorized／forbidden 時，operations snapshot／owner／兩個 poller 仍保留、deniedIdentity 未設，晚到 ack 被接受，無 pending 時仍能送新 call_service。這仍是前端撤權缺口，不是已證明後端授權繞過。

第二輪最小修正須盤點所有 administrative API catch：M4 read／save／delete、M5 read／native write，並檢查有無相同 inventory auth-denial cache 路徑；先真正 RED，再共用撤權，不能只隱藏一個按鈕或把一般 transport 錯誤當作撤權。保留未結算 write gate、fresh 授權恢復與一般 per-feature error 行為。

第二輪實作已將 M4 save／delete 拒絕導向共同撤權，8 個 mutation-denial 真正 assertion RED→GREEN；額外重現 inventory auth-denial 使用 cached hass.states 形成 legacy fallback，2 個真正 RED（另 3 個已先綠相鄰 probes，不算 RED）後修正 generation／cache／detail quarantine 及 retry-loop latch。普通 viewer 的 permission-reduced inventory、一般 transport 的原 fallback 行為均保留。完整各路徑與 owner／錯誤處理表見 `m5-t3-authority-route-audit.md`。

控制端以 REQUIRE_BROWSER=1 再跑 **128 pass／0 fail／0 cancel／0 skip**，Python **101**、Core 兩版各 **36**，production Python 無差異；見 `parent-authority-validation.json` 及 raw logs。這些是重審前回歸，不代替獨立 PASS。

後續獨立重審額外 18 個 authority-denial 案 PASS，卻重現另一個同根 ownership 缺口：hass setter 的 inventory identityChanged 僅比較 user.id。同帳號由 admin 降為 viewer 且 states 引用不變時，loaded-cache／late-inflight 兩案都維持 generation 1→1、inventoryReads=1，並 render ADMIN-ONLY-SENSITIVE-INVENTORY。手動 queueRefresh 的舊測試掩蓋此自動路徑；backend 實際區分 admin 全量與 viewer 可見 inventory，故不可視為一般 viewer 快取。

依反覆共享狀態漏點，已先與使用者討論架構。使用者選擇「統一 Card 授權 ownership，再完整驗證；不改後端、不部署」。核准方案詳列 plan 的 Authorized authority-ownership redesign；新實作與測試未完成前，不把既有 128 項綠燈當成這個缺口已修復。

目前完整獨立 SPEC 及品質／安全審查均 PASS；品質報告 `quality-review.json` 額外 22 個對抗探針通過。保留兩項非阻擋建議：C 檢視即時清單說明仍含舊確認文字，留待後續工作流切片統一；本機 Node 為 26.7.0，必須以精確 head CI 實跑 Node20。維持經雙審核的出貨 bytes，不為非阻擋文案改動重置審查邊界。Card 切片通過後，仍有靜音／恢復／人工解除／歷史及完整 M5 實機驗收未完成，Issue #6 必須保持 open。
