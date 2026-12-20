# BRVA Agent — 長榮虛擬航空智慧簽派與考核 AI Agent 系統

> 課程：AI Agent 系統設計與實作（114 學年度第 1 學期）· 期末最終專案（作業四）  
> 學生：411285052 資訊工程學系四年級 曾柏碩  
> GitHub 倉儲：[https://github.com/Luffy1225/BRVA_Agent](https://github.com/Luffy1225/BRVA_Agent)  
> 正式文件：[`documents/BRVA_Agent_Final_Project_Plan.pdf`](documents/BRVA_Agent_Final_Project_Plan.pdf) ｜ [`documents/BRVA_Agent_Final_Technical_Report.pdf`](documents/BRVA_Agent_Final_Technical_Report.pdf) ｜ [`documents/BRVA_Agent_Self_Evaluation_Report.pdf`](documents/BRVA_Agent_Self_Evaluation_Report.pdf)

本專案全面採用 **Podman** 容器部署（免安裝本機 Python 套件，亦支援零金鑰離線執行）。

---

## 一、 系統需求（System Requirements）

| 項目 | 最低需求 | 建議配置（含本地 LLM） |
| :--- | :--- | :--- |
| **容器引擎（唯一部署方式）** | Podman 4.x+ | Podman 5.x / 6.x |
| **Windows 虛擬化前提** | WSL2（`wsl --install`） | Windows 11 + WSL2 |
| **記憶體 / 硬碟** | 2 GB RAM / 2 GB 可用空間 | 8 GB+ RAM / 10 GB（若本地執行 Ollama） |
| **LLM 推論後端** | **免金鑰離線模式**（`offline`） | 區網 Ollama（例：`http://192.168.0.216:11434`）或 Google Gemini API |
| **瀏覽器** | 任一現代瀏覽器 | Chrome / Edge（存取 `http://localhost:8501`） |

---

## 二、 乾淨環境一鍵部署（Podman 唯一方式）

以下指令會自動完成：**檢查 Podman 狀態 → 自動建立/啟動 Podman VM → 自動產生 `.env` → 自動建置 `aeroagent:v1` → 啟動 Web UI 並等待健康檢查通過**。

```bash
git clone https://github.com/Luffy1225/BRVA_Agent.git
cd BRVA_Agent
```

### Windows PowerShell（一鍵啟動）

```powershell
.\scripts\run_podman.ps1
```

### Linux / macOS（一鍵啟動）

```bash
chmod +x scripts/run_podman.sh
./scripts/run_podman.sh
```

啟動完成後開啟 **`http://localhost:8501`** 即可操作；停止容器請執行：

```powershell
.\scripts\run_podman.ps1 --stop   # Windows
./scripts/run_podman.sh --stop    # Linux / macOS
```

---

## 三、 Podman VM 建置方式（手動步驟說明）

若在全新的 Windows 或 macOS 環境中尚未建立 Podman VM（執行 `podman info` 出現 `Cannot connect to Podman`），可透過上方一鍵腳本自動處理，或依以下手動步驟建置：

### Windows（WSL2 後端）

```powershell
# 1. 安裝 Podman（若尚未安裝）
winget install RedHat.Podman

# 2. 若尚未啟用 WSL2，以系統管理員執行（完成後需重開機）
wsl --install

# 3. 初始化 Podman Linux VM（首次執行需下載映像，約 1～3 分鐘）
podman machine init

# 4. 啟動 Podman VM
podman machine start

# 5. 驗證 Podman 引擎正常運作
podman machine list
podman info
```

### macOS

```bash
# 1. 安裝 Podman
brew install podman

# 2. 初始化並啟動 Podman VM
podman machine init
podman machine start

# 3. 驗證
podman machine list
podman info
```

### Linux

Linux 原生支援 rootless Podman，無須建立 VM，直接安裝並驗證：

```bash
podman --version
podman info
```

---

## 四、 環境變數設定（Environment Variables）

一鍵腳本若偵測不到 `.env`，會自動從 `.env.example` 複製建立（**免金鑰即可離線正常啟動**）。如需串接區網 Ollama、Gemini 或 CrewCenter 帳號，請編輯 `.env`（**開頭必須包含 `.`**）：

| 環境變數 | 必填 | 預設 / 範例 | 說明 |
| :--- | :---: | :--- | :--- |
| **`LLM_PROVIDER`** | 選填 | `auto` | `auto`（Ollama -> Gemini -> Offline）、`ollama`、`gemini`、`offline` |
| **`ROUTING_MODE`** | 選填 | `hybrid` | `hybrid`（確定性快篩 + LLM 語意補位）、`llm_first`（LLM 優先 JSON 規劃，護欄兜底）、`deterministic`（純規則） |
| **`OLLAMA_BASE_URL`** | 選填 | `http://192.168.0.216:11434` | 區網 Ollama 伺服器；容器連宿主機改用 `http://host.containers.internal:11434` |
| **`OLLAMA_MODEL`** | 選填 | `qwen2.5:7b` | 已於 Ollama 拉取之模型標籤（如 `qwen2.5:3b`、`llama3.2:3b`、`llama3`） |
| **`OLLAMA_TIMEOUT_SECONDS`** | 選填 | `60.0` | Ollama 單次推論超時秒數（冷啟動建議 60～120 秒） |
| **`GEMINI_API_KEY`** | 選填 | 留空可離線 | Google Gemini API 金鑰 |
| **`GEMINI_MODEL`** | 選填 | `gemini-3.5-flash-lite` | Gemini 推理模型 |
| **`BRVA_API_BASE_URL`** | 選填 | `https://api.eva-virtual.com` | BRVA CrewCenter 官方後端 API |
| **`OFFICIAL_TEST_TOKEN`** | 選填 | 留空 | CrewCenter Scoped Delegation Token（程式碼零硬編碼 JWT） |
| **`BACKEND_TIMEOUT_SECONDS`** | 選填 | `5.0` | CrewCenter API 預設超時秒數 |
| **`FALLBACK_TO_LOCAL`** | 選填 | `true` | 後端無法連線時啟用本地備援航網與安全計算引擎 |

> **零金鑰容錯**：未設定 `GEMINI_API_KEY` 且 Ollama 離線時，系統自動降級為 `OfflineRuleProvider`，公開航網、METAR 側風計算、BM25 規章 RAG 與黑盒子 6 道檔案防偽驗證皆可離線運作。

---

## 五、 手動 Build / Run / CLI 指令（Podman）

### 1. 建置映像（Build）

```bash
podman build -t aeroagent:v1 -f Containerfile .
# 或：
.\scripts\run_podman.ps1 --build
./scripts/run_podman.sh --build
```

### 2. 啟動 Streamlit Web UI

```bash
podman run -d --name aeroagent-app -p 8501:8501 \
  --add-host=host.containers.internal:host-gateway \
  -e NO_PROXY=localhost,127.0.0.1,192.168.0.216,host.containers.internal \
  --env-file .env \
  aeroagent:v1
```

### 3. 互動式終端機模式（CLI）

```bash
.\scripts\run_podman.ps1 --cli   # Windows
./scripts/run_podman.sh --cli    # Linux / macOS
```

### 4. Podman Compose

```bash
podman compose up --build -d
```

（`podman-compose.yml` 已預設 `extra_hosts: host.containers.internal:host-gateway`，並附註可選 `ollama` sidecar 範本。）

### 5. 容器內探測區網 / 宿主 Ollama

```powershell
.\scripts\run_podman.ps1 --ollama-check -OllamaUrl http://192.168.0.216:11434
```

```bash
./scripts/run_podman.sh --ollama-check http://192.168.0.216:11434
```

---

## 六、 測試與評估指令（全部於 Podman 內執行）

```powershell
# Windows 一鍵執行全部容器驗證（151 項單元測試 + 14 情境 Demo + 20 題 Before/After 對照）
.\scripts\run_podman.ps1 --test
```

```bash
# Linux / macOS 一鍵執行全部容器驗證
./scripts/run_podman.sh --test
```

如需單獨於 Podman 容器內執行指定評測：

```bash
# 單元測試（151 項）
podman run --rm aeroagent:v1 python -m unittest discover tests -p "test_*.py"

# 30 題離線確定性基準
podman run --rm aeroagent:v1 python experiments/run_experiment.py \
  --provider offline --routing-mode deterministic --dataset all30

# 30 題 Gemini 實測（需在 .env 設定 GEMINI_API_KEY）
podman run --rm --env-file .env aeroagent:v1 python experiments/run_experiment.py \
  --provider gemini --routing-mode llm_first --dataset all30 --throttle 6.0

# 30 題 Ollama 實測（需先啟動 Ollama 並開放 TCP 11434）
podman run --rm --env-file .env \
  --add-host=host.containers.internal:host-gateway \
  -e NO_PROXY=localhost,127.0.0.1,192.168.0.216,host.containers.internal \
  aeroagent:v1 python experiments/run_experiment.py \
  --provider ollama --routing-mode llm_first --dataset all30 --base-url http://192.168.0.216:11434
```

---

## 七、 預期輸出（Expected Output）

| 執行項目 | 預期結果 |
| :--- | :--- |
| `.\scripts\run_podman.ps1` / `./scripts/run_podman.sh` | 自動建立/啟動 Podman VM（若需要）、產生 `.env`、建置映像、啟動容器並回報 `http://localhost:8501` 就緒 |
| `--test`（單元測試） | `Ran 151 tests — OK` |
| `--test`（20 題 Before/After） | `Task Success Rate: 35.0% -> 100.0% (+65.0%)`、`Tool F1: 70.3% -> 100.0% (+29.7%)` |
| `--ollama-check` | 於容器內輸出連線診斷與 `evidence/` 檔案（主機離線時誠實回報 `UNREACHABLE`，不造假） |

---

## 八、 除錯建議（Troubleshooting）

| 現象 | 可能原因 | 解決方式 |
| :--- | :--- | :--- |
| **`Cannot connect to Podman`** | Podman VM 尚未初始化或未啟動 | 直接重跑 `.\scripts\run_podman.ps1`，或手動執行 `podman machine init` 與 `podman machine start` |
| **`podman machine init` 失敗** | Windows 未啟用 WSL2 | 以系統管理員執行 `wsl --install` 後重開機再試 |
| **區網 `192.168.0.216:11434` Ping 通但 TCP 逾時** | 遠端 Ollama 只綁定 `127.0.0.1`、未啟動或防火牆阻擋 11434 | 在 `192.168.0.216` 執行 `$env:OLLAMA_HOST="0.0.0.0:11434"; ollama serve` 並放行 TCP Inbound 11434 |
| **Ollama 回傳 `HTTP 400: Direct IP access is not allowed`** | 環境變數 `http_proxy` 攔截區網 IP | 設定 `NO_PROXY=localhost,127.0.0.1,192.168.0.216,host.containers.internal`（一鍵腳本已自動帶入） |
| **容器內連不到宿主機 `localhost:11434`** | 容器內 `localhost` 指向容器自身 | 改用 `OLLAMA_BASE_URL=http://host.containers.internal:11434`（一鍵腳本已帶 `--add-host`） |
| **Ollama 首次推論逾時** | 模型冷啟動載入耗時超過 30 秒 | 將 `OLLAMA_TIMEOUT_SECONDS` 調高至 `90.0`～`120.0` |
| **提示缺少 `OFFICIAL_TEST_TOKEN`** | 程式碼已移除硬編碼 JWT | 於 `.env` 或網頁側邊欄填入 Token（未登入仍可使用所有公開工具） |
| **埠號 `8501` 已被佔用** | 前一個容器未關閉 | 執行 `.\scripts\run_podman.ps1 --stop` 或確認本機無其他 Streamlit 程序佔用 8501 |

---

## 九、 專案工具總覽（22 項）

| 分類 | 工具名稱 |
| :--- | :--- |
| **飛行簽派與氣象 (5)** | `fetch_aviation_weather`、`query_virtual_routes`、`query_flight_route_by_number`、`generate_dispatch`（別名 `generate_simbrief_dispatch`）、`query_active_dispatch` |
| **規章 RAG 與遙測 (2)** | `query_flight_sop_and_regulations`（BM25）、`analyze_flight_telemetry`（Pandas + 6 道驗證） |
| **CrewCenter 飛官社群 (9)** | `query_pilot_profile`、`search_pilot_user`、`query_store_catalog`（唯讀）、`query_leaderboard`、`query_calendar_events`、`query_events_and_rotw`、`query_pilot_inventory`（唯讀）、`query_media_gallery`、`query_pilot_pireps` |
| **ATC 航管 (2)** | `query_atc_status`、`query_atc_mentoring_eligibility` |
| **機隊營運與星盟 (4)** | `query_live_overview`、`query_live_radar_and_tracker`、`query_codeshare_partners`、`recommend_routes_and_codeshares` |

---

## 十、 專案目錄結構

```text
BRVA_Agent/
├── Containerfile                 # Podman OCI 標準建置檔（非 Root UID 1000）
├── podman-compose.yml            # Podman Compose 設定（含 host.containers.internal）
├── requirements.txt              # Python 套件相依性
├── .env.example                  # 環境變數範本（首次執行會自動複製為 .env）
├── data/                         # 離線航網 CSV、遙測範例與官方規章知識庫
├── documents/
│   ├── BRVA_Agent_Final_Project_Plan.{md,docx,pdf}     # 期末專案規劃文件（含作業三缺失檢討）
│   ├── BRVA_Agent_Final_Technical_Report.{md,docx,pdf} # 期末技術報告（15 章 + 作業三缺失檢討）
│   ├── BRVA_Agent_Self_Evaluation_Report.{md,docx,pdf} # 自我評估報告（30 題明細 + 作業三補證）
│   └── figures/                                        # 報告架構圖與黑白統計圖表
├── evidence/                     # 實機 Ollama / 網路診斷快照（零造假）
├── experiments/                  # 20 核心 + 10 對抗題集與各軌實驗結果 JSON
├── scripts/
│   ├── run_podman.ps1 / .sh      # Podman 唯一一鍵部署與測試腳本
│   ├── verify_ollama_evidence.py # 區網/本地 Ollama 實機證據擷取腳本
│   ├── generate_final_reports.py # 自動由真實 JSON 產生圖表、MD、DOCX 與 PDF
│   ├── demo_test_suite.py        # 14 項實戰情境展示
│   └── test_comprehensive_scenarios.py
├── src/                          # PER 引擎、安全護欄、LLM 抽象層、22 項工具與 UI
└── tests/                        # 151 項自動化單元測試
```
