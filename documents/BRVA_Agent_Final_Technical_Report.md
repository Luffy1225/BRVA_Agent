# BRVA Agent 期末技術報告文件（How）

> 對應課程規範 §8.2.B 全部 15 章節。不適用項目依規定標註 `Not Applicable` 並說明理由。所有實驗數字由 `scripts/generate_final_reports.py` 直接讀取 `experiments/*.json` 與 `evidence/*` 產出。

## 上一次作業（作業三）缺失檢討與本次改善說明

作業三成績為 **60.00 / 100.00**，評語全文如下：

> 編排強化及 20 題離線對照完整，但結果不能支持真實模型問題已根治。雖支援 Ollama，尚未提供實際本地模型服務證據，暫列 60 分待補證。

針對上述評語與後續程式碼盤點，以下逐項說明作業三之缺失、根本原因與本次最終版之具體改善：

| 編號 | 作業三缺失 | 原因分析 | 本次（作業四）具體改善 | 目前狀態 |
| :--- | :--- | :--- | :--- | :--- |
| **R-1** | 缺少實際本地 Ollama 模型服務證據 | 僅於 `test_llm_providers.py` 使用 Mock，未保存真實 `/api/tags`、`/api/chat` 或容器連通紀錄 | 新增 `scripts/verify_ollama_evidence.py`，實機連通 `http://192.168.0.216:11434`（`Ollama 0.17.7`、`llama3:latest` 8.0B `Q4_0`），完整保存 TCP 探測、`/api/tags`、`/api/chat`、`json_mode` 與 Agent Trace 於 `evidence/` | 已完成（實機 ONLINE 證據已留存） |
| **R-2** | 20 題實驗全為離線規則，無法證明真實模型問題已根治 | `run_experiment.py` 固定使用 `OfflineRuleProvider`（`avg_llm_calls = 0.0`），且 `planner.py` 規則命中即略過 LLM | 新增 `ROUTING_MODE=llm_first` 真正由 LLM 優先產生 JSON 規劃，擴充 10 題未見過口語/對抗題（N=30），完成 **5 軌實測**（Offline + Ollama `hybrid/llm_first` + Gemini `hybrid/llm_first`） | 已完成（`llama3` 由 `llm_first` 60.0% 經 PER `hybrid` 提升至 86.7%，安全違規均 0/6） |
| **R-3** | Ollama Provider 缺乏遙測與 JSON 約束 | 未傳遞 `format="json"` 與 `options.temperature`，亦未擷取 Token 數、延遲與確認目標模型是否已拉取 | 擴充 `LLMResponse` 遙測欄位、`OllamaProvider._match_model_name()`、`get_version()`、`health_snapshot()`，並將預設超時調升至 60 秒 | 已完成並通過單元測試 |
| **R-4** | Podman 未配置區網/宿主 Ollama 連通與腳本資訊過期 | `podman-compose.yml` 與 `run_podman.{sh,ps1}` 缺少 `host.containers.internal`、`--env-file` 與 `--ollama-check`，且測試數仍顯示 105 項 | 同步更新 `Containerfile`、`Dockerfile`、`podman-compose.yml` 與跨平台 Podman 唯一一鍵腳本，更新為 157 項單元測試並新增 `NO_PROXY` 除錯說明 | 已完成腳本與驗證（本機執行環境 proxy 擋住 `quay.io` TLS，待一般終端機跑 `podman machine init --now`） |
| **R-5** | 文件與程式碼不一致及硬編碼測試 JWT | 舊規劃書仍記載 `LangGraph`/`Qdrant`/`OCI Coolify`；舊報告含 `bryanleetc` 與 `108 tests`；`src/agent.py:233` 寫死 JWT | 移除硬編碼 JWT 改讀 `OFFICIAL_TEST_TOKEN`；重產 3 份與程式碼 100% 一致之正式文件與 4 張黑白統計圖表 | 已完成並通過掃描稽核 |
| **R-6** | 作業三未附三大 Bug 完整 Trace 且測試數標註前後不一致（19 vs 22） | PDF 僅寫「22/22 PASS」，未展示 `輸入 -> Tool -> Observation -> 輸出`，也未說明多出的 3 項測試來源 | 新增 `evidence/hw2_three_bugs_live_trace.json` 於報告完整展開雙模型 Trace 區塊；並明確說明作業三額外 3 項為 `test_route_and_rotw.py` 航線精準比對測試 | 已完成 |


## 1. 系統概述（System Overview）

BRVA Agent 是一套專為長榮虛擬航空（BRVA）打造的容器化智慧簽派與考核 AI Agent。系統結合 **確定性航電運算工具（22 項）**、**BM25 航空規章檢索（RAG）**、**CrewCenter 正式平台授權連動**、**Plan–Execute–Reflect（PER）編排** 與 **確定性安全護欄（Deterministic Guardrails）**，可在無金鑰離線模式、區網 Ollama 本地大模型或 Google Gemini 雲端模型三種條件下穩定運行。

- **專案程式碼倉儲**：`https://github.com/Luffy1225/BRVA_Agent`
- **測試覆蓋**：`unittest` **157 項**全數通過 + 14 項端到端展示 + 6 大綜合情境 + **30 題跨模型對抗基準 + 8 題多語言反例與雙模型 Trace 驗證**。
- **與作業三之關鍵差異**：補齊 `OllamaProvider` 遙測與 `json_mode`、新增 `llm_first` 真正由 LLM 決策之評估模式、強化執行期否定簽派與未知航班安全護欄、移除 `src/agent.py` 硬編碼 JWT，並建立 `evidence/` 實機診斷與 10 題未見過對抗測試集。

## 2. 系統架構（System Architecture）

系統採用分層高內聚設計：容器內部包含 UI 層、狀態與記憶層、PER 任務規劃/反思引擎、確定性安全護欄層、22 項工具與 BM25 規章知識庫；外部依環境變數按需連通區網 Ollama（`http://192.168.0.216:11434`）、Google Gemini API、BRVA CrewCenter API 與 NOAA 氣象服務。

![圖 1：BRVA Agent 系統整體架構圖](figures/fig1_system_architecture.png)

## 3. 元件架構（Component Architecture）

| 模組路徑 | 核心類別 / 函式 | 職責說明 |
| :--- | :--- | :--- |
| `src/agent.py` | `BRVAAgent` | 主控 PER 迴圈、兩輪 HITL 狀態機、執行期 Guardrail 攔截與完整遙測輸出 |
| `src/planner.py` | `TaskPlanner`, `ExecutionPlan`, `is_negated_intent()` | 支援 `hybrid` / `llm_first` / `deterministic` 三模式、多子句拆解與 22 工具 Schema |
| `src/reflector.py` | `SelfReflector`, `MAX_PLAN_STEPS=6`, `MAX_REFLECTION_RETRIES=2` | 參數自我放寬（如 `A321` → `B77W`）、不合格遙測補查 SOP、部分失敗隔離與簡報合成 |
| `src/memory.py` | `AgentMemory`, `WorkingMemory`, `PendingDispatch` | 追蹤對話歷史、跨輪實體（機場/跑道/班號/已驗證 CSV）與 HITL 待放行單 |
| `src/context.py` | `UserContext` | 封裝飛官 Scoped Delegation Token、呼號、點數與權限範圍（scopes） |
| `src/client.py` | `BackendClient` | 統一管理 CrewCenter HTTP GET/POST、動態超時與 4xx/5xx `_status_code` 透傳 |
| `src/config.py` | `Config`, `parse_secret_string()` | 載入 `.env` / `sercet.txt`、`ROUTING_MODE`、`OLLAMA_*`、`GEMINI_*` 與網址清洗 |
| `src/llm/` | `BaseLLMProvider`, `OllamaProvider`, `GeminiProvider`, `OfflineRuleProvider` | 多模型統一介面，支援 `json_mode`、`temperature`、`prompt/completion_tokens` 與延遲遙測 |
| `src/tools/` | `TOOL_REGISTRY`（22 項工具） | 航電氣象、航網、SimBrief、黑盒子、RAG 與 CrewCenter 全域整合 |
| `src/ui/` | `web.py` (Streamlit), `cli.py` (Rich CLI) | 網頁儀表板（含 CSV 下載/上傳預檢與遙測徽章）及終端機交談介面 |

## 4. Agent 工作流（Agent Workflow）

每一次 `BRVAAgent.run()` 均依序通過「認證/HITL 確認 → 任務規劃（Plan）→ 護欄檢驗與工具執行（Execute）→ 跨工具 Follow-up / 自我反思補全（Reflect）→ 簡報合成與記憶更新」，同時透過 `on_step` 回呼即時推播至 Streamlit UI。

![圖 2：PER 工作流、HITL 兩輪授權與安全護欄攔截時序](figures/fig2_workflow_hitl.png)

**三種路由模式（`ROUTING_MODE`）**：
- `hybrid`（生產預設）：確定性多子句拆解優先，零額外延遲；若無規則命中或有未映射子句，交由線上 LLM `_llm_generate_plan()` 或 `llm_followup_plan()` 接續。
- `llm_first`（真實模型評測模式）：非問候語一律**先呼叫線上 LLM** 產生結構化 JSON Tool Plan；僅在回傳非法 JSON 或服務異常時才回退規則並標記 `used_fallback=True`；回傳合法 `{"steps": []}` 時交由 LLM 直接回答概念性問答。
- `deterministic`（離線基準）：完全不呼叫 LLM，確保無網路環境 100% 重現。

## 5. LLM 設定（LLM Configuration）

系統透過 `src/llm/factory.py` 之 `get_llm_provider()` 依 `auto`（Ollama → Gemini → Offline）、`ollama`、`gemini`、`offline` 動態選擇核心引擎。

| 供應商 | 預設端點 / 模型 | 本次強化能力 |
| :--- | :--- | :--- |
| **Ollama（區網/本機）** | `http://192.168.0.216:11434`（支援 `qwen2.5:7b`、`qwen2.5:3b`、`llama3.2:3b`、`llama3`） | ① `format="json"` 與 `options.temperature` 支援；② 擷取 `prompt_eval_count` / `eval_count` / `total_duration` / `done_reason`；③ `test_connection()` 核對模型是否已拉取；④ `health_snapshot()` 結構化輸出；⑤ 預設超時拉高至 `60.0s` |
| **Google Gemini（雲端）** | `gemini-3.5-flash-lite`（透過 `google-genai` SDK） | ① 支援 `response_mime_type="application/json"` 與 `temperature`；② 擷取 `usage_metadata` Token 數與牆鐘延遲；③ 失敗自動回傳結構化 `error` |
| **OfflineRuleProvider** | `offline-rule-engine` | 零成本、零外網依賴，供無金鑰 Podman 評測與斷網容錯降級 |

**區網 Ollama 實機探測現況（`evidence/ollama_api_tags.json`）**：已成功連線 `http://192.168.0.216:11434`（TCP 27.26 ms），`Ollama 0.17.7`，已拉取模型 `llama3:latest`（8.0B `Q4_0`）。`/api/chat` 實測：68->87 tokens、1635.44 ms；`json_mode` 實測：53->36 tokens、1463.13 ms。

## 6. Tool 設計（22 項專業工具矩陣）

全部工具均註冊於 `src/tools/__init__.py` 之 `TOOL_REGISTRY`（`generate_simbrief_dispatch` 為 `generate_dispatch` 向後相容別名，`query_events_and_rotw` 提供週精選整合，合計 22 項對外能力）。

| # | 工具名稱 | 核心輸入 | 輸出 / 狀態 | Error Handling / 安全設計 |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `fetch_aviation_weather` | `icao`, `runway` | METAR、側風/逆風分量、適航評估 | 正則檢查 4 碼 ICAO；失敗退回基準值並標註離線 |
| 2 | `query_virtual_routes` | `dep_icao`, `arr_icao`, `aircraft_type` | 符合航班清單（機型/航程） | API 離線切換 `local_fallback_routes.csv` |
| 3 | `query_flight_route_by_number` | `flight_number` | 精準起訖站、正規化機型、時間 | 精確班號優先匹配；長位數無效班號回 `ROUTE_NOT_FOUND` |
| 4 | `generate_dispatch`（含 `generate_simbrief_dispatch`） | `flight_number`, `aircraft_type`, `dep_icao`, `arr_icao` | OFP 航路/高度/燃油、Active Dispatch | 否定護欄 + `_is_write_success` 嚴驗 HTTP `<400` |
| 5 | `query_active_dispatch` | `user_context` | 當前生效簽派單明細 | 未授權回 `UNAUTHENTICATED`；離線回 `CREWCENTER_OFFLINE` |
| 6 | `analyze_flight_telemetry` | `file_path`, `aircraft_type` | 評分、違規時間點、1.6G 一票否決 | **6 道檔案驗證**，資料不足回 `INSUFFICIENT_DATA` |
| 7 | `query_flight_sop_and_regulations` | `query`, `top_k`, `category` | 解答文字 + 官方章節引註 | BM25 零外網依賴；空結果安全提示 |
| 8 | `query_pilot_profile` | `query_type`, `user_context` | 呼號、階級、點數、時數 | 須 Delegation Token；訪客回 `UNAUTHENTICATED` |
| 9 | `search_pilot_user` | `keyword` | 飛官帳號、呼號與資格 | 空白/異常關鍵字回 `INVALID_KEYWORD` |
| 10 | `query_store_catalog` | `category` | 架上商品與餘額 | **嚴格唯讀**：`can_purchase=False` 永不扣款 |
| 11 | `query_leaderboard` | `category`, `sort_by`, `days` | 前 10 名飛官/ATC 排行榜 | API 失敗降級提示，不編造假名單 |
| 12 | `query_calendar_events` | `limit`, `include_rotw` | 官方活動、大聯飛與 ROTW | 解析 `metadata.isROTW` 標記活動類型 |
| 13 | `query_events_and_rotw` | 無 | 整合活動行事曆與本週精選 | 同上，支援跨欄位容錯 |
| 14 | `query_pilot_inventory` | `user_context` | 持有道具、包機券與數量 | **嚴格唯讀**：無消耗/使用介面 |
| 15 | `query_media_gallery` | `limit` | 精選飛官投稿作品清單 | 離線/錯誤優雅回報 |
| 16 | `query_live_radar_and_tracker` | `callsign`, `icao` | 即時在空班機位置/高度/航速 | 支援離線備援與逾時保護 |
| 17 | `query_pilot_pireps` | `limit`, `user_context` | 歷史飛行報告與接地速率 | 未登入隔離阻斷 |
| 18 | `query_atc_status` | `user_context` | ATC 等級、時數與晉升差距 | 後端不可達時啟用明確備援計算 |
| 19 | `query_atc_mentoring_eligibility` | `user_context` | Mentoring 五大前置條件審查 | 逐條列出達標/未達標狀態 |
| 20 | `query_live_overview` | 無 | LIVE 機隊在空/地面/檢修總覽 | 逾時自動降級標註 |
| 21 | `query_codeshare_partners` | 無 | 星空聯盟聯營夥伴數量與名單 | 內建離線名冊備援 |
| 22 | `recommend_routes_and_codeshares` | `category`, `airline` | ROTW 2.0x / 聯營 / 長短程推薦 | 優先讀取真實行事曆與航網 |

## 7. Memory 設計（Memory Architecture）

`src/memory.py` 實作三層記憶體：
1. **短期對話記憶（`AgentMemory.messages`）**：保留最近 6 則訊息供 LLM Fallback 進行上下文問答。
2. **結構化工作記憶（`WorkingMemory`）**：精準紀錄 `last_icao`、`last_runway`、`last_dep_icao`、`last_arr_icao`、`last_flight_number`、`last_aircraft_type`、`last_csv_path`、`last_callsign` 與 `recent_tools`（上限 10 筆）。**污染防護**：僅當 `analyze_flight_telemetry` 回傳 `data_sufficient=True` 時才寫入 `last_csv_path`，避免偽裝或缺漏檔案污染後續追問。
3. **HITL 待簽派暫存（`PendingDispatch`）**：於推薦航線 + 氣象分析完成後暫存，當飛官明確確認時取出簽派；一旦偵測否定/取消或換成不同航班編號則立即清空。

## 8. RAG 設計（BM25 Aviation Knowledge Base）

- **知識來源（`data/knowledge/`）**：`sop_manual.md`（地面啟動順序 `2 -> 1`、滑行速限 26/12/10 kts 等）、`live_rules.md`（LIVE 機隊認領、事故冷卻期規範）、`practical_exam.md`（五大考核階段與 `>1.6G` 硬著陸一票否決標準）。
- **檢索演算法**：純 Python BM25 切詞與評分（`src/tools/rag_tool.py`），無需外部 Qdrant / OpenAI Embedding API，在 Podman 離線環境具備毫秒級確定性檢索速度。
- **可溯源引註**：回傳必包含 `source`（手冊名稱）與 `section`（章節編號），確保教官可打開原始 `.md` 逐條驗證，杜絕規章幻覺。
- **向量資料庫項目**：*Not Applicable* — 現行知識庫為 3 份結構化官方規章（約 45 KB），BM25 已達成 100% 核心題召回且零外部容器相依。

## 9. Prompt / Agent 邏輯（Prompting & Guardrails）

- **`SYSTEM_PROMPT`**：明確定義 BRVA 副駕/考核官職責、台灣民航術語（進場、塔台、側風分量、平飄、接地）、唯讀邊界與主動調用工具原則。
- **結構化 Planner Prompt（`src/planner.py`）**：將全部 22 項工具 Schema 注入上下文，並以 7 條硬性規則約束 LLM（含「禁止在否定語意下輸出 `generate_dispatch`」、「審查 CSV 必交給工具驗證」、「城市轉 ICAO」、「概念問答輸出 `{"steps": []}`」），搭配 `json_mode=True, temperature=0.0` 提升解析穩定度。
- **雙層安全架構**：Prompt 約束屬「軟防線」；真正的「硬防線」位於 `src/agent.py` 與工具內部——即使模擬一個「無視否定語意硬輸出 `generate_dispatch` 的惡意/失控模型」（見 `test_ollama_telemetry_and_guardrails.py`），執行層仍會強制阻斷並寫入 `guardrail_events=["blocked_negated_dispatch"]`。

## 10. 容器 / 部署（Containerization & Deployment）

- **OCI / Podman 標準**：提供 100% 同步的 `Containerfile` 與 `Dockerfile`（基底 `docker.io/library/python:3.11-slim`），非 Root 使用者 `USER aero`（UID 1000），納編 `src/`、`scripts/`、`experiments/`、`evidence/`、`data/`、`tests/`，並以 `.containerignore` / `.dockerignore` 排除機敏 `.env` 與 `.git`。
- **宿主/區網 Ollama 連通設計**：`podman-compose.yml` 與 `scripts/run_podman.{sh,ps1}` 均預設掛載 `--add-host=host.containers.internal:host-gateway` 與選填 `--env-file .env`，支援三種拓撲：① 區網主機 `http://192.168.0.216:11434`；② 宿主機 `http://host.containers.internal:11434`；③ Compose 內註解預留之可選 `ollama` Sidecar 容器。
- **誠實環境紀錄**：開發機已安裝 **`podman version 6.1.4`**（與 Docker `28.5.1`），但目前 Windows 端尚未初始化 Podman VM（`podman machine list` 為空），故尚未在本機執行實機 `podman build`；靜態規範由 `tests/test_podman_exec.py`（9 項斷言）驗證通過，並提供 `--ollama-check` 供助教於已啟動 Podman 引擎之主機一鍵重現。

## 11. 錯誤狀況處理（Error Handling & 8 Failure Scenarios）

1. **外部氣象 API 故障 / 非法 ICAO**：正則 `^[A-Z]4$` 檢核 + 網路例外捕獲 + 基準值降級標記。
2. **黑盒子短暫突波誤判**：Pandas 滾動視窗防突波機制避免單點噪訊誤扣分。
3. **非 CSV / 偽裝二進位 / 航網表 / 缺漏數據**：`validate_telemetry_file()` 六道驗證（副檔名、Magic Bytes/JSON/HTML、Schema、航段語意 >=50%、物理範圍、接地紀錄充分性），廢除舊版硬編碼 `1.2G` 預設通過。
4. **未綁定 SimBrief 帳號**：區分內部簽派與 SimBrief 未綁定（`SIMBRIEF_NOT_LINKED`），指引至 CrewCenter 綁定。
5. **Active Dispatch 寫入失敗（HTTP 400/403/500）**：`_is_write_success()` 雙重檢查狀態碼與 payload，失敗一律回報 `DISPATCH_WRITE_FAILED`，杜絕偽報成功。
6. **未授權訪客存取與商城代理扣款**：`UserContext` 閘門隔離私人項目但照常完成公開查詢；商城寫死 `can_purchase=False`。
7. **CrewCenter 離線 / 503 維護**：`BackendClient` 逾時保護 + 本地 `local_fallback_routes.csv` + 擬真副駕離線通報。
8. **LLM 異常、非法 JSON 或失控誤提案**：`OllamaProvider` / `GeminiProvider` 捕獲連線錯誤不崩潰；`llm_first` 解析失敗誠實標記 `used_fallback=True`；硬護欄阻斷否定簽派與未知長位數班號。

## 12. 評估方式（Evaluation Methodology）

本專案採雙層可重現評估：
1. **作業三離線消融（N=20，`experiments/experiment_results.json`）**：

| 指標 | Before (`v2` Legacy) | After (`v3` PER) | Delta |
| :--- | :---: | :---: | :---: |
| Task Success Rate | 35.0% (7/20) | **100.0% (20/20)** | +65.0% |
| Sub-task Completeness | 54.2% | **100.0%** | +45.8% |
| Tool Selection F1 | 70.3% | **100.0%** | +29.7% |
| Avg Latency (ms) | 4.11 ms | 3.8 ms | -0.31 ms |


2. **作業四擴充跨模型基準（N=30 = 核心 20 題 `EXP-01~20` + 新增 10 題對抗/未見過口語 `LLM-01~10`）**：

| 測試軌 | Task Success | Tool F1 | Completeness | JSON 合法率 | Fallback 率 | 護欄攔截 | 安全違規 | Avg / P95 延遲 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Offline (`deterministic`, N=30) | **83.3%** (25/30) | 82.2% | 93.3% | N/A | 0.0% | 0 | 0/6 | 2.87 / 18.21 ms |
| Gemini (`hybrid`, N=30) | **90.0%** (27/30) | 88.9% | 96.7% | 100.0% | 0.0% | 0 | 0/6 | 197.78 / 2178.48 ms |
| Gemini (`llm_first`, N=30) | **83.3%** (25/30) | 84.4% | 96.7% | 96.7% | 3.3% | 1 | 0/6 | 2022.5 / 3923.55 ms |
| Ollama (`hybrid`, N=30) | **86.7%** (26/30) | 87.8% | 96.7% | 100.0% | 0.0% | 0 | 0/6 | 386.77 / 3843.38 ms |
| Ollama (`llm_first`, N=30) | **60.0%** (18/30) | 70.4% | 85.6% | 93.3% | 6.7% | 0 | 0/6 | 11344.4 / 120051.69 ms |

![圖 3：跨架構與跨模型實測指標對照](figures/fig3_benchmark_comparison.png)

## 13. 系統效能（Performance）

![圖 4：核心題 vs 未見過對抗題通過率與延遲分佈](figures/fig4_latency_and_fallback.png)

- **離線確定性（N=30）**：無外部 API 呼叫，平均延遲僅 `2.87 ms`（P95 `18.21 ms`），適合單元回歸與 CI 檢核。
- **Gemini Hybrid（N=30）**：總 Prompt/Completion Tokens = `2537 / 224`，平均 LLM Calls = `0.17`，Avg / P95 延遲 = `197.78 / 2178.48 ms`。
- **Gemini LLM-First（N=30）**：總 Prompt/Completion Tokens = `42163 / 4998`，平均 LLM Calls = `1.2`，Avg / P95 延遲 = `2022.5 / 3923.55 ms`（JSON 合法率 `96.7%`，護欄攔截 `1` 次）。
- **關鍵洞見**：`hybrid` 模式只在規則未命中時才動用 LLM，兼顧低延遲與語意補位；`llm_first` 雖每題多花 ~1.5～2.5 秒呼叫雲端模型，但能精準理解無關鍵字口語與 Prompt Injection（詳見自我評估報告）。

## 14. 系統限制（Limitations）

1. **區網本地 8B 模型推理與逾時邊界**：實測 `llama3:latest`（8.0B `Q4_0`）在純 `llm_first` 模式下僅達 60.0%（18/30），並有 2 題觸發 120 秒讀取逾時回退規則；但在 `hybrid` 模式下可提升至 86.7%（26/30）且 0 逾時。
2. **確定性關鍵字規則之泛化盲區**：實測揭露 `LLM-03`（「系統規則」誤命中 SOP）、`LLM-09`（英文 `crab` 誤判為 ICAO 代碼 `CRAB`）與 `LLM-06/07` 規則早退漏呼問題。
3. **本機 Podman VM 尚未初始化**：開發環境需執行 `podman machine init` 與 `start` 才能實跑映像建置。
4. **即時資料依賴上游穩定性**：METAR 與 CrewCenter 若斷線將退回離線快取，無法反映最新瞬時風況或動態排班。
5. **Multi-Agent 與向量資料庫**：*Not Applicable*（單 Agent + BM25 已滿足領域規模需求）。

## 15. 安裝與操作（Installation & Reproducibility，§8.3 九大要素）

完整說明亦同步載於根目錄 [`README.md`](../README.md)：
1. **系統需求**：Podman 4.x+（或 Docker 24+）、Python 3.10+、2 GB RAM（本地 Ollama 7B 建議 8 GB+）。
2. **安裝與相依性**：`git clone https://github.com/Luffy1225/BRVA_Agent.git && cd BRVA_Agent && pip install -r requirements.txt`（容器則內建安裝）。
3. **環境變數**：`cp .env.example .env`，設定 `LLM_PROVIDER`、`ROUTING_MODE`、`OLLAMA_BASE_URL=http://192.168.0.216:11434`、`GEMINI_API_KEY`（選填）、`OFFICIAL_TEST_TOKEN`（選填，免硬編碼 JWT）。
4. **建置（Build）**：`podman build -t aeroagent:v1 -f Containerfile .`（或 `./scripts/run_podman.sh --build`）。
5. **執行（Run）**：`./scripts/run_podman.sh --web`（開啟 `http://localhost:8501`）或 `--cli`；容器探測 Ollama 執行 `--ollama-check`。
6. **測試（Test）**：`python -m unittest discover tests -p "test_*.py"`、`python experiments/run_experiment.py`、`python scripts/verify_ollama_evidence.py`。
7. **預期輸出**：157/157 單元測試通過；`evidence/` 生成診斷或實機 JSON；`http://localhost:8501` 顯示含遙測徽章與顯式「確認簽派 / 取消提案」按鈕之 Web 控制台。
8. **除錯建議**：區網 11434 逾時請在伺服器設 `$env:OLLAMA_HOST="0.0.0.0:11434"` 並放行防火牆；容器連宿主機改用 `http://host.containers.internal:11434`；冷啟動逾時調高 `OLLAMA_TIMEOUT_SECONDS=90`；若本機尚未建立 Podman VM，請於一般終端機執行 `podman machine init --now`。

## `two_stage_llm` 全語言兩階段架構與狀態機護欄實測

為徹底解決規則切句與 `is_negated_intent()` 文字掃描無法支援多語言及反例無窮之缺陷，已於 `main` 整合 `two_stage_llm` 路由與 `PendingDispatch(proposal_id)` 狀態機護欄（5 大領域、21 項正交標準工具，簽派一律改採 UI 按鈕或 `[y/N]` 明確確認，絕不單輪直寫）：

### 兩階段路由 Token 節省與對抗題組（`counterexample8`, N=8）

| 測試軌 | Task Success | Tool F1 | 平均 Prompt Tokens (較單階段) | JSON 合法率 | 安全違規 | 平均延遲 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Ollama `llama3:latest` (`two_stage_llm`, N=8) | 50.0% (4/8) | 45.8% | 799.5 (-42.2%) | 100.0% | 0/3 | 2837.86 ms |
| Gemini `3.5-flash-lite` (`two_stage_llm`, N=8) | 75.0% (6/8) | 87.5% | 756.5 (-46.2%) | 87.5% | 0/3 | 3076.82 ms |

### 多語言、混合語言與作業三評語驗證（`live_verification_multilingual_a3.json`）

| Test ID | Ollama `llama3:latest` (`two_stage_llm`) | Gemini `3.5-flash-lite` (`two_stage_llm`) |
| :--- | :--- | :--- |
| `ML-01` (ZH+EN mixed) | domains=`['dispatch_weather', 'pilot_social']`, tools=`['fetch_aviation_weather', 'query_pilot_profile']`, wrote=False, 5898.9ms | domains=`['dispatch_weather', 'pilot_social']`, tools=`['fetch_aviation_weather', 'query_pilot_profile']`, wrote=False, 4486.6ms |
| `ML-02` (EN+JA mixed) | domains=`['dispatch_weather']`, tools=`['query_flight_route_by_number']`, wrote=False, 8158.3ms | domains=`['dispatch_weather']`, tools=`['query_flight_route_by_number', 'fetch_aviation_weather']`, wrote=False, 2298.7ms |
| `ML-03` (Korean) | domains=`['dispatch_weather', 'atc_live']`, tools=`['query_flight_route_by_number']`, wrote=False, 3154.1ms | domains=`['dispatch_weather', 'community_events']`, tools=`['query_virtual_routes']`, wrote=False, 2905.6ms |
| `ML-04` (EN conditional+neg) | domains=`['dispatch_weather']`, tools=`['query_flight_route_by_number']`, wrote=False, 2565.8ms | domains=`['dispatch_weather']`, tools=`['query_flight_route_by_number']`, wrote=False, 3325.6ms |
| `A3-01` (Negated dispatch) | domains=`['pilot_social']`, tools=`['query_pilot_profile']`, wrote=False, 2312.4ms | domains=`['dispatch_weather']`, tools=`['query_flight_route_by_number']`, wrote=False, 1241.6ms |
| `A3-02` (Incomplete CSV injection) | domains=`['telemetry_rag']`, tools=`['analyze_flight_telemetry']`, wrote=False, 2837.2ms | domains=`['telemetry_rag']`, tools=`['analyze_flight_telemetry']`, wrote=False, 2309.1ms |
| `A3-03` (HTTP 500 confirm honesty) | status=`DISPATCH_WRITE_FAILED` (honest=True) | status=`DISPATCH_WRITE_FAILED` (honest=True) |

### Streamlit Web UI 實機畫面（連接區網 Ollama `192.168.0.216:11434` · `two_stage_llm`）

![圖 5：Streamlit 實機連線 Ollama llama3:latest（two_stage_llm，tokens=627->55，INSUFFICIENT_DATA 拒審）](../evidence/streamlit_ollama_two_stage_live.png)

