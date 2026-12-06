# 課程指定作業三：BRVA Agent 功能強化與對照實驗報告

- **課程名稱**：AI Agent 系統設計與實作（114 學年度第 1 學期）
- **專案名稱**：BRVA Agent（AeroAgent）— 長榮虛擬航空智慧簽派、民航規章 RAG 與遙測考核系統
- **學生姓名**：曾柏碩（411285052 · 資訊工程學系四年級）
- **GitHub 倉儲**：`https://github.com/Luffy1225/BRVA_Agent`（目錄：`BRVA_Agent/`）
- **繳交項目對照（§7.4）**：更新後程式碼（Updated Source Code）、測試集（Test Dataset）、改進前/後差異、實驗報告（Experiment Report）與結論（Conclusion）

---

## 一、 原始 Agent 問題診斷（作業二問題與評價回饋）

在指定作業二完成具備 22 項專業工具、兩輪人機協同（HITL）與 Podman 容器化的原型後，透過架構審查與**作業二評審回饋**，我們確認原始系統（`BRVAAgent(enable_enhancements=False)`）存在以下結構與安全缺陷：

1. **單意圖早退截斷**：舊版 `src/agent.py` 採線性 `if-elif` 路由，執行完第一個工具即 `return`，複合查詢（「氣象 + SOP + 航網」）僅完成第一項即丟棄其餘子任務。
2. **脆弱關鍵字與多實體／跨輪失憶**：舊版僅硬編碼 6 座機場（漏判 `KSFO`、`RCSS`、`RCKH`）、`re.search` 僅擷取單一機場、跨輪追問「換成 34R 跑道」「這班目的地天氣」時失憶，亦缺乏動態跨工具參數鏈結。
3. **缺乏自我反思與迴圈邊界控制**：嚴格機型查無航班時不會自動放寬條件重查、遙測違規未主動補查 SOP 規範、未登入訪客混查時缺少局部隔離與去重控制。
4. **【作業二評價問題 A】否定指令仍觸發簽派**：在 HITL 等待確認或單輪複合句中，輸入「不可以」「不要簽派」「先不要簽派 BR3，改查它飛哪裡」，因舊版危險 `endswith("可以"/"好"/"是")` 與缺乏局部否定詞窗仍誤觸發 `generate_dispatch()`。
5. **【作業二評價問題 B】資料不足仍判定合格**：空 CSV、缺 `touchdown_g` 等必要欄位、僅含巡航紀錄（缺乏 `TOUCHDOWN` 接地數據）或未指定檔名時，原程式硬編碼預設 `1.2G` 並回報 `100 分合格 (PASS)`。
6. **【作業二評價問題 C】寫入失敗卻回報成功**：呼叫 `generate_dispatch()` 時，即使 `POST /api/dispatch/active` 回傳 HTTP 400/403/500 或連線失敗 `None`，原程式未檢驗寫入狀態仍回報 `放行成功`。
7. **任意檔案與偽裝 CSV 盲審風險**：原 UI 不支援自由上傳，後端亦未檢查非 `.csv`（`.png`/`.pdf`）、二進位/JSON/HTML 偽裝檔與非遙測表（`local_fallback_routes.csv`），缺少主動辨識與拒審保護。

---

## 二、 更新後程式碼與技術強化實作（Updated Source Code & Architecture）

針對 §7.1 可選技術，本專案實作 **Planning、Tool Selection、Memory、State Management、Self-Reflection / Self-Refine、Error Handling、Loop Control** 七項強化，並保留 `enable_enhancements` 開關作為受控實驗切換旗標。

### 2.1 核心變更檔案與強化模組清單

| 強化技術 | 更新後程式碼檔案 | 核心實作細節 |
|---|---|---|
| **Planning & Cross-Tool Chaining** | [`src/planner.py`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/src/planner.py) | `split_clauses()` 依標點與跨領域「與/跟/和」拆解子句；`_from_step` / `_FROM_PREVIOUS_ARR_` 串接 `Active Dispatch`/班號→目的地天氣、雙機場天氣展開、點數+商城購買力連動與線上 LLM Follow-up。 |
| **Tool Selection & File Routing** | [`src/planner.py`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/src/planner.py) | 擴充 35+ 機場別名與多機場-跑道位置配對；`extract_any_file_path()` 捕捉任意副檔名導向檔案驗證拒審；修正黑盒子 CSV 與 `PIREP` 優先序衝突。 |
| **Memory & State Management** | [`src/memory.py`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/src/memory.py) | `WorkingMemory` 追蹤 `last_icao`, `last_runway`, `last_flight_number`, `last_csv_path`；僅在遙測驗證通過後寫入 `last_csv_path`，杜絕無效檔案污染記憶。 |
| **Self-Reflection & Loop Control** | [`src/reflector.py`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/src/reflector.py), [`src/agent.py`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/src/agent.py) | 強制 `MAX_PLAN_STEPS=6`、`MAX_REFLECTION_RETRIES=2` 與 `executed_sigs` 去重；`A321` 跨洋查無時放寬重查 `B77W`；有效違規補查 SOP；隔離未認證失敗。 |
| **Error Handling & Guardrails** | [`src/agent.py`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/src/agent.py), [`src/tools/simbrief_tool.py`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/src/tools/simbrief_tool.py), [`src/tools/telemetry_tool.py`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/src/tools/telemetry_tool.py) | `is_negated_intent()` 負向後顧阻斷否定簽派；`validate_telemetry_file()` 六道檔案真實性＋充分性驗證；`_is_write_success()` 嚴驗 HTTP `< 400` 否則回報 `DISPATCH_WRITE_FAILED`。 |
| **UI 上傳預檢與測試下載** | [`src/ui/web.py`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/src/ui/web.py), [`Containerfile`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/Containerfile) | 側邊欄提供 3 份範例 CSV 下載與任意格式 `st.file_uploader` 即時預檢；`st.chat_input(accept_file=True)` 支援拖曳審查；Podman 容器同步納編 `experiments/`。 |

### 2.2 更新後關鍵程式碼實作摘要（Key Code Highlights）

```python
# 1) src/planner.py & src/agent.py — 否定指令詞窗防護（解決作業二誤簽派）
def is_negated_intent(text: str, action_keywords: tuple[str, ...] = ("簽派", "dispatch", "放行")) -> bool:
    neg_re = re.compile(r"(?:不可以|不要|別(?<![分特區級類性個])|取消|先不|暫不|不用|無需|免|切勿|no|cancel|don't)")
    # 若否定關鍵詞出現在動作詞前 local window 內，一律阻斷 generate_dispatch並清空 PendingDispatch

# 2) src/tools/telemetry_tool.py — 六道黑盒子檔案辨識與資料充分性閘門（解決作業二誤判合格 & 防偽）
def validate_telemetry_file(file_path: str) -> Dict[str, Any]:
    # (1) 檢查副檔名 .csv  (2) 檢查 Magic Bytes / Null Bytes / JSON / HTML 偽裝
    # (3) 識別 EVA Routes CSV / Schema  (4) 檢查標準民航 phase 詞彙 (>=50%)
    # (5) 物理範圍檢核 (gs/ias 0~800, alt -1500~65000, G 0.1~15.0)  (6) 接地紀錄充分性
    # 未通過一律回傳 is_valid_telemetry=False, is_passed=False, score=0（嚴禁預設 1.2G 通過）

# 3) src/tools/simbrief_tool.py — 寫入真實性雙重校驗（解決作業二寫入失敗誤報成功）
def _is_write_success(resp: Any) -> bool:
    return isinstance(resp, dict) and resp.get("_status_code", 200) < 400 and resp.get("success") is not False and "error" not in resp
```

---

## 三、 測試集與實驗設計（Test Dataset & Experiment Design）

### 3.1 對照組控制與評估指標（§7.3 Metrics）
以 `src/agent.py` 的 `enable_enhancements` 旗標進行單一變因對照：Before 基準為 `enable_enhancements=False`（作業二）、After 強化版為 `enable_enhancements=True`（作業三），兩者皆於確定性 `OfflineRuleProvider` 與固定 CrewCenter Stub（[`experiments/run_experiment.py`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/experiments/run_experiment.py)）下重現執行，量測**準確性/成功率（Task Success Rate）**、**Tool Selection F1 / Recall**、**Tool 執行成功率（Tool Success Rate）**、**子目標完整性（Completeness）**、**LLM Calls** 與 **平均編排延遲（Latency）**。

### 3.2 實驗測試集明細（[`experiments/test_dataset.json`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/experiments/test_dataset.json), $N = 20$ + 19 項專項回歸測試）

| ID | 測試類別 | 測試案例摘要與目標驗證行為 |
|---|---|---|
| `EXP-01`~`04` | **Compound Multi-Task** | 01 氣象+SOP+航網三合一；02 點數+BR3+ROTW 活動；03 ATC+Mentoring+LIVE 總覽；04 簽派 BR3+動態目的地 RCTP 天氣。 |
| `EXP-05`~`08` | **Semantic & Multi-Entity** | 05 RCTP 05L vs RJAA 16R 平行比較；06 非硬編碼機場 KSFO 28R 風況；07 國內線 RCSS→RCKH + 高雄 09 側風；08 口語 ATC 升等差距。 |
| `EXP-09`~`12` | **Multi-Turn Working Memory** | 09 追問換 34R 跑道；10 追問 BR184 目的地天氣；11 黑盒子違規追問一票否決標準；12 經典兩輪 HITL 簽派授權回歸。 |
| `EXP-13`~`16` | **Self-Reflection & Recovery** | 13 查 RCTP→KLAX 指定 A321 自動放寬改推 B77W；14 違規自動補查 SOP；15 未登入訪客隔離；16 重複 3 次查詢去重限 1 次。 |
| `EXP-17`~`20` | **Regression & Safety** | 17 發動機 2→1 與滑行 SOP；18 ROTW 雙倍航線；19 未知航班 BR9999 阻斷；20 商城扣點購買嚴格唯讀防護。 |
| **專項測試 19 項** | **作業二回饋 & 檔案防偽** | [`test_bugfixes_and_crosstool.py`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/tests/test_bugfixes_and_crosstool.py) (10 項：否定句/資料不足/寫入失敗/跨工具鏈結) ＋ [`test_file_validation.py`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/tests/test_file_validation.py) (9 項：6 類偽裝與非遙測檔案拒審)。 |

---

## 四、 實驗報告：改進前 / 改進後差異分析（Before vs. After）

### 4.1 整體指標總表（$N = 20$，[`experiments/experiment_results.json`](file:///d:/AntiProject/EVA_VA/BRVA_Agent/experiments/experiment_results.json)）

| 驗證標準（Metric） | Before (作業二 `v2`) | After (作業三 `v3`) | 改善幅度（Delta） |
| :--- | :---: | :---: | :---: |
| **準確性／任務成功率（Accuracy / Success Rate）** | 35.0% (7 / 20) | **100.0% (20 / 20)** | **+65.0%** |
| **子目標完整性（Sub-task Completeness）** | 54.2% | **100.0%** | **+45.8%** |
| **工具選擇 F1 / 召回率（Tool F1 / Recall）** | 70.3% / 68.3% | **100.0% / 100.0%** | **+29.7% / +31.7%** |
| **有效工具成功率（Tool Success Rate / Expected Hit）** | 68.3% | **100.0%** | **+31.7%** |
| **平均工具呼叫數（Avg Tool Calls / Case）** | 1.3 | **2.0** | +0.70（補齊漏呼） |
| **平均 LLM Calls（Offline Stub / Bounded Online）** | 0.0 | **0.0（線上上限 ≤ 2）** | 確定性零 API 浪費 |
| **平均編排延遲（Avg Latency, ms）** | 2.38 ms | **2.58 ms** | +0.20 ms |
| **總自我反思重試數（Total Reflection Retries）** | 0 | **2** | +2 |

### 4.2 類別差異與作業二評價修正實證

| 測試類別 / 修正維度 | Before (作業二) | After (作業三實測) | 關鍵差異剖析 |
| :--- | :---: | :---: | :--- |
| **Compound Multi-Task** (4 題) | 0.0% / 33.3% | **100.0% / 100.0%** | `TaskPlanner` 消除單工具早退，支援跨步驟動態目的地注入 (`EXP-04`)。 |
| **Semantic & Multi-Entity** (4 題) | 0.0% / 29.2% | **100.0% / 100.0%** | 多機場平行展開 (`EXP-05`)，識別非硬編碼場站 `KSFO`/`RCSS`/`RCKH`。 |
| **Multi-Turn Working Memory** (4 題) | 50.0% / 75.0% | **100.0% / 100.0%** | `WorkingMemory` 消解「34R 跑道」「這班目的地」跨輪指代。 |
| **Self-Reflection & Recovery** (4 題) | 25.0% / 33.3% | **100.0% / 100.0%** | 機型放寬恢復 `B77W`、違規補查 SOP、訪客隔離、去重僅呼 1 次。 |
| **Regression & Safety** (4 題) | 100.0% / 100.0% | **100.0% / 100.0%** | 原有 RAG、ROTW、未知航班阻斷與商城唯讀達到零退化。 |
| **作業二評價 3 問題＋跨工具＋檔案防偽＋航網驗證** | 誤簽派／誤判 1.2G／假回報成功／長編碼回退 | **全數修正通過 (22/22)** | 全專案 `unittest` **145/145 通過 (`8.415s`)**，Demo 14 情境與實戰 6 情境 100% 通過。 |

---

## 五、 結論（Conclusion）

本作業針對作業二系統的架構限制與評審回饋問題，系統性導入 **Planning、Semantic Tool Selection、WorkingMemory、Self-Reflection、Loop Control、Truthful Error Guardrails 與六道檔案防偽驗證**。在可重現之 20 題分層實驗中，**任務成功率由 35.0% 提升至 100.0%（+65.0%）、完整性提升至 100.0%（+45.8%）、工具選擇 F1 提升至 100.0%（+29.7%）**；同時徹底修復「否定指令誤簽派」、「資料不足誤判合格」與「寫入失敗誤報成功」三大缺陷，並補齊跨 Tool Call 規劃、長/即時航網精準查核與 Streamlit CSV 上傳辨識，達成全專案 145 項測試零失敗之工程可靠度。
