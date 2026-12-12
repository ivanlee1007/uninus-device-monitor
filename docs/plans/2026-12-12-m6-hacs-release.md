# M6 — HACS 發行準備計畫（2026-12-12）

**方向：用戶選定「M6 HACS 發行準備（release artifact、gates；外部副作用逐項報備）」。**
現況盤點：manifest/const/pyproject/card 四處版本一致 0.6.0（`tests/test_version_contract.py` 契約）；`hacs.json` 已有（render_readme、最低 HA 2026.9.1 錨定 ci.yml）；**無 git tag、無 GitHub release**——HACS 安裝链路缺 release artifact 為最大缺口；README 頂部仍為 M5 候選敘述需更新。

## 切片

### M6-1 版本與 packaging 契約（本地、無外部副作用）
- TDD：先把 `test_version_contract.py` _expect_ 升到 0.7.0（RED），再同步 bump `manifest.json`、`pyproject.toml`、`const.py VERSION`、card `CARD_VERSION`（GREEN）。
- 新增 release zip 組建腳本（`scripts/build_release_zip.py`）：zip 根＝`custom_components/uninus_device_monitor/…`（HACS custom integration 佈局），內含 manifest/const/www/tests 排除規則明確；輸出 sha256 供證據記錄。
- CI：ci.yml 加 zip 組建＋sha256 輸出 job（不发布）。

### M6-2 文件（本地）
- README：新增「安裝（HACS）／升級／移除／回滾」章節＋資源註冊 cache-busting 策略（resource URL 帶 `?v=<版本>`；升級後更新 query 或重加資源，並以 served-byte hash 核對）＋支援矩陣（實測 HA 2026.9.1／2026.10.2／2026.12.x）。
- 移除頂部過時 M5 候選敘述（PR#13 已合併）。
- `docs/M6_RELEASE.md`：發行證據索引（zip sha256、gate 結果、外部副作用報備記錄）。

### M6-3 乾淨實例 gate（本地隔離、無外部副作用）
- 隔離 HA venv（2026.9.1 pin；加測 2026.12.x 一輪）＋本機安裝 HACS（自 GitHub release 下載＝外部讀取，報備後執行）。
- 以 release zip 同 bytes 放入 custom_components → 依 README 註冊 resource → 建 panel dashboard → served-byte hash 核對＝zip 內 bytes。
- 移除演練：删 integration entry＋resource → 確認無殘留 entity/service/panel。

### M6-4 升級／回滾演練（本地隔離）
- 0.7.0 安裝後升級 0.7.1（fake bytes）→ manifest/resource query/served JS 版本一致；回滾 0.7.0 → 同核對＋無殘留。

### M6-5 发行（**外部副作用，逐項報備後執行**）
- 報備點：push tag `v0.7.0`＋建立 GitHub release（zip artifact）＋（可選）HACS 自訂 repository 指向。
- _release_ 後：乾淨實例經 HACS 真實安裝链路重跑 M6-3 gate（對真實 release）。
- 證據回寫 docs/M6_RELEASE.md；CI exact-head 綠後才标記完成。

## 邊界
- 不操作正式站 `.222` 或實體設備。
- 外部副作用僅限：GitHub tag/release 建立、HACS 上游 release 下載（讀取）。每一項執行前向用戶報備。
- 延期範圍（完整 M5 backlog）不因本計畫擴張。