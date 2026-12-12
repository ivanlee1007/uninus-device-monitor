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