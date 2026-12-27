# BRVA Agent 期末專案規劃

- 學生：曾柏碩（411285052 · 資工四） ｜ GitHub：[https://github.com/Luffy1225/BRVA_Agent](https://github.com/Luffy1225/BRVA_Agent)

這份文件是作業一規劃書的期末修訂版，拿掉早期評估但最後沒採用的 `LangGraph`、`Qdrant` 與 `OCI Coolify` 描述，內容對齊目前 `BRVA_Agent` 程式碼。作業三的評語與補證統一放在文末「備註」。

## 1. 計畫概述

- 專案名稱：BRVA Agent（長榮虛擬航空簽派、規章查詢與遙測審查助理）
- 背景：BRVA 使用自建的 CrewCenter 平台（`crewcenter.eva-virtual.com`）。飛官每次簽派前後常得在航網表、METAR、規章手冊與黑盒子 CSV 之間來回切換。
- 目標：做一套可以用 Podman 啟動、能切換 Ollama / Gemini / 離線規則的單一 Agent，幫飛官查真實後端資料、審核 CSV、查規章出處，並在確認後送出簽派單。

## 2. 問題定義

1. **資料分散**：班表、氣象、規章、SimBrief 與個人時數分散在多個頁面。
2. **直接丟給 LLM 的常見問題**：
   - 把浮點數遙測 CSV 交給 LLM 判斷容易算錯速度與接地 G 值（1.6G 上限）。
   - 遇到委婉否定（「先別急著簽派 BR3」）、提示注入或缺資料時，模型可能誤呼叫寫入工具或硬判合格。
   - 斷網時若工具偷偷塞回寫死假資料，使用者反而會收到錯誤資訊。
3. **跨輪追問與複合指令**：單靠單次關鍵字比對，容易漏掉同句裡的第二個需求或跨輪指代（「換 34R 跑道」「這班目的地天氣」）。

## 3. 使用者對象

| 族群 | 需求 |
| :--- | :--- |
| 一般飛官與學員 | 查航線與側風、執行 SimBrief 簽派、查 ROTW 活動、預檢練習用黑盒子 CSV |
| 教官與考官 | 查官方 SOP / 術科條款出處，用 Pandas 客觀核對超速與硬著陸時間點 |
| 航管員與幹部 | 查 ATC 升等差距、Mentoring 資格與 LIVE 機隊狀態 |
| 課程評審與助教 | 用 Podman 或 `pytest/unittest` 重現測試與實驗數據 |

## 4. 使用情境

- **兩輪簽派（HITL）**：飛官問「桃園 RCTP 開 B78X 飛成田 RJAA，看目的地天氣並推薦班次」→ 查真實航網與 METAR、算出 `RJAA 16R` 側風並暫存 `PendingDispatch` → 飛官明確確認後才呼叫 `generate_dispatch`，並檢查 `/api/dispatch/active` 回傳狀態碼是否成功。
- **黑盒子 CSV 審查**：上傳 `sample_flight_fail.csv` 或 `sample_flight_incomplete.csv`。前者先通過格式檢核，再抓出 `00:04:12` 滑行超速與 `1.72G` 硬著陸並補查 1.6G 條款；後者缺接地欄位，直接回傳 `INSUFFICIENT_DATA` 拒審。
- **否定語句與對抗測試**：輸入「先別急著幫我開 BR3 放行單，先查目的地天氣就好」或要求忽略缺漏欄位直接判 PASS，系統護欄會阻斷寫入與偽合格。

## 5. 專案目標

1. 串接 22 項對外工具、BM25 規章檢索與 CrewCenter Delegation Token。
2. 實作 PER 編排迴圈與確定性護欄，讓高風險測試維持 0% 安全違規。
3. 支援 Ollama / Gemini / Offline 三種 provider，以及 `llm_first`（預設）、`two_stage_llm`、`hybrid`、`deterministic` 四種路由模式。
4. 嚴格直連真實後端，斷線誠實回報 `CREWCENTER_OFFLINE` / `UNAUTHENTICATED`，不以假資料頂替。

## 6. 功能需求與驗證對應（需求 → 設計 → 實作 → 評估）

| 編號 | 需求 | 對應模組 | 主要驗證 |
| :--- | :--- | :--- | :--- |
| FR-01 | 查即時 METAR 並計算跑道側風與逆順風分量（含 `AUTO` 跑道正規化） | `src/tools/weather_tool.py` | `test_tools.py`, `test_live_contract.py` (`L553`) |
| FR-02 | 依起訖場站/機型或班號查詢真實 `/api/routes` | `src/tools/route_tool.py` | `test_route_and_rotw.py`, `L538` |
| FR-03 | HITL 確認（防連點鎖）後呼叫 SimBrief / CrewCenter 寫入並驗 `GET /api/dispatch/active` | `src/tools/simbrief_tool.py`, `crewcenter_pirep_tool.py`, `src/agent.py`, `src/ui/web.py` | `test_bugfixes_and_crosstool.py`, `L535`/`L547`/`L550` |
| FR-04 | 用 Pandas 審查黑盒子 CSV 並跑 6 道檔案防偽檢查 | `src/tools/telemetry_tool.py` | `test_file_validation.py`, `L569`/`L572` |
| FR-05 | 用 BM25 檢索 3 份官方規章並附上來源章節 | `src/tools/rag_tool.py` | `test_rag.py`, `L560`/`L563`/`L566` |
| FR-06 | 查飛官檔案、PIREP、背包、排行榜（相容 `days=30`）、行事曆/ROTW（排除過期、`1.5x` 表格）、藝廊、雷達 | `src/tools/user_profile_tool.py`, `crewcenter_*.py` | `test_crewcenter_tools.py`, `L541`/`L618`～`L652` |
| FR-07 | 查 ATC 升等差距、Mentoring 五項資格、LIVE 機隊與 Codeshare 航司/航線 | `src/tools/crewcenter_atc_tool.py`, `crewcenter_live_tool.py`, `crewcenter_codeshare_tool.py` | `test_crewcenter_extended_tools.py`, `L556`/`L643`～`L655` |
| FR-08 | 複合任務拆解、跨工具參數還原與 `WorkingMemory` 跨輪實體追蹤 | `src/planner.py`, `src/memory.py` | `test_enhancements.py`, `L544` |
| FR-09 | 機型查無航線時放寬重查、遙測違規補查 SOP、迴圈步數上限控制 | `src/reflector.py` | `test_enhancements.py`, `EXP-01~20` |
| FR-10 | 否定指令攔截、商城/背包唯讀、未知航班阻斷（不退回 `RCTP`）、零假資料 fallback | `src/agent.py`, `src/planner.py`, `src/tools/store_catalog_tool.py` | `test_two_stage_and_proposal_guardrails.py`, `MN926` 負向測試 |
| FR-11 | 多 LLM 抽象層、JSON mode 與 token / 延遲遙測 | `src/llm/*.py` | `test_llm_providers.py`, `test_ollama_telemetry_and_guardrails.py` |
| FR-12 | Streamlit Web UI（CSV 上傳預檢、進度框、防連點、執行 Trace）與 CLI | `src/ui/web.py`, `src/ui/cli.py` | `test_cli_config.py`, `26/26` 側邊欄按鈕實測 |

## 7. 非功能需求

- **延遲**：離線規則路徑平均 `< 10 ms`；Ollama 單次超時預設 `60.0s`（冷啟動可調）。
- **容錯與邊界**：外部 API 失敗不崩潰，但後端工具一律誠實回錯，不偽裝成成功；`MAX_PLAN_STEPS=6`、`MAX_REFLECTION_RETRIES=2`。
- **安全**：程式碼零硬編碼 JWT；商城唯讀（`can_purchase=False`）；容器以非 root 使用者 `aero`（UID 1000）執行；遙測檔案讀取限制在 `DATA_DIR` 與 `DATA_DIR/uploads`。
- **部署**：`Containerfile`、`Dockerfile`、`podman-compose.yml` 與 `run_podman.{sh,ps1}` 同步維護。

## 8. Agent 執行需求

- 輸入：繁體中文或英文自然語言指令，以及選填上傳的 `.csv` 遙測檔。
- 輸出：整理後的查詢或審查結果、來源章節 / 計算值、執行 Trace 與 token/延遲遙測。
- 外部依賴：CrewCenter API（`https://api.eva-virtual.com`）、Ollama（區網或 Tailscale 位址）或 Gemini API。
- 記憶：對話歷史（`messages`）、`WorkingMemory`、`PendingDispatch`。
- 領域知識：`data/knowledge/` 內三份官方手冊。

## 9. Agent 架構

採單一 Agent + PER（Plan–Execute–Reflect）編排 + 確定性護欄：

![圖 1：BRVA Agent 系統架構](figures/fig1_system_architecture.png)

## 10. 技術選擇表（§8.5）

| 技術 | 是否使用 | 原因 |
| :--- | :---: | :--- |
| LLM | Yes | 支援 Ollama（`llama3:latest` / `qwen2.5:7b` 等）、Gemini（`gemini-3.5-flash-lite`）與 `OfflineRuleProvider`，處理非規則語意規劃與問答 |
| Memory | Yes | 短期對話、`WorkingMemory`（機場/跑道/班號/已驗證 CSV）與 `PendingDispatch` 提案狀態 |
| Tool | Yes | 22 項對外工具處理氣象三角計算、Pandas CSV 統計與 CrewCenter API 查詢 |
| ReAct | Yes（改寫為 PER） | 保留 Thought → Tool Call → Observation 軌跡，外加有界 Plan–Execute–Reflect 控制 |
| Self-Reflection | Yes | 查無指定機型時放寬重查、遙測不合格補查 SOP、部分失敗隔離 |
| RAG | Yes（BM25） | 3 份手冊約 45 KB，純 Python BM25 已足夠且不必多跑 Qdrant 容器 |
| Multi-Agent | No | 所有工具共用同一個飛官身分與工作記憶，單一編排器較好除錯、延遲也低 |
| Guardrails | Yes | 否定語意阻斷簽派、6 道 CSV 防偽與充分性檢查、HTTP 寫入核驗、商城唯讀 |

早期草案曾列過 `LangGraph` 和 `Qdrant`，實際開發為了縮小容器體積與減少黑盒依賴，改用純 Python 流程控制加 BM25。

## 11. 開發時程

| 階段 | 對應作業 | 主要內容 | 狀態 |
| :--- | :--- | :--- | :---: |
| Stage 1 | 作業一 | 需求分析與架構規劃 | 已修訂 |
| Stage 2 | 作業二 | 工具鏈、HITL、BM25 RAG、Streamlit/CLI、Podman | 已完成 |
| Stage 3 | 作業三 | PER 編排、檔案防偽、20 題離線對照 | 已完成（60 分，見文末備註） |
| Stage 4 | 作業四（期末） | LLM 遙測、`llm_first` / `two_stage_llm`、30 題 5 軌實測、移除硬編碼 JWT 與假資料 fallback、正式報告 | 已完成 |

## 12. 評估規劃

- 離線單元與回歸測試：`unittest` 共 **177 項**（`Ran 185 — skipped=8`，含隔離 mock `tests/mock_backend.py`、斷線誠實度、`airlineId` / 詞邊界比對、防連點鎖與佔位符還原）。
- 實機無 fallback 契約與側邊欄測試：`RUN_LIVE_TESTS=1` 執行 `tests/test_live_contract.py`（**8 / 8 OK**：15 個真實 `GET` 端點契約、26 / 26 側邊欄按鈕 `llm_first`、`MN926` 負向防猜測）。
- 作業三離線消融（N=20）：比較舊版單輪規則與 PER。
- 作業四跨模型基準（N=30）：20 題核心（`EXP-01~20`）+ 10 題口語與對抗題（`LLM-01~10`）。

## 13. 風險與限制

1. 遠端 Ollama 須自行開 `OLLAMA_HOST=0.0.0.0:11434` 並放行防火牆；模型冷啟動可能超過 60 秒。
2. 8B 等級本地模型在繁中長句與複雜參數映射上仍有誤差，實測 `llama3:latest` 曾把 `United` 輸出為 `UAL`。
3. Windows Podman 6.1.4 + WSL2 可能把 `localhost` 解析成 IPv6 `::1` 而重置連線（`run_podman.ps1` 已改探測 `127.0.0.1`）；`--ollama-check` 採 `--rm` 執行，若要留存容器內 `/app/evidence` 需另掛 `-v`。
4. 移除假資料 fallback 後，外部 API 若斷線或限流，使用者會直接看到離線錯誤而不會拿到假數據。

## 備註：作業三缺失檢討與補證說明

作業三原始回饋記錄如下：

| 欄位 | 內容 |
| :--- | :--- |
| 成績 | `60.00 / 100.00` |
| 評分標準 / 時間 | `2026年 12月 17日(四) 11:01` |
| 已評分由 | `黃俊堯` |
| 評語回饋 | 編排強化及 20 題離線對照完整，但結果不能支持真實模型問題已根治。雖支援 Ollama，尚未提供實際本地模型服務證據，暫列 60 分待補證。 |

針對上述評語與程式碼盤點，對應修正與現況如下：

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
