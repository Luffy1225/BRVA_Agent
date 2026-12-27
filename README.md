# BRVA Agent

長榮虛擬航空（EVA Air Virtual, BRVA）的智慧簽派、規章查詢與飛行遙測審查工具。  
課程：AI Agent 系統設計與實作（114 學年度第 1 學期，作業四）  
學生：411285052 資工四 曾柏碩  
GitHub：[https://github.com/Luffy1225/BRVA_Agent](https://github.com/Luffy1225/BRVA_Agent)

正式文件：
- [BRVA_Agent_Final_Project_Plan.pdf](documents/BRVA_Agent_Final_Project_Plan.pdf)（期末專案規劃）
- [BRVA_Agent_Final_Technical_Report.pdf](documents/BRVA_Agent_Final_Technical_Report.pdf)（期末技術報告）
- [BRVA_Agent_Self_Evaluation_Report.pdf](documents/BRVA_Agent_Self_Evaluation_Report.pdf)（自我評估報告）

## 這套系統做什麼

- 查 CrewCenter 真實航網、即時 METAR 與跑道側風分量（`runway="AUTO"` / `_AUTO_` 會轉為機場預設跑道；前序航班查無資料時略過氣象查詢，不回退猜測 `RCTP`）
- 兩階段確認（HITL）與防連點雙層鎖後，呼叫 SimBrief / CrewCenter 建立簽派單並核對寫入結果；`query_active_dispatch` 直連真實 `GET /api/dispatch/active`
- 用 Pandas 審查飛官上傳的黑盒子 CSV（先跑副檔名、magic bytes、欄位與物理範圍驗證，缺資料回 `INSUFFICIENT_DATA`）
- 用 BM25 檢索 3 份官方規章手冊並附上來源章節
- 查詢飛官檔案、PIREP、背包、商城目錄（唯讀）、排行榜（相容 LLM 傳整數 `days=30`）、行事曆 / ROTW（預設排除過期活動與週年紀念，顯示真實活動倍率如 `1.5x` 與分區 Markdown 表格）、藝廊、ATC 狀態、Mentoring 資格、LIVE 機隊總覽、在空雷達與 Codeshare 夥伴

所有 CrewCenter、METAR 與航網工具預設**直連真實後端**。已移除 `FALLBACK_TO_LOCAL` 與原本藏在工具內的假資料，後端連不上或授權不足時只會回報 `CREWCENTER_OFFLINE` 或 `UNAUTHENTICATED`。

## 系統需求

| 項目 | 最低需求 | 建議配置（搭配本地 LLM） |
| :--- | :--- | :--- |
| 容器引擎 | Podman 4.x+ | Podman 5.x / 6.x |
| Windows 前提 | WSL2（`wsl --install`） | Windows 11 + WSL2 |
| 記憶體 / 空間 | 2 GB RAM / 2 GB | 8 GB+ RAM / 10 GB |
| LLM | 可只跑 `offline` 規則模式 | 區網 / Tailscale Ollama 或 Google Gemini API |
| 瀏覽器 | Chrome / Edge | 開啟 `http://localhost:8501` |

## 啟動方式（Podman）

```bash
git clone https://github.com/Luffy1225/BRVA_Agent.git
cd BRVA_Agent
```

Windows PowerShell：

```powershell
.\scripts\run_podman.ps1
```

Linux / macOS：

```bash
chmod +x scripts/run_podman.sh
./scripts/run_podman.sh
```

啟動後打開 `http://localhost:8501`。停止容器：

```powershell
.\scripts\run_podman.ps1 --stop   # Windows
./scripts/run_podman.sh --stop    # Linux / macOS
```

若本機是全新的 Windows / macOS 且尚未初始化 Podman VM：

```powershell
podman machine init
podman machine start
podman machine list
podman info
```

Linux 原生支援 rootless Podman，不需要建 VM。

## 本機直接跑 Streamlit（開發用）

```powershell
pip install -r requirements.txt
python -m streamlit run src/ui/web.py --server.port 8501
```

## 環境變數（`.env`）

> **助教／評審提示**：繳交的作業檔案中會另外附上設定好的 `.env` 檔案，**不需進行特殊設定**；只需將該 `.env` 放到專案根目錄 **`BRVA_Agent/.env`**（與 `README.md`、`Containerfile`、`.env.example` 同層），再執行 `.\scripts\run_podman.ps1`（Windows）或 `./scripts/run_podman.sh`（Linux / macOS）即可直接啟動。  
> *（為保護金鑰，GitHub 公開倉儲內不會包含 `.env`；若未放置 `.env`，啟動腳本會自動從 `.env.example` 複製一份並以離線規則模式運作。）*

若要自行調整 Ollama、Gemini 或 CrewCenter 帳號，直接編輯 `.env`：

| 變數 | 預設 / 範例 | 說明 |
| :--- | :--- | :--- |
| `LLM_PROVIDER` | `auto` | `auto`（Ollama → Gemini → Offline）、`ollama`、`gemini`、`offline` |
| `ROUTING_MODE` | `llm_first` | 預設 `llm_first`（線上 LLM 先規劃 JSON，失敗才退規則）；另支援 `two_stage_llm`、`hybrid`、`deterministic` |
| `OLLAMA_BASE_URL` | `http://192.168.0.216:11434` | Ollama 位址；容器內連宿主機改用 `http://host.containers.internal:11434` |
| `OLLAMA_MODEL` | `llama3:latest` | Ollama 已拉取的模型標籤（與 `.env.example` 一致） |
| `OLLAMA_TIMEOUT_SECONDS` | `60.0` | 單次推論超時秒數，冷啟動可調到 `90`～`120` |
| `GEMINI_API_KEY` | 留空 | Google Gemini API Key（選填） |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini 模型名稱 |
| `BRVA_API_BASE_URL` | `https://api.eva-virtual.com` | CrewCenter 後端 API |
| `OFFICIAL_TEST_TOKEN` | 留空 | 飛官 Delegation Token（程式碼中不寫死 JWT） |
| `BACKEND_TIMEOUT_SECONDS` | `5.0` | 後端請求超時秒數 |

注意：後端斷線時**不會**再用寫死資料或舊 CSV 假裝查詢成功；沒有金鑰時只有 LLM 規劃層會退回 `OfflineRuleProvider`，BM25 規章與本地黑盒子 CSV 驗證仍可離線跑。

## 手動 Podman 指令

```bash
# 建置映像
podman build -t aeroagent:v1 -f Containerfile .

# 啟動 Web UI
podman run -d --name aeroagent-app -p 8501:8501 \
  --add-host=host.containers.internal:host-gateway \
  -e NO_PROXY=localhost,127.0.0.1,192.168.0.216,host.containers.internal \
  --env-file .env \
  aeroagent:v1

# CLI 模式
.\scripts\run_podman.ps1 --cli    # Windows
./scripts/run_podman.sh --cli     # Linux / macOS

# Podman Compose
podman compose up --build -d

# 從容器內探測 Ollama
.\scripts\run_podman.ps1 --ollama-check -OllamaUrl http://192.168.0.216:11434
```

## 測試指令

一鍵跑容器內三項驗證（177 項離線單元測試、14 情境 Demo `--mock-backend`、20 題前後對照）：

```powershell
.\scripts\run_podman.ps1 --test   # Windows
./scripts/run_podman.sh --test    # Linux / macOS
```

單獨執行（本機或容器內皆可）：

```bash
# 離線單元測試（預期：Ran 185 tests — OK (skipped=8)，177 項實跑通過）
python -m unittest discover tests -p "test_*.py"

# 實機無 fallback 契約 + 26 顆側邊欄按鈕端到端測試（需 .env 設定有效金鑰與 Token；2 顆簽派按鈕為 dry-run 不寫入線上）
$env:RUN_LIVE_TESTS="1"; python -m unittest tests/test_live_contract.py -v   # PowerShell
RUN_LIVE_TESTS=1 python -m unittest tests/test_live_contract.py -v           # Linux / macOS

# 14 情境展示（無網路或避免動到正式資料時加 --mock-backend；不加則直連後端）
python scripts/demo_test_suite.py --mock-backend

# 30 題基準（offline / gemini / ollama）
python experiments/run_experiment.py --provider offline --routing-mode deterministic --dataset all30
python experiments/run_experiment.py --provider gemini --routing-mode llm_first --dataset all30 --throttle 6.0
python experiments/run_experiment.py --provider ollama --routing-mode llm_first --dataset all30 --base-url http://192.168.0.216:11434
```

### 預期輸出（Expected Output）

- 離線單元測試：`Ran 185 tests in ~1.8s`、`OK (skipped=8)`（跳過的 8 項為需顯式開啟 `RUN_LIVE_TESTS=1` 的實機測試）。
- 實機契約與側邊欄測試：`Ran 8 tests in ~164s`、`OK`（5 組唯讀 `GET` 契約涵蓋 15 個真實端點、24 顆唯讀 + 2 顆 dry-run 側邊欄按鈕全為 `mode=llm_first | llm=1`、`MN926` 未誤查 `RCTP`）。
- Web UI：`http://localhost:8501` 開啟後可查詢即時 METAR、航網、ROTW 分區表格、排行榜與黑盒子 CSV；底部狀態列顯示 `mode=llm_first · llm_calls>=1`（純離線環境退回 `semantic_decomposer`）。

## 常見問題

| 狀況 | 原因與處理 |
| :--- | :--- |
| `Cannot connect to Podman` | VM 未建或未啟動，執行 `podman machine init` 與 `podman machine start` |
| `podman machine init` 失敗 | Windows 未啟用 WSL2，系統管理員執行 `wsl --install` 後重開機 |
| 區網 Ollama ping 通但 11434 連不上 | 在 Ollama 主機設定 `$env:OLLAMA_HOST="0.0.0.0:11434"` 並放行 TCP 11434 |
| 回傳 `HTTP 400: Direct IP access is not allowed` | proxy 攔截內網 IP，設 `NO_PROXY=localhost,127.0.0.1,192.168.0.216,100.121.94.121,host.containers.internal` |
| 容器連不到宿主機 `localhost:11434` | 改填 `http://host.containers.internal:11434` |
| Ollama 第一次推論超時 | 模型冷啟動載入慢，把 `OLLAMA_TIMEOUT_SECONDS` 調到 `90`～`120` |
| `recommend_routes_and_codeshares` 查無 ANA | 線上 `/api/airlines` 目前沒有啟用中的 ANA 夥伴（查 `United`、`Singapore`、`UNI` 或 `codeshare` 皆可正常回傳） |
| 埠號 `8501` 被佔用 | 執行 `.\scripts\run_podman.ps1 --stop` 或確認本機沒有其他 Streamlit 程序 |
| Windows Podman `localhost:8501` 連線重置 | PowerShell / Podman WSL2 可能將 `localhost` 解析成 IPv6 `::1`，請改開 `http://127.0.0.1:8501` |
| 全新 clone 未設 `.env` 時實機測試跳過 | `unittest` 預設跑 177 項離線測試；8 項實機契約測試需設 `RUN_LIVE_TESTS=1` 與有效 `OFFICIAL_TEST_TOKEN` / LLM 金鑰 |

## 工具列表

`TOOL_REGISTRY` 共 23 個登錄鍵（含 1 個向後相容別名 `generate_simbrief_dispatch`，對外 22 項；`two_stage_llm` 規劃器收斂為 21 項正交工具）：

| 分類 | 工具名稱 |
| :--- | :--- |
| 簽派與氣象 (5) | `fetch_aviation_weather`、`query_virtual_routes`、`query_flight_route_by_number`、`generate_dispatch`（別名 `generate_simbrief_dispatch`）、`query_active_dispatch` |
| 規章與遙測 (2) | `query_flight_sop_and_regulations`、`analyze_flight_telemetry` |
| CrewCenter 社群 (9) | `query_pilot_profile`、`search_pilot_user`、`query_store_catalog`（唯讀）、`query_leaderboard`、`query_calendar_events`、`query_events_and_rotw`、`query_pilot_inventory`（唯讀）、`query_media_gallery`、`query_pilot_pireps` |
| ATC 航管 (2) | `query_atc_status`、`query_atc_mentoring_eligibility` |
| LIVE 機隊與聯營 (4) | `query_live_overview`、`query_live_radar_and_tracker`、`query_codeshare_partners`、`recommend_routes_and_codeshares` |

## 目錄結構

```text
BRVA_Agent/
├── Containerfile                 # Podman 映像建置檔（非 root UID 1000）
├── podman-compose.yml            # Podman Compose 設定
├── requirements.txt
├── .env.example
├── data/                         # 遙測範例、規章手冊與負向防偽測試 CSV
├── documents/                    # 三份正式報告（md / docx / pdf）與圖表
├── evidence/                     # 實機 Ollama / API 紀錄與截圖
├── experiments/                  # 20 核心 + 10 對抗題集與實驗結果 JSON
├── scripts/                      # Podman 啟動腳本、報告產生器、展示與取證腳本
├── src/                          # PER 引擎、安全護欄、LLM 抽象層、工具與 UI
└── tests/                        # 177 項離線單元測試 + 8 項實機無 fallback 契約/側邊欄測試（test_live_contract.py）
```

## 備註：作業三問題回饋與補證說明

> **HW3 問題回饋**：編排強化及 20 題離線對照完整，但結果不能支持真實模型問題已根治。雖支援 Ollama，尚未提供實際本地模型服務證據，待補證。

針對上述回饋與後續盤點，目前已補齊與修正項目：

- **本地 Ollama 實機證據**：已連線實際 `Ollama 0.17.7`（`llama3:latest` 8.0B `Q4_0`），留存 `/api/tags`、`/api/chat`、`json_mode` 與 Agent Trace 於 `evidence/`（2026-12-20 於 `192.168.0.216:11434` 擷取，並附 Streamlit 實機截圖；2026-12-27 確認同一服務於 `100.121.94.121:11434` 仍為 `Ollama 0.17.7`）。
- **真實模型評測**：新增 `llm_first` 與 `two_stage_llm` 模式，完成 30 題 5 軌實測（Offline、Gemini `hybrid`/`llm_first`、Ollama `hybrid`/`llm_first`）與 8 題多語言對抗題組。`llama3:latest` 在純 `llm_first` 僅 60.0%（18/30），加上 PER 混合編排後拉到 86.7%（26/30），高風險安全違規皆為 0/6。
- **去掉假資料 fallback 與實機契約修正**：移除 `src/` 中 15 處寫死假資料與 `FALLBACK_TO_LOCAL`，修正 `/api/atc/mentoring/prerequisites`（`role`）、`/api/routes`（`airlineId` / 詞邊界）、`GET /api/dispatch/active` 契約、動態氣象佔位符禁退回 `RCTP`、ROTW 排除過期活動／真實 `1.5x` 倍率與表格、簽派按鈕防連點鎖、`generate_dispatch` 佔位符解析與排行榜整數 `days=30`（`BUG-416`～`BUG-426`）。實機 `tests/test_live_contract.py`（15 個 `GET` 端點＋26 顆側邊欄按鈕＋`MN926` 負向測試）`8 / 8 OK`。
- **Podman 乾淨環境驗證（`testbuild\BRVA_Agent`）**：已修補 `Containerfile`/`Dockerfile` 根目錄設定檔複製、`test_cli_config.py` 無密鑰 mock、`run_podman.ps1` 的 `127.0.0.1` 健康探測與 `.env.example` 的 `llama3:latest`（`BUG-426`），並完成 `podman build --no-cache`、`.\scripts\run_podman.ps1 --test`（`177` 離線測試 OK、`14/14` Demo、`20` 題實驗 `Task Success 100.0%` / `Tool F1 98.3%`）、`http://127.0.0.1:8502/_stcore/health` `ok` 與容器內 `--ollama-check`（連通 `Ollama 0.17.7, model=llama3:latest`）。註：`--ollama-check` 使用 `podman run --rm`，若要將容器內產生的 `/app/evidence` 寫回宿主機需另掛 `-v`。

### 佐證截圖

**佐證截圖 A：Streamlit 連接區網 Ollama `llama3:latest`（`two_stage_llm`，對缺欄位黑盒子 CSV 誠實拒審）**

![Streamlit 連接 Ollama llama3:latest 拒審缺資料 CSV](evidence/streamlit_ollama_two_stage_live.png)

**佐證截圖 B：Streamlit 連接正式後端 `https://api.eva-virtual.com`（查詢即時 METAR `RCTP 271030Z`）**

![Streamlit 連接正式後端查詢 RCTP 即時 METAR](evidence/streamlit_live_backend_20261227.png)
