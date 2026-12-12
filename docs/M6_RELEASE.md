# M6 發行證據（HACS release）

狀態：**準備中**（2026-12-12 用戶選定方向；發行執行屬外部副作用，逐項報備）。

## Release artifact

| 項目 | 值 |
|---|---|
| 版本 | 0.7.0（manifest／pyproject／const.VERSION／card CARD_VERSION 契約一致） |
| zip | `dist/uninus-device-monitor-0.7.0.zip`（23 檔、無 `__pycache__`／`.pyc`） |
| zip sha256 | `d2827f87deed2fca0ffdce5b719998101ac1832c2ae53827f4c66b4301c23eff` |
| 組建方式 | `scripts/build_release_zip.py`（CI job `release-zip` 同腳本產 artifact） |

## Gates

| Gate | 狀態 |
|---|---|
| 版本契約測試（RED→GREEN bump） | ✅ 2026-12-12 |
| Card 契約迴歸（0.7.0 bump 後） | ✅ card.test 零 ✖ |
| CI（含 release-zip job） | ⏳ 待 exact-head 結算 |
| M6-3 乾淨實例＋HACS 安裝 gate | ⏳ 待執行（HACS 上游 release 下載＝外部讀取，先報備） |
| M6-4 升級／回滾演練 | ⏳ 待執行 |
| M6-5 tag `v0.7.0`／GitHub release | ⏳ **外部副作用，逐項報備後執行** |
| release 後乾淨實例真實 HACS 链路重跑 | ⏳ 待 M6-5 |

## 外部副作用報備記錄

| 日期 | 動作 | 核准 |
|---|---|---|
| — | （尚無） | — |

## 邊界

不操作正式站 `.222` 或實體設備；完整 M5 backlog 不因本計畫擴張。
## M6-3 proxy gate 結果（.223 real-instance、2026-12-12）

**偏離記錄**：本地乾淨實例 gate 被主機能力阻塞——HA Core 拒绝 Windows 原生執行（"only supports Linux, OSX and Windows using WSL"）、WSL2 無 Hyper-V（HCS_E_HYPERV_NOT_INSTALLED，set-version 1 亦失敗）、無 Docker。用戶選定以 `.223:8123`（HA 2026.12.2）作 real-instance proxy gate。

| 項目 | 結果 |
|---|---|
| 0.7.0 bytes 部署 .223（manifest／const／www card 經 File editor） | ✅ bytes 與 zip 一致（370／604／136171） |
| served card sha256 == release zip card | ✅ `8d86686700e361fe…` |
| config entry load（REST flow create_entry） | ✅ state=loaded |
| integration runtime（WS inventory／alerting） | ✅ 活著（alerting rev 保存） |
| storage 随 entry 刪除保留（不刪稽核歷史） | ✅ rev 未重置 |
| 移除／重裝演練（DELETE entry → flow 重裝） | ✅ delete 200、create_entry 200、entry loaded |
| **移除後 runtime service 殘留** | ❌ **缺陷**：`evaluate_health` service 在最後 entry 刪除後仍註冊至重啟（`async_unload_entry` 無 `async_remove`；service 於 `async_setup` 註冊）——違反 M6「移除不遺留 runtime service」驗收；**release 前需修復 slice（TDD）** |

**方法學陷阱**：HA 2026.12 `/api/services` 回傳 **list**（`[{domain, services}]`）而非 dict；用 dict 解析會產生 false negative（本輪曾誤判 service 消失／存在）。

## M6-4 升級／回滾演練

⏳ 待執行（與 M6-3 殘留修復 slice 同批或之後）。
