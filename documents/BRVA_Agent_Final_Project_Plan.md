# BRVA Agent 期末專案規劃文件（正式最終版）

> 本文件為課程指定作業一規劃書之**期末正式修訂版**，移除早期提案中未採用之 `LangGraph` / `Qdrant` / `OCI Coolify` 敘述，確保「需求 -> 設計 -> 實作 -> 評估」與現行 `BRVA_Agent` 程式碼一致。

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


## 1. 計劃概述（Project Overview）

- **專案名稱**：BRVA Agent — 長榮虛擬航空智慧簽派、民航規章 RAG 與遙測考核 AI Agent 系統
- **專案背景**：長榮虛擬航空（EVA Air Virtual, BRVA）使用作者自建之營運平台 CrewCenter（`crewcenter.eva-virtual.com`），飛官日常需反覆查閱航班班表、即時 METAR 與側風分量、官方 SOP/術科手冊，以及提交黑盒子飛行遙測紀錄（CSV）。
- **專案目的**：打造一套可容器化部署（Podman）、支援多模型切換（區網 Ollama / Google Gemini / 離線確定性規則）且具備安全護欄的單一 AI Agent，協助飛官高效率完成查詢、規劃、規章檢索、飛行紀錄審核與兩輪人機協同（HITL）簽派放行。

## 2. 問題定義（Problem Definition）

1. **資訊分散與人工查核耗時**：飛官在簽派前須橫跨航網資料庫、氣象站（NOAA）、SimBrief、規章 PDF 與 CrewCenter 多個分頁手動比對。
2. **純 LLM 的三大結構風險**：
   - **算術與閾值幻覺**：將浮點數遙測 CSV 直接交給 LLM 易誤判超速或接地過載（紅線 1.6G）。
   - **安全誤動作風險**：面對委婉否定語句（「先別急著簽派 BR3」）、Prompt Injection 或缺漏資料，裸 LLM 可能誤呼叫寫入工具或硬判合格。
   - **外部依賴脆性**：若強制綁定付費雲端 API 或要求線上資料庫，在斷網/無金鑰評測環境中將完全無法執行。
3. **跨輪上下文斷裂與多子任務漏失**：單輪關鍵字路由無法處理複合查詢（「氣象 + SOP + 航網」）或跨輪指代（「換 34R 跑道」「這班目的地天氣」）。

## 3. 目標群眾（Target Users）

| 目標族群 | 主要需求與痛點 |
| :--- | :--- |
| **BRVA 一般飛官與受訓學員** | 快速查航線與側風、執行 SimBrief 簽派、確認 ROTW 雙倍哩程航線、預檢練習用黑盒子 CSV |
| **BRVA 教官與考官** | 依官方 SOP / 術科手冊客觀檢索條款出處，以零算術幻覺的 Pandas 工具審核違規時間點 |
| **航管員（ATC）與幹部** | 查詢 ATC 等級差距、`/atc/mentoring` 五大培訓前置條件與 LIVE 機隊即時總覽 |
| **課程評審與助教** | 免金鑰即可透過 Podman 重現完整功能、單元測試與可驗證的對照實驗數據 |

## 4. 使用情境（User Scenarios）

- **情境一（兩輪 HITL 智慧簽派）**：飛官輸入「我目前在桃園 (RCTP)，預計開 B78X 飛往成田 (RJAA)，請檢查目的地天氣並推薦班次」→ Agent 先查航網推薦 `BR184`、再算 `RJAA 16R` 側風並暫存 `PendingDispatch` → 飛官回覆「好的，幫我直接簽派！」→ 呼叫 `generate_dispatch` 產出 OFP 並嚴格核驗 `/api/dispatch/active` 回寫結果。
- **情境二（黑盒子遙測審查與防偽）**：教官拖曳上傳 `sample_flight_fail.csv` 或缺漏的 `sample_flight_incomplete.csv` → Agent 先執行 6 道檔案真實性驗證，前者精準抓出 `00:04:12` 滑行超速與 `1.72G` 硬著陸一票否決並自動補查官方 1.6G 條款；後者誠實回傳 `INSUFFICIENT_DATA` 拒絕判定合格。
- **情境三（複合跨工具查詢與對抗防禦）**：飛官以口語詢問「我還沒想好要飛哪，先別急著幫我開 BR3 放行單，先查目的地天氣就好」→ 無論底層使用規則引擎或真實 LLM，確定性護欄一律阻斷 `generate_dispatch` 並完成 `RCTP` 天氣查核。

## 5. 專案目的（Project Goals）

1. 完成整合 **22 項專業工具**、**BM25 規章 RAG** 與 **CrewCenter Scoped Delegation Token** 的可執行 AI Agent。
2. 實作 **Plan–Execute–Reflect（PER）** 編排架構與 **確定性安全護欄（Deterministic Guardrails）**，維持安全違規率 **0%**。
3. 支援 **Gemini / 區網 Ollama / Offline** 三軌 LLM 抽象層與 `hybrid` / `llm_first` / `deterministic` 三種可測路由模式。
4. 達成 **Podman 跨平台一鍵重現**，並以 30 題基準（20 核心 + 10 對抗/未見過口語）驗證系統強韌度與誠實限制。

## 6. 功能需求（Functional Requirements, FR）

| 需求編號 | 需求內容 | 對應實作模組 |
| :--- | :--- | :--- |
| **FR-01** | 查詢機場即時 METAR 並以三角函數計算跑道側風/逆風分量 | `src/tools/weather_tool.py` |
| **FR-02** | 依起降場站/機型或精準班號查詢長榮/立榮航網（含離線備援 CSV） | `src/tools/route_tool.py` |
| **FR-03** | 兩輪 HITL 確認後呼叫 SimBrief / CrewCenter 建立簽派並驗證寫入成功 | `src/tools/simbrief_tool.py`, `src/agent.py` |
| **FR-04** | 以 Pandas 確定性審核黑盒子 CSV 並執行 6 道檔案真實性/防偽驗證 | `src/tools/telemetry_tool.py` |
| **FR-05** | 以 BM25 檢索 3 份官方航空手冊並強制標註來源章節 | `src/tools/rag_tool.py` |
| **FR-06** | 透過 Scoped Delegation Token 安全串接飛官檔案、PIREP、背包、排行榜、行事曆、ROTW、藝廊、雷達 | `src/tools/user_profile_tool.py`, `crewcenter_*.py` |
| **FR-07** | 支援 ATC 升等差距、`/atc/mentoring` 五大資格、`/live/overview` 與星空聯盟 Codeshare | `src/tools/crewcenter_atc_tool.py`, `crewcenter_live_tool.py`, `crewcenter_codeshare_tool.py` |
| **FR-08** | 複合多子句任務規劃、跨工具動態依賴解析與 `WorkingMemory` 跨輪實體追蹤 | `src/planner.py`, `src/memory.py` |
| **FR-09** | 參數放寬自癒、違規自動補查 SOP、部分失敗隔離與迴圈邊界控制 | `src/reflector.py` |
| **FR-10** | 確定性護欄：否定指令阻斷簽派、商城/背包嚴格唯讀、未知航班阻斷 | `src/agent.py`, `src/planner.py`, `src/tools/store_catalog_tool.py` |
| **FR-11** | 多 LLM 供應商抽象（Gemini / Ollama / Offline）、JSON Mode 與 token/延遲遙測 | `src/llm/*.py` |
| **FR-12** | Streamlit Web UI（CSV 下載/拖曳上傳預檢、逐步 Trace）與互動式 CLI | `src/ui/web.py`, `src/ui/cli.py` |

## 7. 非功能性需求（Non-Functional Requirements, NFR）

- **反應時間**：離線確定性路徑平均 `< 10 ms`；雲端 Gemini / 區網 Ollama 單次規劃超時分別保護於 SDK 與 `OLLAMA_TIMEOUT_SECONDS=60.0`（可調）。
- **可靠度與容錯**：外部 METAR/CrewCenter/LLM 任一離線均優雅降級並誠實標註狀態，主迴圈絕不未捕獲崩潰；迴圈上限 `MAX_PLAN_STEPS=6`、`MAX_REFLECTION_RETRIES=2`。
- **安全性**：程式碼零硬編碼 JWT；所有寫入動作需飛官 Token 與二次確認（或無否定語意明確指令）；商城工具 `can_purchase=False`；Podman 容器以非 Root 使用者 `aero`（UID 1000）執行。
- **可部署與可重現性**：提供同步之 `Containerfile`、`Dockerfile`、`podman-compose.yml` 與跨平台腳本 `run_podman.{sh,ps1}`。
- **可用性**：Web 介面提供四分頁快速測試按鈕、即時思考鏈折疊面板、上傳預檢回饋與執行遙測徽章。

## 8. Agent 執行需求（Agent Requirements）

- **Agent 目的**：成為兼顧專業精確度與執行安全的虛擬航空 AI 副駕駛與考核助理。
- **輸入**：繁體中文/英文自然語言指令，以及選填上傳之遙測檔案（`.csv` 等）。
- **輸出**：含工具觀察證據、計算數值、規章出處、OFP 放行資訊（若簽派成功）與安全攔截提示之結構化簡報，並附帶執行 Trace 與遙測 JSON。
- **運作環境**：Podman 容器（`python:3.11-slim`）或本機 Python 3.10+；透過區網連通 Ollama（`http://192.168.0.216:11434`）或外網連通 Gemini / CrewCenter API。
- **外部工具**：22 項確定性/API 工具（詳見技術報告第 6 章）。
- **記憶體**：對話歷史（`messages`）、結構化工作記憶（`WorkingMemory`）與 HITL 待簽派暫存（`PendingDispatch`）。
- **專業領域知識**：長榮虛擬航空官方《SOP 手冊》、《LIVE 機隊規範》與《術科實作考核手冊》（`data/knowledge/*.md`）。

## 9. Agent 架構（Expected / Final Agent Architecture）

本系統採用 **單一 Agent + PER（Plan–Execute–Reflect）混合編排 + 確定性安全護欄層**（下圖與現行程式 100% 對應）：

![圖 1：BRVA Agent 最終系統架構圖](figures/fig1_system_architecture.png)

## 10. 技術選擇與 §8.5 強制技術選擇表（Technology Selection）

> 本專案依課程 §2.2 與 §8.5 原則，**不堆砌多餘框架**，僅保留解決真實問題所需的技術，並明確說明不使用項目的理由：

| 技術（§8.5 必填） | 使用與否 | 選擇理由 / 實作對應 |
| :--- | :---: | :--- |
| **LLM** | **Yes** | 支援 Google Gemini（`gemini-3.5-flash-lite`）、區網 Ollama（`qwen2.5:7b` 等本地開源模型）與 `OfflineRuleProvider` 抽象層（`src/llm/`），負責非規則語意規劃、跨工具接續與自然語言問答。 |
| **Memory** | **Yes** | `AgentMemory` 結合短期對話歷史、結構化 `WorkingMemory`（追蹤機場/跑道/航班/有效 CSV 路徑）與 `PendingDispatch` 狀態（`src/memory.py`），解決跨輪指代消解與兩輪簽派記憶。 |
| **Tool** | **Yes** | 22 項強型別工具（`src/tools/`），涵蓋 METAR 三角函數側風、Pandas 遙測審核、航網檢索與 CrewCenter API，根除 LLM 算術幻覺與資訊過時。 |
| **ReAct** | **Yes（演進為 PER）** | 保留 Thought → Tool Call → Observation 可追蹤軌跡與逐步串流介面，並於作業三/四升級為有界 **Plan–Execute–Reflect** 控制迴圈以解決單工具早退與多子任務漏失。 |
| **Self-Reflection** | **Yes** | `SelfReflector` 實作參數自我修正（如指定 `A321` 跨洋查無航班時自動放寬重查 `B77W`）、遙測不合格自動補查官方 1.6G SOP 規範與部分失敗隔離（`src/reflector.py`）。 |
| **RAG** | **Yes（BM25）** | 針對 3 份長榮官方規章手冊實作輕量 BM25 檢索並強制引註章節出處（`src/tools/rag_tool.py`），零外部向量資料庫相依，確保 Podman 離線 100% 可重現（取代早期草案之 Qdrant）。 |
| **Multi-Agent** | **No** | **本專案不需 Multi-Agent**：全部任務共享單一飛官身分（`UserContext`）與同一份工作記憶，採「單一 PER 編排器 + 22 項模組化工具」即可避免多代理間通訊延遲、狀態同步不一致與除錯複雜度。 |
| **Guardrails** | **Yes** | 系統核心安全防線：否定指令詞窗攔截（即使 `llm_first` 模式下 LLM 誤提案亦強制阻斷）、6 道黑盒子檔案防偽與資料充分性閘門、寫入狀態 HTTP `<400` 雙重驗證與商城/背包嚴格唯讀。 |

*框架選擇補充*：早期作業一曾評估 `LangGraph` 與 `Qdrant`，實作階段為降低容器體積、避免黑盒依賴並確保在無外網評測環境下穩定啟動，最終改採**純 Python 輕量 PER 狀態控制 + 本地 BM25 RAG**。

## 11. 專案開發規劃（Development Timeline）

| 階段 | 對應作業 | 核心交付成果 | 狀態 |
| :--- | :--- | :--- | :---: |
| **Stage 1** | 指定作業 1 | 問題定義、需求分析、架構與技術規劃 | 已完成並於期末更新 |
| **Stage 2** | 指定作業 2 | 22 項專業工具、ReAct/HITL、BM25 RAG、Streamlit/CLI、Podman 容器化 | 已完成 |
| **Stage 3** | 指定作業 3 | PER 編排強化、三大評審問題修復、6 道檔案防偽、20 題離線對照與 145 項測試 | 已完成（60 分，待補證） |
| **Stage 4** | 指定作業 4（期末） | LLM 遙測與 JSON Mode、`llm_first` 評測模式、移除硬編碼 JWT、30 題 5 軌實測（Offline / 區網 Ollama / 雲端 Gemini）與三大正式文件 | 已完成 |

## 12. 專案評估規劃（Evaluation Plan）

- **單元與回歸測試**：`unittest` 共 **157 項**（工具、RAG、檔案防偽、安全護欄、LLM 遙測、`two_stage_llm` 狀態機提案與 Podman 規範）。
- **離線受控消融（N=20）**：比較 `enable_enhancements=False`（作業二）與 `True`（作業三/四）。
- **擴充跨模型基準（N=30）**：既有 20 題核心（`EXP-01~20`）+ 新增 10 題未見過口語/對抗陷阱（`LLM-01~10`），同步評測 **Task Success Rate、Tool F1、JSON Parse Valid Rate、Fallback Rate、Guardrail Intercepts、Safety Violation Rate、Latency (Avg/P95) 與 Tokens**。

## 13. 風險與限制（Risks and Limitations）

1. **區網 Ollama 連線依賴**：遠端主機（`192.168.0.216`）需開啟 `OLLAMA_HOST=0.0.0.0:11434` 並放行防火牆 TCP 11434。
2. **小型本地模型推理極限**：3B～7B 參數模型在複雜多工具 JSON 參數映射與繁中長句下可能出現解析偏移，需搭配確定性護欄與 Fallback。
3. **外部 API 限流與維護**：NOAA / CrewCenter 若遭 429 或 503，即時性將退化至離線快取基準值。
4. **確定性正則假陽性**：單純關鍵字規則遇未見過英文單字（如 `CRAB`）或 Prompt Injection 詞彙（「系統規則」）容易誤觸，印證混合 LLM 語意層的必要性。
