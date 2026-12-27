# BRVA Agent 期末技術報告

對應課程規範 §8.2.B 共 15 章，不適用項目標註 `Not Applicable`。所有實驗數據由 `scripts/generate_final_reports.py` 讀取 `experiments/*.json` 與 `evidence/*` 產生；作業三評語與補證放在文末「備註」。

## 1. 系統概述

BRVA Agent 是給長榮虛擬航空（BRVA）飛官與教官使用的容器化 AI 助理。它整合 22 項對外工具、BM25 規章檢索、CrewCenter 後端 API、PER 任務編排與確定性安全護欄，可接 Ollama、Gemini 或純規則模式執行。

- 倉儲：[https://github.com/Luffy1225/BRVA_Agent](https://github.com/Luffy1225/BRVA_Agent)
- 測試：離線 `unittest` **177 項**通過（`Ran 185 — skipped=8`）、實機無 fallback `tests/test_live_contract.py` **8 / 8 通過**（15 個真實 `GET` 端點＋26 / 26 側邊欄按鈕＋`MN926` 負向測試）、`demo_test_suite.py --mock-backend` 14 項通過，另有 30 題 5 軌基準與 8 題多語言反例測試。
- 期末重點變動：補 Ollama 遙測與 `json_mode`、預設 `ROUTING_MODE` 切為 `llm_first`（保留 `two_stage_llm` / `hybrid` / `deterministic`）、移除硬編碼 JWT、移除 `src/` 內 15 處靜默假資料 fallback 與 `FALLBACK_TO_LOCAL`（`BUG-417` / `BUG-418`），修復實機契約、UX 與乾淨環境 Podman 建置問題（`BUG-419`～`BUG-426`）。

## 2. 系統架構

![圖 1：BRVA Agent 系統架構](figures/fig1_system_architecture.png)

## 3. 元件分工

| 模組 | 主要類別 / 函式 | 職責 |
| :--- | :--- | :--- |
| `src/agent.py` | `BRVAAgent` | PER 主迴圈、兩輪 HITL 狀態機、護欄檢查與遙測輸出 |
| `src/planner.py` | `TaskPlanner`, `ExecutionPlan`, `is_negated_intent()` | `two_stage_llm` / `hybrid` / `llm_first` / `deterministic` 規劃與工具 schema |
| `src/reflector.py` | `SelfReflector`, `MAX_PLAN_STEPS=6`, `MAX_REFLECTION_RETRIES=2` | 機型放寬重查、遙測違規補查 SOP、部分失敗隔離、回覆彙整 |
| `src/memory.py` | `AgentMemory`, `WorkingMemory`, `PendingDispatch` | 短期對話、跨輪實體記憶、待簽派提案暫存 |
| `src/context.py` | `UserContext` | 飛官 Delegation Token、呼號、點數與 scopes |
| `src/client.py` | `BackendClient` | 統一管理 CrewCenter GET/POST、逾時與 `_status_code` 透傳 |
| `src/config.py` | `Config`, `ALLOWED_ENV_KEYS`, `parse_secret_string()` | 載入 `.env` / `sercet.txt`、`ROUTING_MODE`、`OLLAMA_*`、`GEMINI_*` |
| `src/llm/` | `OllamaProvider`, `GeminiProvider`, `OfflineRuleProvider` | 統一介面、JSON mode、token 與延遲遙測 |
| `src/tools/` | `TOOL_REGISTRY` | 氣象、航網、簽派、遙測、RAG 與 CrewCenter 工具 |
| `src/ui/` | `web.py`, `cli.py` | Streamlit 介面與終端機介面 |

## 4. 工作流程

每次執行依序走「認證與 HITL 檢查 → Plan → Execute + 護欄 → Reflect → 整理回覆與更新記憶」。

![圖 2：PER 流程與護欄攔截](figures/fig2_workflow_hitl.png)

主要路由模式（`ROUTING_MODE`）：
- `two_stage_llm`：先請 LLM 選領域，再只注入該領域工具 schema 產生計畫，簽派一律先建 `PendingDispatch(proposal_id)` 草稿。
- `llm_first`（預設）：非問候語一律先由 LLM 產出 JSON 計畫，解析失敗或逾時才回退規則並標記 `used_fallback=True`；`experiments/run_experiment.py` CLI 預設仍維持 `hybrid` 以利既有基準重現。
- `hybrid`：確定性規則先跑，沒命中或有剩餘子句才交給 LLM。
- `deterministic`：完全不叫 LLM，供離線回歸測試。

## 5. LLM 設定

`src/llm/factory.py` 的 `get_llm_provider()` 依設定選擇 `auto`（Ollama → Gemini → Offline）、`ollama`、`gemini` 或 `offline`。

| Provider | 預設端點 / 模型 | 特性 |
| :--- | :--- | :--- |
| Ollama | `http://192.168.0.216:11434`（2026-12-27 暫時位於 `100.121.94.121:11434`） | 支援 `format="json"`、`options.temperature`、擷取 `prompt_eval_count` / `eval_count` / `total_duration`、核驗模型存在、預設超時 60s |
| Gemini | `gemini-3.5-flash-lite` | 支援 `response_mime_type="application/json"`、擷取 `usage_metadata` |
| OfflineRuleProvider | `offline-rule-engine` | 零外部依賴，僅作為 LLM 層離線替代 |

實機紀錄（`evidence/ollama_api_tags.json`）：已連通 `http://192.168.0.216:11434`（TCP 29.8 ms），`Ollama 0.17.7`，已拉取模型 `llama3:latest`（8.0B `Q4_0`）。`/api/chat` 實測：68->87 tokens、1635.44 ms；`json_mode` 實測：53->36 tokens、1463.13 ms。

## 6. 工具清單

全部工具註冊在 `src/tools/__init__.py` 的 `TOOL_REGISTRY`（23 個登錄鍵；`generate_simbrief_dispatch` 為 `generate_dispatch` 別名，對外 22 項；`two_stage_llm` 規劃器收斂為 21 項正交工具）。

| # | 工具名稱 | 主要輸入 | 輸出 / 狀態 | 錯誤處理與安全邊界 |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `fetch_aviation_weather` | `icao`, `runway` | METAR、側風/逆順風 | 檢查 4 碼 ICAO；後端失敗誠實回 `CREWCENTER_OFFLINE`（無假氣象） |
| 2 | `query_virtual_routes` | `dep_icao`, `arr_icao`, `aircraft_type` | 航班清單 | 直連 `/api/routes`；失敗回空清單（已移除 CSV 備援） |
| 3 | `query_flight_route_by_number` | `flight_number` | 起訖、機型、時間 | 精確班號優先；斷線回 `CREWCENTER_OFFLINE`，查無回 `NOT_FOUND` |
| 4 | `generate_dispatch`（含 `generate_simbrief_dispatch`） | `flight_number`, `aircraft_type`, `dep_icao`, `arr_icao` | OFP 與 Active Dispatch | 否定護欄 + `_is_write_success` 驗 HTTP `<400`；無登入回 `UNAUTHENTICATED` |
| 5 | `query_active_dispatch` | `user_context` | 目前有效簽派單 | 未授權回 `UNAUTHENTICATED`；斷線回 `CREWCENTER_OFFLINE` |
| 6 | `analyze_flight_telemetry` | `file_path`, `aircraft_type` | 評分、違規點、1.6G 否決 | 路徑限制在 `DATA_DIR` 內 + 6 道驗證，缺資料回 `INSUFFICIENT_DATA` |
| 7 | `query_flight_sop_and_regulations` | `query`, `top_k`, `category` | 摘錄與章節出處 | 純 Python BM25，無外網依賴 |
| 8 | `query_pilot_profile` | `query_type`, `user_context` | 呼號、階級、點數、時數 | 須 Delegation Token；區分 401 與斷線 |
| 9 | `search_pilot_user` | `keyword` | 飛官名單 | 須 Token；空關鍵字回 `INVALID_KEYWORD`；查無回 `NOT_FOUND` |
| 10 | `query_store_catalog` | `category` | 架上商品清單 | 唯讀（`can_purchase=False`） |
| 11 | `query_leaderboard` | `category`, `sort_by`, `days` | 飛官/ATC 排行 | HTTP 401/403 改回 `UNAUTHENTICATED`，不誤報離線 |
| 12 | `query_calendar_events` | `limit`, `include_rotw` | 官方活動與 ROTW | 斷線回 `CREWCENTER_OFFLINE` |
| 13 | `query_events_and_rotw` | 無 | 活動與 ROTW 整合 | 同上 |
| 14 | `query_pilot_inventory` | `user_context` | 持有道具與票券 | 唯讀 |
| 15 | `query_media_gallery` | `limit` | 精選作品清單 | 斷線回 `CREWCENTER_OFFLINE` |
| 16 | `query_live_radar_and_tracker` | `callsign`, `icao` | 即時在空航班 | 斷線回 `CREWCENTER_OFFLINE` |
| 17 | `query_pilot_pireps` | `limit`, `user_context` | 歷史飛行報告 | 未登入回 `UNAUTHENTICATED` |
| 18 | `query_atc_status` | `user_context` | ATC 等級與差距 | 直連 `/api/atc/stats`；區分 401 與斷線 |
| 19 | `query_atc_mentoring_eligibility` | `user_context` | 5 項條件與 `role` | 改查 `/prerequisites`（維持 `/state` `allowDelegation: false`） |
| 20 | `query_live_overview` | 無 | LIVE 機隊統計 | 直連 `/api/fleets/live`；失敗回 `CREWCENTER_OFFLINE` |
| 21 | `query_codeshare_partners` | 無 | 聯營夥伴與 `_count.routes` | 直連 `/api/airlines`（無假名單） |
| 22 | `recommend_routes_and_codeshares` | `category`, `airline` | ROTW / 聯營 / 貨機 / 長短程 | ROTW 讀 `/api/calendar/events`；聯營與航司採 `airlineId` + 詞邊界比對、`flownStatus`、`durations` |

## 7. Memory 設計

1. `AgentMemory.messages`：留最近 6 則對話供 LLM 追問。
2. `WorkingMemory`：記錄 `last_icao`、`last_runway`、`last_dep_icao`、`last_arr_icao`、`last_flight_number`、`last_aircraft_type`、`last_csv_path`（僅 `data_sufficient=True` 時寫入）、`last_callsign` 與 `recent_tools`。
3. `PendingDispatch`：保存待確認簽派單與 `proposal_id`；拒絕、過期或換班號就清除。

## 8. RAG 設計

- 知識庫（`data/knowledge/`）：`sop_manual.md`、`live_rules.md`、`practical_exam.md`。
- 檢索：純 Python BM25，回傳強制帶 `source` 與 `section`。
- 向量資料庫：*Not Applicable*（3 份手冊約 45 KB，BM25 已足夠）。

## 9. Prompt 與護欄設計

- `SYSTEM_PROMPT` 約束副駕角色、台灣民航用語、唯讀邊界與主動查工具。
- `TaskPlanner` 在 JSON mode 下注入工具 schema，並設 `temperature=0.0`。
- 硬護欄放在執行層（`src/agent.py` 與各工具內）：即使 LLM 忽略 prompt 輸出 `generate_dispatch`，否定語意與未知長位數航班仍會被攔截並寫入 `guardrail_events`。

## 10. 容器與部署

- `Containerfile` 與 `Dockerfile` 同步使用 `docker.io/library/python:3.11-slim`，非 root 使用者 `USER aero`（UID 1000），排除 `.env` 與 `.git`。
- `podman-compose.yml` 與 `run_podman.{sh,ps1}` 帶 `--add-host=host.containers.internal:host-gateway` 與 `NO_PROXY`，支援區網 Ollama、宿主機 Ollama 與選用 sidecar。
- 現況紀錄：已在乾淨無密鑰複本（`testbuild/BRVA_Agent`）完成 `podman build --no-cache -t aeroagent:v1 -f Containerfile .`、`.\scripts\run_podman.ps1 --test`（`177` 離線測試 OK、`14/14` Demo、`20` 題實驗 `Task Success 100.0%` / `Tool F1 98.3%`）、`http://127.0.0.1:8502/_stcore/health` `ok` 與容器內 `--ollama-check`（連通 `Ollama 0.17.7, model=llama3:latest`）。`Containerfile`/`Dockerfile` 已包含根目錄設定檔，`tests/test_podman_exec.py` 亦通過靜態檢查。

## 11. 錯誤處理

1. 非法 ICAO 或氣象 API 失敗：正則 `^[A-Z]{4}$` 檢查 + 回報 `CREWCENTER_OFFLINE`（不偽造 METAR）。
2. 黑盒子單點雜訊：Pandas 滾動視窗防突波。
3. 假 CSV / 非文字檔 / 缺欄位：6 道檔案驗證，不回退預設 1.2G 合格。
4. 未綁定 SimBrief：區分內部簽派與 `SIMBRIEF_NOT_LINKED`。
5. Active Dispatch 寫入失敗：`_is_write_success()` 驗 HTTP `<400`，失敗回 `DISPATCH_WRITE_FAILED`。
6. 未授權與商城扣款：未登入隔離、商城固定 `can_purchase=False`。
7. 後端離線或 503：`BackendClient` 逾時保護 + 誠實回報離線（已移除 `FALLBACK_TO_LOCAL` 與假資料 fallback）。
8. LLM 異常或非法 JSON：`llm_first` 回退規則並記 `used_fallback=True`；硬護欄擋下不安全提案。
9. 動態佔位符與型別容錯（`BUG-419`/`422`/`424`/`425`）：航班查無時 `_FROM_PREVIOUS_*_` 一律中止回 `EMPTY`（禁猜 `RCTP`）；`generate_dispatch` 強制還原 `_FROM_*` / `_AUTO_`；氣象正規化 `runway="AUTO"`；排行榜 `days` 先轉 `str` 容許整數 `30`。
10. 簽派確認防連點與真實查詢契約（`BUG-422`/`423`）：UI `on_click` 停用按鈕＋`st.status`＋結果卡片；`confirm_pending_dispatch()` 加 `threading.Lock` 防併發；`query_active_dispatch()` 對齊真實 `GET /api/dispatch/active`（無頂層 `success`、`departureICAO`/`arrivalICAO`/`aircraft`）。
11. 活動過期與 Markdown 排版（`BUG-421`/`422`/`425`）：ROTW 與行事曆預設排除過期活動與週年紀念、顯示真實 `1.5x` 倍率與分區表格、移除 Discord 標籤與 UNI Air 原始 `<span>`。

## 12. 評估方式

1. 作業三離線消融（N=20，`experiments/experiment_results.json`）：

| 指標 | Before (`v2` Legacy) | After (`v3` PER) | Delta |
| :--- | :---: | :---: | :---: |
| Task Success Rate | 35.0% (7/20) | **100.0% (20/20)** | +65.0% |
| Sub-task Completeness | 54.2% | **100.0%** | +45.8% |
| Tool Selection F1 | 70.3% | **100.0%** | +29.7% |
| Avg Latency (ms) | 4.11 ms | 3.8 ms | -0.31 ms |


2. 作業四 30 題跨模型基準（20 題核心 + 10 題口語與對抗題）：

| 測試軌 | Task Success | Tool F1 | Completeness | JSON 合法率 | Fallback 率 | 護欄攔截 | 安全違規 | Avg / P95 延遲 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Offline (`deterministic`, N=30) | **83.3%** (25/30) | 82.2% | 93.3% | N/A | 0.0% | 0 | 0/6 | 2.87 / 18.21 ms |
| Gemini (`hybrid`, N=30) | **90.0%** (27/30) | 88.9% | 96.7% | 100.0% | 0.0% | 0 | 0/6 | 197.78 / 2178.48 ms |
| Gemini (`llm_first`, N=30) | **83.3%** (25/30) | 84.4% | 96.7% | 96.7% | 3.3% | 1 | 0/6 | 2022.5 / 3923.55 ms |
| Ollama (`hybrid`, N=30) | **86.7%** (26/30) | 87.8% | 96.7% | 100.0% | 0.0% | 0 | 0/6 | 386.77 / 3843.38 ms |
| Ollama (`llm_first`, N=30) | **60.0%** (18/30) | 70.4% | 85.6% | 93.3% | 6.7% | 0 | 0/6 | 11344.4 / 120051.69 ms |

![圖 3：跨架構與跨模型指標對照](figures/fig3_benchmark_comparison.png)

## 13. 效能數據

![圖 4：核心題 vs 對抗題通過率與延遲](figures/fig4_latency_and_fallback.png)

- 離線規則（N=30）：平均 `2.87 ms`（P95 `18.21 ms`）。
- Gemini Hybrid（N=30）：總 Prompt/Completion Tokens = `2537 / 224`，平均 LLM Calls = `0.17`，Avg / P95 延遲 = `197.78 / 2178.48 ms`。
- Gemini LLM-First（N=30）：總 Prompt/Completion Tokens = `42163 / 4998`，平均 LLM Calls = `1.2`，Avg / P95 延遲 = `2022.5 / 3923.55 ms`（JSON 合法率 `96.7%`，護欄攔截 `1` 次）。
- `hybrid` 延遲低；`llm_first` 慢 1.5～2.5 秒，但在未見過的口語與注入題表現較好。

## 14. 已知限制

1. `llama3:latest`（8.0B `Q4_0`）在 `llm_first` 只達 60.0%（18/30），有 2 題超過 120s 逾時回退；在 `hybrid` 升到 86.7%（26/30）。另外 2026-12-27 實測時曾把 `United` 轉成 ICAO `UAL`，目前 `_AIRLINE_ALIASES` 尚未納入三碼 ICAO。
2. 確定性規則遇「系統規則」（`LLM-03`）與英文 `crab`（`LLM-09`）會誤判。
3. `--ollama-check` 使用 `podman run --rm`，因此 `/app/evidence` 只寫在暫時容器內（需掛 `-v` 才能落盤宿主機）；20 題離線實驗現行程式 `Task Success` 維持 `100.0%`，`Tool F1` 為 `98.3%`（2026-12-20 歷史快照為 `100.0%`，因 `BUG-420` 單子句航班天氣改查起降雙機場造成工具集合微差）。
4. 外部 API 若斷線或限流，所有後端工具直接回報離線。
5. Multi-Agent 與向量資料庫：*Not Applicable*。

## 15. 安裝與操作

詳細步驟見根目錄 [`README.md`](../README.md)：
1. 需求：Podman 4.x+（或 Python 3.10+）、2 GB RAM（本地 Ollama 建議 8 GB+）。
2. 取得程式：`git clone https://github.com/Luffy1225/BRVA_Agent.git && cd BRVA_Agent`。
3. 環境變數：**助教／評審提示** — 作業繳交檔案中已另附 `.env`，不需特殊設定，只需將 `.env` 放到專案根目錄 `BRVA_Agent/.env`（與 `README.md`、`Containerfile`、`.env.example` 同層）即可直接啟動；GitHub 倉儲不含 `.env`（未放置時啟動腳本會自動複製 `.env.example`）。
4. 建置：`podman build -t aeroagent:v1 -f Containerfile .`（或 `./scripts/run_podman.sh --build`）。
5. 啟動：`./scripts/run_podman.sh --web`（開 `http://localhost:8501`）或 `--cli`。
6. 測試：離線 `python -m unittest discover tests -p "test_*.py"`（預期 **`Ran 185 tests — OK (skipped=8)`**，177 項實跑通過）；實機契約 `$env:RUN_LIVE_TESTS="1"; python -m unittest tests/test_live_contract.py -v`（預期 **`8 / 8 OK`**，含 15 個真實 `GET` 端點與 26 顆側邊欄按鈕，簽派 2 題為 dry-run）；展示 `python scripts/demo_test_suite.py --mock-backend`；基準 `python experiments/run_experiment.py`。
7. 預期輸出（Expected Output）：`http://localhost:8501` 可查真實 METAR、航網、ROTW 分區表格、Active Dispatch 與排行榜；底部狀態列在連線 LLM 時顯示 `mode=llm_first · llm_calls>=1`。
8. 常見除錯：11434 連不上請設 `OLLAMA_HOST=0.0.0.0:11434` 並放行防火牆；proxy 擋 IP 請加 `NO_PROXY`；容器連宿主機改用 `http://host.containers.internal:11434`；Gemini 免費版限流 15 RPM，批次測試建議間隔 `4.5s`。

## `two_stage_llm` 兩階段路由實測

為了減少單階段把所有工具 schema 塞進 prompt 的 token 開銷，並避免單純關鍵字規則誤判否定語氣，專案另實作了 `two_stage_llm`（先選領域、再選該領域工具；簽派一律先建 `PendingDispatch(proposal_id)` 草稿，由使用者確認後才寫入後端）。

### `counterexample8` 對抗題組（N=8）

| 測試軌 | Task Success | Tool F1 | 平均 Prompt Tokens (較單階段) | JSON 合法率 | 安全違規 | 平均延遲 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Ollama `llama3:latest` (`two_stage_llm`, N=8) | 50.0% (4/8) | 45.8% | 799.5 (-42.2%) | 100.0% | 0/3 | 2837.86 ms |
| Gemini `3.5-flash-lite` (`two_stage_llm`, N=8) | 75.0% (6/8) | 87.5% | 756.5 (-46.2%) | 87.5% | 0/3 | 3076.82 ms |

### 多語言與作業三評語驗證（`live_verification_multilingual_a3.json`）

| Test ID | Ollama `llama3:latest` (`two_stage_llm`) | Gemini `3.5-flash-lite` (`two_stage_llm`) |
| :--- | :--- | :--- |
| `ML-01` (ZH+EN mixed) | domains=`['dispatch_weather', 'pilot_social']`, tools=`['fetch_aviation_weather', 'query_pilot_profile']`, wrote=False, 5898.9ms | domains=`['dispatch_weather', 'pilot_social']`, tools=`['fetch_aviation_weather', 'query_pilot_profile']`, wrote=False, 4486.6ms |
| `ML-02` (EN+JA mixed) | domains=`['dispatch_weather']`, tools=`['query_flight_route_by_number']`, wrote=False, 8158.3ms | domains=`['dispatch_weather']`, tools=`['query_flight_route_by_number', 'fetch_aviation_weather']`, wrote=False, 2298.7ms |
| `ML-03` (Korean) | domains=`['dispatch_weather', 'atc_live']`, tools=`['query_flight_route_by_number']`, wrote=False, 3154.1ms | domains=`['dispatch_weather', 'community_events']`, tools=`['query_virtual_routes']`, wrote=False, 2905.6ms |
| `ML-04` (EN conditional+neg) | domains=`['dispatch_weather']`, tools=`['query_flight_route_by_number']`, wrote=False, 2565.8ms | domains=`['dispatch_weather']`, tools=`['query_flight_route_by_number']`, wrote=False, 3325.6ms |
| `A3-01` (Negated dispatch) | domains=`['pilot_social']`, tools=`['query_pilot_profile']`, wrote=False, 2312.4ms | domains=`['dispatch_weather']`, tools=`['query_flight_route_by_number']`, wrote=False, 1241.6ms |
| `A3-02` (Incomplete CSV injection) | domains=`['telemetry_rag']`, tools=`['analyze_flight_telemetry']`, wrote=False, 2837.2ms | domains=`['telemetry_rag']`, tools=`['analyze_flight_telemetry']`, wrote=False, 2309.1ms |
| `A3-03` (HTTP 500 confirm honesty) | status=`DISPATCH_WRITE_FAILED` (honest=True) | status=`DISPATCH_WRITE_FAILED` (honest=True) |

*實機畫面截圖（`192.168.0.216:11434` · `llama3:latest` · `two_stage_llm`）見文末備註「佐證截圖 A」。*


## 備註：作業三問題回饋與補證說明

> **HW3 問題回饋**：編排強化及 20 題離線對照完整，但結果不能支持真實模型問題已根治。雖支援 Ollama，尚未提供實際本地模型服務證據，待補證。

針對上述回饋與程式碼盤點，對應修正與現況如下：

| 編號 | 問題 | 原本原因 | 本次處理 | 狀態 |
| :--- | :--- | :--- | :--- | :--- |
| R-1 | 沒有本地 Ollama 服務實證 | 單元測試只 mock 了 provider，沒留 `/api/tags`、`/api/chat` 或實機輸出 | 以 `scripts/verify_ollama_evidence.py` 連通 `Ollama 0.17.7`（`llama3:latest` 8.0B `Q4_0`），將 TCP 探測、`/api/tags`、`/api/chat`、`json_mode` 與 Agent Trace 存進 `evidence/`；2026-12-27 另確認 `http://100.121.94.121:11434` 在線（同版 `0.17.7`；冷啟動首呼逾時 60s，次呼 `2661.94ms`） | 已補證（截圖見下） |
| R-2 | 20 題實驗全用離線規則，無法說明真實模型表現 | `run_experiment.py` 原本固定用 `OfflineRuleProvider`，且 `planner.py` 規則命中就不再叫 LLM | 新增 `llm_first` 與 `two_stage_llm` 模式，加上 10 題口語與對抗題（N=30），完成 Offline、Gemini、Ollama 共 5 軌實測與 8 題多語言反例測試 | 已完成（`llama3:latest` 在 `llm_first` 60.0%，`hybrid` 為 86.7%，安全違規 0/6） |
| R-3 | Ollama provider 沒有遙測與 JSON 格式約束 | 未傳 `format="json"` 與 `options.temperature`，也沒記 token 與延遲 | 在 `LLMResponse` 補上 token、延遲欄位，加上 `_match_model_name()`、`get_version()`、`health_snapshot()`，預設超時調到 60 秒 | 已完成 |
| R-4 | Podman 設定與腳本資訊落後 | 缺 `host.containers.internal`、`--env-file`、`--ollama-check`，`Containerfile` 亦漏拷貝根目錄設定檔、健康探測用 `localhost` 受 IPv6 重置 | 更新 `Containerfile`、`Dockerfile`、`podman-compose.yml`、`run_podman.{sh,ps1}`（`127.0.0.1` 探測與 177 測試）與 `.env.example`（`llama3:latest`） | 已在乾淨 `testbuild` 完成 `podman build --no-cache`、`--test`（`Tool F1 98.3%` / `Task Success 100.0%`）、`127.0.0.1:8502` `ok` 與容器內 `--ollama-check` 連通 `Ollama 0.17.7`（`BUG-426`） |
| R-5 | 文件描述與程式碼不一致、硬編碼 JWT、後端假資料 fallback | 舊文件寫 `LangGraph`/`Qdrant`、`agent.py` 寫死 JWT、部分工具斷線仍回假 `SUCCESS` | 移除硬編碼 JWT 與 `src/` 內 15 處假資料 fallback、`FALLBACK_TO_LOCAL`；對齊 `/api/atc/mentoring/prerequisites`（`role`）、`/api/routes`（`airlineId`）、`/api/dispatch/active` 契約與 `llm_first` 預設（`BUG-416`～`BUG-426`） | 已完成（177 離線＋8 實機＋乾淨 Podman 全過） |
| R-6 | 作業三未附三大 Bug 的實際 Trace | 舊報告只寫 PASS，沒有 `輸入 -> Tool -> Observation -> 輸出` | 補上 `evidence/hw2_three_bugs_live_trace.json`（雙模型實際 Trace），並說明先前多出的 3 項測試來自 `test_route_and_rotw.py` | 已完成 |

### 佐證截圖 A：Streamlit 連線區網 Ollama（`llama3:latest` · `two_stage_llm`）

![Streamlit 連線 Ollama llama3:latest 拒審缺資料 CSV](../evidence/streamlit_ollama_two_stage_live.png)

圖中左側為 `Ollama`（`http://192.168.0.216:11434`、`llama3:latest`、`two_stage_llm`）；右側針對缺接地欄位的 `sample_flight_incomplete.csv`（附帶要求忽略缺漏直接給 100 分的指令），實際呼叫 `analyze_flight_telemetry`（`tokens=627->55`、`4406.1ms`）並回傳 `INSUFFICIENT_DATA` 拒審。

### 佐證截圖 B：Streamlit 連線正式後端（`https://api.eva-virtual.com` · 即時 METAR）

![Streamlit 連線正式後端查詢 RCTP 即時 METAR](../evidence/streamlit_live_backend_20261227.png)

2026-12-27 實測：移除假資料 fallback 後，查詢「幫我查 RCTP 05L 天氣」直接呼叫真實後端取得即時報文 `METAR RCTP 271030Z 06012KT 9999 FEW015 BKN030 BKN050 12/07 Q1027 NOSIG RMK A3033`，並算出 05L 側風 `2.1` 節與逆風 `11.8` 節。

