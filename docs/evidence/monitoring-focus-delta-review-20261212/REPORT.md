# M5 commit d066f7d 獨立 delta 審查報告（監控搜尋失焦修補）

- 審查對象：`d066f7d2715f419f894c6bc7422e01798bddac47`（父 commit `d625459`），branch feature/m5-operations-workflow
- 審查日期：2026-12-12（Asia/Taipei）
- 審查方式：唯讀 repo + scratch 獨立 clone（`C:/Users/ivanl/AppData/Local/hermes/cache/scratch/m5-focus-delta-review/review-clone`）實際執行測試；未修改 repo、未 commit/push、未部署、未連 HA instance
- **裁決：PASS**

## 1. 修補正確性（card JS，+41 行）

两处变更，均為最小且針對性強：

### 1a. `_installMonitoringHandlers`（card JS ~L1299-1320）
- row checkbox 的 `change` 監聽從 `dialog._monitoringBound` early-return **之後**移到**之前**，並改用 per-node `input._monitoringBound` 標記冪等綁定。
- 原因正當：新的 render reconciliation（見 1b）會保留既有 checkbox 节点、同時插入新 filter 進來的 row；若維持舊的「dialog 層一次綁定」，新節點永遠不会有 listener。
- `owns()` 守衛（`_canAlert()` + draft identity + dialog identity + `!_scopeFlight`）完全保留；dialog 層 handler（search input、source、select/clear-source、cancel、save）綁定邏輯未動。XSS 面無新增：listener 只讀 `event.currentTarget.checked`。

### 1b. `_render`（card JS ~L1917, L1927-1952）
- 核心修補：`monitoringDialog` 條件移除 `background &&`。舊版只在 background（refresh）render 時保留 monitoring dialog 作為 form；一般 render（由搜尋 input 事件同步觸發）會走 `shadowRoot.innerHTML = markup` 整頁重建 → dialog 與搜尋框被銷毀 → 失焦。這正是實機發現的 defect。
- 新版在 `form === monitoringDialog` 時對保留的 dialog 做 in-place reconciliation：status 文字、select/clear/save/cancel 按钮文字與 disabled、`[role=alert]` 錯誤、`.catalog-list` 以 input id 為 key 做 diff（移除不在 wanted 的、同步 checked/disabled、用 `insertBefore` 維持順序）。搜尋框、dialog、list 節點全程保持 connected → focus 與游標自然保留。
- XSS 不變量：reconciliation 只從已 escape 的 `template.content` 复制 `textContent` 與 checked/disabled 布林值，無任何未 escape 的 innerHTML 注入。
- selection reconciliation／CAS／disconnect purge 不變量：`_saveMonitoring`、`_ownsAuthority`、draft purge 路徑均未改；denial 測試（見 2）驗證撤權後 draft purged、editor 移除、舊節點 disconnected、不復活。
- 細微語意確認：`dialog._catalogComplete = draft.complete` 只在首次綁定設定，與舊版行為等價（draft.complete 在 catalog 載入後固定）；row 綁定冪等標記避免重複 listener。未發現回歸風險。

## 2. 測試真實性（tests/card.selected-scope.browser.test.cjs，+34 行）

新增斷言使用 **CDP `Input.dispatchKeyEvent`（含 text/unmodifiedText）與 `Input.insertText`** — 真實可信鍵盤事件，非合成 `dispatchEvent`：
- 測試自身驗證可信度：capture 的 input 事件斷言 `trusted:true`；blur listener 記錄 `isTrusted`。
- 逐字輸入 `sensor` 六字元，**不 refill、不 refocus**；每字斷言：無 blur、focus 保留、`sameInput`/`sameDialog` 節點 identity、dialog 仍 open、value 累加、caret=index+1、rows=1、事件數遞增。
- index===2 時注入 `hass.states` 變化觸發背景 refresh（重繪情境）。
- 零匹配字元 `z` → rows=0、bulk 按鈕顯示 0；可信 Backspace 還原；**游標middle insertion**（ArrowLeft + `X`）斷言 `sensoXr`/caret=6 — 這直接檢驗游標不跳到結尾。
- Cancel → 零 writes；重開後 source filter／checkbox focus 連續性／clear/select-all 計數。
- Save payload 精確斷言：`expected_revision:0`、`entity_keys:['registry:opaque']`、`catalog_id:'browser-cat'`（CAS 不變量）。
- 撤權情境：mock `callWS` 對 alerting 拋 unauthorized → 斷言 draftPurged/editorPurged/oldDisconnected/focusPurged/privatePurged/notResurrected/writes=1。
- harness 模式與既有 card.geometry.test.cjs 一致（同一 Chrome spawn + DevToolsActivePort + CDP connect 模式）。
- **偽造通過可能性：已排除** — 見第 3 節 RED 實測，舊 JS 下測試在第一個字元即失敗。

## 3. RED 驗證（實際執行）

環境：Node v26.12.1（`C:/Users/ivanl/AppData/Local/hermes/tools/node-26.12.1-win32-x64/node.exe`）、Chrome `C:/Program Files (x86)/Google/Chrome/Application/chrome.exe`、`REQUIRE_BROWSER=1 BROWSER_PATH_ONLY=1`、TMPDIR/TEMP/TMP 指向 scratch 隔離目錄、`--no-sandbox --headless`。

### RED（父 commit JS + d066f7d 測試）
```
git checkout d066f7d^ -- custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js
# 工作樹 blob sha256 = 123074169af2... 與 git blob b0df19a 內容一致（已核對）
node --test tests/card.selected-scope.browser.test.cjs
→ tests 2, pass 0, fail 2
```
- 失敗斷言：`trusted character 1 must not blur the native search`（actual: `[{trusted:true, related:null}]`, expected `[]`）— 與 defect 描述完全吻合（原生搜尋框在重建時發出可信 blur）。
- 第一次 RED run 的 430px 遭遇 `EBUSY: DevToolsActivePort` harness 啟動 race（Node/Chrome 啟動競態，非行為斷言）；以 `--test-name-pattern='430px'` 重跑 → 同樣真實斷言失敗。**兩個寬度皆 RED 成立。**
- 此 EBUSY race 與實作者 REPORT.md 記載的 `green-final`/`browser-final` harness 競態同類，屬環境偶發，不影響裁決。

### GREEN（d066f7d JS + d066f7d 測試）
```
node --test tests/card.selected-scope.browser.test.cjs
→ tests 2, pass 2, fail 0（跑了兩次，均通過）
node --test tests/card.geometry.test.cjs
→ tests 3, pass 3, fail 0   （browser 合計 5，與 evidence "browser: 5" 一致）
node --test tests/card.test.cjs tests/card.selected-scope.test.cjs
→ tests 192, pass 192, fail 0（與 evidence "contracts: 192" 一致）
```

### Native bridge（核對 evidence "23+23"）
```
uv run --no-project --offline --python 3.14 --with homeassistant==2026.9.1 python -m unittest \
  test_selected_scope_card_wire test_rule_notifications_card_wire test_card_operations_bridge
→ Ran 23 tests ... OK
uv run ... --with homeassistant==2026.10.2 ... → Ran 23 tests ... OK
```
（PYTHONPATH 指向 clone 的 repo/tests/ha_framework；在 clone 執行，未寫 repo。）

## 4. 範圍審查（docs/README）

無不實聲明、無範圍擴張：
- README.md L3：「三項已實作並完成隔離審查／CI，但**完整實機驗收尚未完成**」；L9：「**不是已完整實機驗收版**…修補工作樹不等於已部署候選，舊 CI 不批准新 bytes。PR#13 維持 Draft，不操作正式站或實體設備。」
- docs/SELECTED_MONITORING_DEVELOPMENT.md L10：「這些是修補工作樹證據，**尚待獨立SPEC→quality delta審查與新 exact-head CI；不是已部署／實機通過聲明**。」（即本審查要補的缺口，記載誠實）
- docs/CURRENT_PRODUCT_GOALS.md L55：「尚待獨立 delta 審查、更新 exact-head CI及部署後實機重驗，不能以舊 head 全綠批准修補。」
- README inventory 段落改寫描述的是 e595b35 已實作的 backend 行為（inventory 只投影已保存監控集合），屬文件對齊，非新範圍聲明；deferred 項目（設備/incident scope、TTL、人工結案等）仍留在 backlog，PR#13 維持 Draft。
- docs/plans/2026-10-20 僅追加 2026-10-21 進度注記（已授權 .223 部署、目前進行焦點修補），無範圍擴張。

## 5. Evidence 核對（docs/evidence/monitoring-focus-20261021/）

- `proof.zip` sha256 = `fe5c589a...e4ef`，與 index.json `proof_archive.sha256` **一致**。
- zip 內全部 **67 個 members** 逐一 sha256 核對 index.json 声明值：**67/67 一致，0 不符**。
- `reviewed-inputs/` 中 card JS（`b6aaa845...`）與 browser 測試檔（`96799999...`）雜湊與 d066f7d committed blob **逐字节一致**（RAW match）。
- README.md／docs/ROADMAP.md 的 reviewed-inputs 雜湊（`93ff784b...`／`3f34a788...`）為 CRLF 工作樹版本；commit 後 blob 為 LF 正規化版本，**LF 正規化後內容逐字節一致**（已實測）。index.json `publication_equivalence.documentation` 已明確 declare「any canonicalization is CRLF-to-LF only」，且 card JS 受 `.gitattributes` `-text` 位元組preserve 保護 — 声明與事實相符。
- `exact_index_tests` 宣稱：contracts 192（實測 192/192 ✓）、browser 5（實測 geometry 3 + selected-scope 2 = 5 ✓）、native 2026.9.1 與 2026.10.2 各 23（實測各 23/23 OK ✓）。
- `author/final-summary.json`  honestly 保留中間失敗（red/red-keyboard/green/green-3/green-final/browser-final 的 rc=1 與 EBUSY 競態），final gates（contracts-final、browser-final-2、browser-final-unset、native-final×2）均 rc=0。RED 證據（red-blur、red-final-baseline-replay）與我方獨立 RED 結果一致。
- index.json `status` 字段誠實記載 pending 項目（exact-head CI、.223  redeploy、cleanup），無 overclaim。

## 6. 發現彙整

| # | 嚴重度 | 發現 |
|---|--------|------|
| 1 | info | RED 首跑 430px 遇 EBUSY DevToolsActivePort harness 啟動競態（環境偶發，重跑即得真實斷言失敗）；與實作者證據中記載的同類競態一致，非 commit 缺陷 |
| 2 | info | README.md／docs/ROADMAP.md committed bytes 為 LF，evidence reviewed-inputs 記錄的雜湊為 CRLF 工作樹版本；內容 LF 正規化後一致，且 index.json 已 declare 此 canonicalization |
| 3 | info | row checkbox 綁定改為 per-node 冪等標記是 reconciliation 保留機制的必要配套，邏輯正確；建議未來（非本 commit 義務）於 reconciliation 區塊加註釋說明 per-node flag 與 dialog flag 的分工 |

無 blocking 問題。

## 裁決：**PASS**

修補最小且正確地修復了 authoritative/一般 render 重建導致的搜尋框失焦（保留 dialog/搜尋框/list 節點 connected，in-place reconciliation 同步依賴狀態），未觸及 selection reconciliation、CAS、disconnect purge、XSS escaping 等不變量；測試為真實可信鍵盤事件且經獨立 RED 驗證（父 commit JS 下兩寬度均失敗於 blur 斷言）；docs 無不實聲明或範圍擴張；evidence 67/67 雜湊核對一致、測試計數（192/5/23/23）全部實測吻合。
