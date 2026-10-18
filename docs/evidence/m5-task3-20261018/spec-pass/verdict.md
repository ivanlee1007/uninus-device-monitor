# Independent SPEC：PASS

候選 Card SHA256：`67a8b39eb56217d3d346a5d36bf7ed0f2de987c138dba81d8f39555caba997f1`。未發現阻擋 Task3 SPEC 的問題；可交接獨立 quality/security review，並非 commit、發布或 live HA 驗收批准。

## 實際獨立重跑

| Gate | 結果 |
|---|---|
| 原始 authority probes（只更換副本輸出位置，原斷言不變） | 75/75，0 skip |
| 原始 public pre-config M4 denial reproducer（五種 envelope） | Node 5/5、獨立 Chrome 5/5，0 unhandled |
| 原始 immutable initialization HTML | Chrome 4/4；config/hass 兩順序 × generic/unknown_command 保留安全 legacy |
| repository 完整指定入口：`REQUIRE_BROWSER=1 node --test tests/card.test.cjs tests/card.geometry.test.cjs` | 163/163，fail/cancel/skip 全 0 |
| repository public initialization matrix | Node 34/34、Chrome 34/34，0 unhandled |
| 本次另寫、未引入新增 repository initialization 測試的 adjacent probes | Node 27/27、Chrome 27/27，0 unhandled |
| 本次獨立 queue/direct/deferred controlled-timer probes | 7/7，0 skip |
| pure unittest | 101，OK，0 skip |
| 實際安裝 Core 2026.9.1 | 36，OK，0 skip；含 5 個 actual registered bridge captures |
| 實際安裝 Core 2026.10.2 | 36，OK，0 skip；含 5 個 actual registered bridge captures |

各表列 gate 有重疊，未合併成虛增獨立測試總數。所有瀏覽器均為本次自有隔離 headless Chrome profile；Core 為 offline isolated ActiveConnection/AuthManager/Store/native wrapper → actual shipped Card handler，不是 live HA。

## 原 blocker 與 readiness 路徑

原始 exact public 路徑：fresh Card → admin hass → mount → `/alerting` authoritative rejection → event loop → first setConfig。原 5 個例外案例現皆通過，並非跳過 M4：實際 pre-config M4 request 仍有執行、拒絕仍建立 denial latch 與 legacy quarantine。缺 config 時沒有 inventory request/timer/loading/generation 推進；首次 config 後恰一個 ordinary replacement inventory。permission-reduced empty inventory 合法，generic failure 不得恢復 private `hass.states`，inventory 自己拒絕則 latch 阻止重試。

原始 denial envelope：unauthorized、forbidden、nested forbidden、home_assistant_error/Unauthorized、nested native。

實際 source 邊界：
- `custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js:150-164`：initial-scope binding 只排除 scope，逐一比較 captured primitive；不清除已存在 denial／unsafe legacy。
- `:225-227`, `:252-276`：public pre-config M4 仍可讀並經 authoritative error mapping 處理。
- `:406-417`：共同 denial 路徑可排 ordinary replacement read，不繞開 readiness。
- `:832-844`：共同 `_inventoryReady` 及 queue prereq guard，單一 pending intent。
- `:855-870`：deferred epoch/generation 與 direct loader generation/readiness guard，早於 config payload／fallback dereference。
- `:879-909`：await/catch/finally 沿用 generation/authority quarantine；inventory own denial 不造成 loop。

獨立新增 27 cases：五 envelopes × 首次 configured ordinary inventory 的 empty/generic/denied 三結果；六種 pre-config real boundary（same-ID demotion/promotion、user、transport、observed disconnect/reconnect、DOM detach/remount）× fresh-empty/generic-fail。檢查沒有 early inventory、無 viewer privileged request、初次 config 不重啟 unsafe legacy、沒有 stable-assignment loop。

獨立 7 stage probes：none/hass-only/config-only 三種 prereq 狀態下反覆 queued/direct load 不做工作；完成 prereq 後只讀一次；舊 generation direct 不恢復 intent；scope/transport/observed-reconnect/DOM lifecycle 後，實際捕獲的舊 timer callback 重複執行也不能新增請求或改 generation。

其餘舊 role/inflight/shared denial/native unsettled-flight/schema/native response/terminal resolution/randomness/focus-buffer-scroll gates 都透過原 authority probes、完整 Node 與兩個 pinned Core 重跑。未削弱舊 assertions，未直接呼叫 denial 方法代替原 public reproducer。

## Browser 與範圍

36 geometry profiles（1920/3840/430），所有 measured overflow 0，最小 action 92×44。各寬保留同一個 native form/input、焦點、不完整 number buffer；可續打 `-5`，scroll 650→650，rebound click 正常。

`git diff aa63a6a -- custom_components :!custom_components/uninus_device_monitor/www` 為 0 bytes；`git diff --check` exit 0。既有 dirty parent status 未變。原始 authority source/result/HTML/Chrome evidence 加原 adjacent source/result/HTML/Chrome evidence 八份 hash 前後相同；候選 Card hash 前後相同。

只建立新 scratch driver/probe/HTML/JSON/log/profile/screenshot 與本報告，沒有修改 repository source、tests、CI、docs 或既有 evidence。沒有 backend/config/device/credentials/user browser/network 操作，沒有 commit/push/deploy。

## 證據

本目錄 `summary.json`、`node.log`、`original-authority-results.json`、`original-adjacent-results.json`、`original-adjacent-chrome.json`、`immutable-original-initialization-chrome.json`、`matrix-{node,chrome}.json`、`independent-{node,chrome}.json`、`independent-readiness-stages.json`、`core-{2026.9.1,2026.10.2}.log`、`bridge-{2026.9.1,2026.10.2}/`、geometry JSON/PNG。

注意：本次沒有重建舊 production 版本來重新產生 RED；保留原先真實 RED evidence，本次獨立重跑其 exact 原始 reproducer 驗證目前已 GREEN。Core fault-injection 的 Unauthorized／conflict／storage diagnostics 是 passing tests 的預期輸出，不是執行 blocker。
