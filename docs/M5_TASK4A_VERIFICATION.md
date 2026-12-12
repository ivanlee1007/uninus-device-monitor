# M5 Task 4A 純政策基礎驗證（未接線）

**獨立 SPEC 及品質／安全審查均 PASS，沒有阻擋問題。此為未接線純函式工程切片；精確 head CI 仍須在發布提交後獨立查核，不代表功能／部署或完整 M5 完成。** 本切片只新增 `operation_policy.py` 及 `tests/test_operation_policy.py`；原有 runtime／API／Card 未修改，不代表靜音或人工結案已可操作。

## 已實作的純函數邊界

- 嚴格 policy／closure／internal source context schema、ID、UTC calendar／微秒與 60..604800 秒固定期限。
- scope OR 與 incident > device > rule 主因順序；source resolved > closure > snoozed > acknowledged > active，condition_status 保持獨立。
- closure 以 incident-ID map 關聯；新 close 只允許 active/condition_met，既有 closure 在 unavailable telemetry 時仍保留。
- rule retirement 只產生移除指定 rule mute 的 candidate；尚未接至共同 rule writer，不能宣稱刪除後防繼承已在 runtime 生效。
- current registry device ID 由未來 adapter 提供；None 是已確認無映射，不代替 registry failure。

## 獨立審查

SPEC 在 Python 3.11／3.14 各跑原 17 focused、118 全 suite、12 額外 adversarial；另以 1,200 組日期／期限案例驗證。品質／安全在兩版各跑 17 原 cases＋8 新 adversarial、Unicode／時間 oracle／aliasing 等檢查，均無 fail／skip。Gate 互有重疊，不相加為獨立案例總數。原始證據及 byte-preserved probe ZIP 見 `evidence/m5-task4a-20261019/`。

## 控制端實際重跑

| 邊界 | 結果 |
|---|---|
| 全部 pure Python | 118 tests OK、無 skip（新 module 17 methods；參數子案例不另加總） |
| Node／required owned Chrome | 163 pass、0 fail/cancel/skip |
| Core 2026.9.1／2026.10.2 | 各 36 OK、無 skip；只是舊 wire/runtime regression |
| Ruff active production/test code | `uvx ruff check custom_components tests` 通過 |
| 全 repo Ruff | 62 個既存 diagnostics，僅兩份已提交的 Task3 immutable evidence drivers，逐 bytes 等於 HEAD；不得改寫原證據掩蓋。實作者「全 repo 通過」需以上述範圍修正 |

持久化、clock rollback、CAS／request 去重、通知線性化／載入 gate、共同 writer rule retirement、原生 API、Card／完整 bridge 均是後續 4B–4D。沒有 HA imports／registration，沒有 device control；完整 M5、Issue #6、PR #13 Draft 與 live gates 仍未完成。
