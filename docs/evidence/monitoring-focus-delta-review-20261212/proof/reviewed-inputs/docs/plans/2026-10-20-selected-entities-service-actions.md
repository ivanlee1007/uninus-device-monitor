# 指定 Entity 與 HA service 告警 Implementation Plan

> **For Hermes:** Use subagent-driven-development；以行為 RED→GREEN 實作，整個可用交付切片才做聯合 SPEC→獨立 quality/security。不要逐 helper 重播舊基礎審查。使用者已要求開發，無需再問是否開始。

**Goal:** 管理者先保存監控 Entity 清單，能由 MQTT 等來源批次選入後逐項增修，並設定已存在的 HA service 告警；預設空白、後端權威、可重開／正常重啟保留。

**Architecture:** 擴充既有 source alerting document 至schema2，selection、rule binding及action owner共用既有guarded writer與source CAS revision，不增加Store。Card是整合設定的客戶端，管理清單對話框有獨立且明示的Save/Cancel，不依賴Lovelace Save。正常監控只查已選identity；全站候選僅在管理者明確開啟探索時建立。

**Tech Stack:** 現有 Python integration／HA AuthManager、ServiceRegistry與Registry／原生atomic GuardedStore；原bundled Card、Node DOM契約及owned Chrome；隔離Core2026.9.1、2026.10.2。

## 固定邊界

- 基準1742bf9；最新需求見 `../CURRENT_PRODUCT_GOALS.md`，取代舊全站／固定PN限制。原型確認、rule1h pause/clear及基本紀錄保留；manualclose、customTTL、進階歷史／匯出、M6延期。
- source保存schema2：原revision/rules/alerts/cooldowns，加 `monitoring:{confirmed:boolean,entities:[{key,registry_id,entity_id,tombstoned}]}`、`action_owners:{rule_id:user_id}`。schema2 rule加 `monitored_key:string|null`；null只容納未重新綁定的legacy設定，不可執行。
- schema1載入保留rules/history/cooldown，但轉為未確認、空清單、空action_owners；不猜測舊全站或YAML選取。所有既有action（含PN）需管理者重新save授權。遷移不改原生Store envelope版本或重建STOP framework。
- registered key使用 `registry:<literal registry id>`，只按registry ID解析；follow rename，不按cached entity_id認領replacement。state-only key由server建立 `state:<opaque id>`；觀察到刪除／registry身份衝突後tombstone，需明確移除／重新加入。state-only跨停機未觀察remove/recreate無穩定身份保證，介面需說明；不能把不明來源推定MQTT。
- selection-only save不刪除mute或history；影響的pending duration／generation失效，重新加入重新計時，保守保留cooldown。未選取的active歷史不能計入目前摘要或偽稱recovered。rule save/delete仍包含相同內容save退休mute。
- 管理／探索／驗證均需即時可信human admin驗證，先於資料／target查找。一般監控read只回傳selected且有HA read權限的資料；沒有admin全站特例。

## 凍結 WebSocket wire（本輪版本）

所有type前綴為 `uninus_device_monitor/`；省略HA通用transport id。拒絕extra keys，revision為bounded safe integer。失敗回傳原生error，不能回傳看似成功的空配置。

### 監控清單

- `monitoring` request只有type。response精確為 `{schema_version:2,revision,available,error,confirmed,entities}`。
- monitoring投影每列精確為 `{key,registry_id,entity_id,name,device_id,source_domains,missing,disabled,tombstoned}`；registry_id/device_id可null，其他布林嚴格typed。name為bounded text，source_domains為sorted unique字串array。entity_id為目前resolved ID或missing時last-known。非管理員不得從missing rows／總數洩漏不可讀項目。
- `monitoring_catalog` request可帶 `{catalog_id,cursor}`；第一次都省略。response精確 `{catalog_id,rows,total,next_cursor,complete}`，rows同上述九欄。catalog_id為短期、principal-bound、immutable server快照；cursor為opaque string或省略，next_cursor為string|null。page size200，最多5000列，最多每principal兩個catalog，TTL300秒；超額整份明確拒絕，不能截斷冒充全部。只有此明確admin探索可列全站候選。前端讀完所有頁、程式核count===total且complete，才允許來源全選；來源分類與搜尋在完整catalog上本機做，不再加第二種分頁API。
- `source_domains`只用該entity.platform與其config_entry.domain，不採device-wide來源聯集，不比entity_id前綴；MQTT匹配literal mqtt。state-only未知來源可手動選，標示無法可靠分類。
- `save_monitoring` request `{expected_revision,entity_keys,catalog_id?}`；保留既有key不需catalog，新加入key必須由server catalog解析並在save重新驗證。caller不得送registry row／confirmed／owner。重複或超額整份拒絕。一次原子source save、revision+1、confirmed=true；回傳同monitoring snapshot。錯誤／衝突保留draft與最初revision；Cancel零write。
- 既有inventory response **維持schema2原shape**，不偷偷增加metadata；新selection資訊全部走monitoring。inventory request新增可選entity_ids作縮小集合，device/area/label也只能縮小；無scope、未confirmed、empty或error一律不擴大成全站。selected-only lookup後先權限再metadata/state，state用get而非async_all；同device未選siblings不回傳，orphan照常。健康service也不能繞過scope。

### 規則與 service

- admin `alerting` public snapshot升schema2，精確八欄 `{schema_version:2,revision,rules,alerts,available,error,action_mode:"registered_services",authorized_rule_ids}`；不再用舊allowed_actions假裝僅PN。owner ID不暴露。authorized_rule_ids表示有保存的delegation，執行前仍查當前Auth。rules為現有十二欄加monitored_key；alerts保持原欄位，reason可增加not_monitored/source_identity_changed。歷史必須明示停用／未監控，不影響目前總數。
- `save_rule`／`delete_rule`保留現有request外層與CAS。新rule傳monitored_key，backend解析authoritative entity_id；caller不能指定owner。若兼容舊十二欄rule，僅可從當前selected identity精確解析並補key，不能自動新增監控來源。source snapshot v1可被新Card當舊版唯讀歷史兼容解析，但不得由未知monitoring狀態開放新設定或fallback全站。
- `action:null`仍代表無通知。action非null精確 `{service,target,data}`，可兼容舊缺target為{}；default PN。target為原生HA target schema允許的keys（不自造只有entity_id的限制），不得與data重複同key。static JSON必須finite／bounded（16KiB、depth8、512nodes），不加入Jinja執行引擎、不自動插值；不可沿用URL禁令阻擋合法service參數。
- `action_services` admin request只有type。response `{services:[{service,name,description,fields,target,schema_checked,supports_response}]}`；service為domain.service，name/description為bounded text，fields/target為bounded JSON metadata，supports_response為none/optional/only，schema_checked為boolean。只列當下registered services；metadata是說明，不是validation。
- `validate_action` admin request `{action}`，response `{valid:true,schema_checked:boolean}`；不合法回原生error。執行registered service的實際schema於data/target merged copy，只做驗證不呼叫handler；沒有schema時誠實只可結構驗證。rule save重驗，不依賴先前validate。
- dispatch必須fresh查stored owner active/non-system/admin、目前source identity/generation、lifecycle、service存在、policy gate，並以 `Context(user_id=owner)`交給原生blocking async_call、正確target/response模式與原有timeout。不能自動重試未知結果，也不能把handler完成當物理設備成功。
- **實際舊路徑把source.lock持有到await dispatch完成。generic script可能回呼本整合而死鎖；本輪必須用最小兩階段handoff修正。** durable intent與最終policy/generation檢查仍有效，但等待外部handler完成不能持source鎖。最後handoff前重驗、completion重新取得鎖且只結算同一incident/attempt，不能蓋掉期間的rule/selection變更。已交出去的外部call不能撤回，UI/文件不可承諾可取消。
- 新endpoint denial用unauthorized；CAS用conflict，catalog過期catalog_expired，target消失／身份改變selection_changed；其他validation／storage錯誤沿用現有sanitized error習慣，禁印service資料或憑證。

## Task 1：後端端到端（單一backend owner）

**Files:** `alerting.py`, `alerting_ha.py`, `inventory_ha.py`, `inventory.py`, `sensor.py`, `__init__.py`, `const.py`；需要時新 `monitoring.py`, `monitoring_ha.py`, `action_services_ha.py`。既有operation adapters只在source schema2相容確有需要時最小修；GuardedStore基礎不改。Python tests／fixtures同owner。

依序每個真行為test→跑出指定assertion FAIL→最小實作→同test GREEN：

1. 新安裝及v1 migration不先全站inventory、不eval/action；範圍保存／取消／衝突／重載。
2. 真Registry來源MQTT跨domain、排除假名稱與共享device非MQTT sibling、所有頁精確選入／細修；defaultempty／filtered reads不枚舉全站。
3. rename、missing、same-ID replacement、orphan／state-only tombstone，權限交集與健康／摘要範圍。
4. 規則綁定僅限scope；移除與已await intent/auth/policy交錯阻止過期handoff，重新加入重新duration，history未偽resolve；保留pause語義。
5. 實際註冊的PN／script／notify樣測試handler與response-only handler，save/validate/catalog/cancel零call，真正dispatch取得正確data/target/Context，撤權／不存在／schema錯誤無call。
6. handler回呼scope/rule管理能完成、而不是15秒超時死鎖；source更改期間舊completion不能污染新rule/incident。

原生command：`uv run --no-project --offline --python 3.14 --with homeassistant==2026.10.2 python -m unittest ... -v`，同套再跑2026.9.1。NODE明確指定owned node；PYTHONPATH含repo/tests/tests/ha_framework，TMPDIR/TEMP/TMP指owned managed scratch。每階段執行前保留source+test完整bytes、command、rawlog／exit；fixture錯誤不算RED。

舊fixture若假設implicit global monitoring，改為明確選定的初始schema2 fixture、保留原安全assertions／revision意義；不得加入production測試特例、ImportError fallback或修改immutable證據。parent新 `test_monitored_scope.py`尚未有business RED，需先修實際Registry fixture，不能引用其timeout當新行為失敗。來源root `monitor-scope-empty-check-uay5h_tu`已標記未完成fixture、終止owned child。

## Task 2：出貨Card工作流程（file-disjoint frontend owner）

**Files:** 僅 `www/uninus-device-monitor-card.js`與新dedicated JS/HTML tests；舊JS fixture如需適應新合法read，要明確route，原assertions保留。不寫Python／CI／package metadata。

每個行為RED→GREEN：初始empty/admin入口與nonadmin指引；catalog全頁與MQTT來源選入、手動增刪、Save/Cancel/重開；dirty draft不被poll/rerender重建，固定初始revision；selected-only rule picker；registered service picker與一份target/data來源、明確opt-in、Save/重開、validation零執行。所有new promises/read/write加入既有共同authority epoch、permission denial、pending-flight fencing；late catalog/service/save結果不得跨角色／scope/disconnect復活。monitoring讀失敗／不支援不能global或legacy fallback；一般inventory只在已確認authority內顯示。native controls沒有載入時以明確bounded JSON fallback，不渲染兩份target。

Node跑新file與現有主入口；Chrome用owned profile/required browser，測430/1920寬、long IDs、dialog keyboard/scroll/nooverflow。不要把synthetic native-control event fixture叫作真HA frontend驗收。

## Task 3：整合／審查／交付（parent）

兩邊完成後先hash凍結，真正出貨Card payload→registered Core/Auth/ServiceRegistry→Store readback的bidirectional bridge驗scope Save及service Rule Save，涵蓋取消／CAS／權限／遲到結果。之後一次JOINT SPEC、另一位quality/security及回歸；source/schema共同修改必須整體review，不讓implementer自審代替。

最終全matrix只在共同候選凍結後做：pure3.11/3.14、native兩Core、Node+required Chrome、active Ruff／translation／syntax／diff。不要因測試fixture或CI環境問題重寫產品安全邊界。backend/JS同步前不跑混合WIP的完整native橋接suite冒充final。

parent才決定已授權GitHub draft更新；不自動merge/release或部署至未授權主機。**2026-10-21進度：新版隔離 `.223` 部署／重啟及臨時fixtures完整實機驗收與清理已獲使用者明確授權，d625459部署與重啟已完成，不再等待同一授權。** Task1／2及整份候選SPEC／獨立quality／出版核對／該head遠端CI已完成；目前只接續實機發現的搜尋焦點最小修補、受影響delta審查／新head驗證、剩餘使用流程及清理。舊1742驗收與其已清理fixtures不充當本輪AQ8實機證據；不重做未變基礎、不追加延期功能，禁止正式 `.222` 與實體設備操作。
