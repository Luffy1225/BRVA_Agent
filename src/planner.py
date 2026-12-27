import re
import json
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional, Tuple
from src.memory import AgentMemory
from src.tools import TOOL_REGISTRY


NEGATION_WINDOW_RE = re.compile(
    r'(?:不要|不用|不需要|先不要|先別|(?<![分特區級類性個])別|暫不|暫時不要|取消|不想|勿|免|不可|不可以|不好|不行|不是|沒要|don\'t|do\s+not|cancel|skip|stop|never|not)\s*.{0,8}$',
    re.IGNORECASE,
)

STANDALONE_REJECTION_SET = {
    "不要", "不要！", "不用", "不用了", "不需要", "先不要", "先不用", "先別", "暫不",
    "取消", "取消簽派", "不要簽派", "不用簽派", "別簽派", "先不要簽派", "暫不簽派",
    "不好", "不行", "不可以", "不是", "算了", "不用了謝謝",
    "no", "nope", "nah", "cancel", "no thanks", "don't", "do not",
}


def is_negative_rejection(text: str) -> bool:
    """Returns True if the user message is an explicit refusal/cancellation (e.g. '不可以', '不要簽派', '取消')."""
    clean = (text or "").strip().lower().rstrip("！!。.~～ ")
    if not clean:
        return False
    if clean in STANDALONE_REJECTION_SET:
        return True
    if any(clean.startswith(prefix) for prefix in ("不要", "不用", "不需要", "先不要", "先別", "別簽派", "取消", "暫不", "不可", "不可以", "不好", "不行", "cancel", "no ", "don't", "do not")):
        return True
    return False


def is_negated_intent(text: str, target_keywords: List[str]) -> bool:
    """
    Returns True if any occurrence of target_keywords in text is locally preceded
    by a negation cue (e.g., '先不要直接幫我簽派', '不要簽派 BR3', 'cancel dispatch').
    """
    if not text:
        return False
    t_low = text.lower()
    for kw in target_keywords:
        k_low = kw.lower()
        start = 0
        while True:
            idx = t_low.find(k_low, start)
            if idx == -1:
                break
            prefix_window = t_low[max(0, idx - 14):idx]
            if NEGATION_WINDOW_RE.search(prefix_window):
                return True
            start = idx + len(k_low)
    return False


AIRPORT_ALIASES: Dict[str, str] = {
    "桃園": "RCTP", "台北桃園": "RCTP", "中正": "RCTP", "taoyuan": "RCTP",
    "松山": "RCSS", "台北松山": "RCSS", "songshan": "RCSS",
    "高雄": "RCKH", "小港": "RCKH", "kaohsiung": "RCKH",
    "台中": "RCMQ", "清泉崗": "RCMQ",
    "成田": "RJAA", "東京成田": "RJAA", "narita": "RJAA",
    "羽田": "RJTT", "東京羽田": "RJTT", "haneda": "RJTT",
    "東京": "RJAA",
    "關西": "RJBB", "大阪": "RJBB", "kansai": "RJBB", "osaka": "RJBB",
    "名古屋": "RJGG", "福岡": "RJFF", "沖繩": "ROAH", "那霸": "ROAH",
    "香港": "VHHH", "赤鱲角": "VHHH", "hong kong": "VHHH",
    "澳門": "VMMC", "新加坡": "WSSS", "樟宜": "WSSS", "singapore": "WSSS",
    "吉隆坡": "WMKK", "曼谷": "VTBS", "胡志明": "VVTS", "馬尼拉": "RPLL",
    "首爾": "RKSI", "仁川": "RKSI", "金浦": "RKSS",
    "華盛頓": "KIAD", "杜勒斯": "KIAD",
    "洛杉磯": "KLAX", "舊金山": "KSFO", "西雅圖": "KSEA", "紐約": "KJFK",
    "芝加哥": "KORD", "休士頓": "KIAH", "達拉斯": "KDFW",
    "溫哥華": "CYVR", "多倫多": "CYYZ",
    "倫敦": "EGLL", "希斯洛": "EGLL", "巴黎": "LFPG", "法蘭克福": "EDDF",
    "慕尼黑": "EDDM", "阿姆斯特丹": "EHAM", "維也納": "LOWW", "米蘭": "LIMC",
    "布里斯本": "YBBN", "雪梨": "YSSY", "奧克蘭": "NZAA", "安克拉治": "PANC",
}

DEFAULT_RUNWAYS: Dict[str, str] = {
    "RCTP": "05L", "RCSS": "10", "RCKH": "09", "RCMQ": "36",
    "RJAA": "16R", "RJBB": "06R", "RJTT": "34R", "RJFF": "16", "RJGG": "36",
    "VHHH": "07L", "VMMC": "34", "WSSS": "02L", "VTBS": "19L", "RKSI": "33L",
    "KIAD": "01R", "KLAX": "24R", "KSFO": "28R", "KSEA": "16L", "KJFK": "31L",
    "EGLL": "27L", "LFPG": "26L", "EDDF": "25C", "LOWW": "16", "YBBN": "01R",
}

NON_ICAO_WORDS = {
    "ROTW", "LIVE", "BRVA", "PASS", "FAIL", "TEST", "DEMO", "USER", "RANK",
    "INFO", "HELP", "MENU", "STAR", "HIGH", "WIND", "SAFE", "BEST", "GOOD",
    "FAST", "LONG", "NONE", "NULL", "TRUE", "PLAN", "STEP", "NEXT", "LAST",
    "CALL", "SIGN", "ONLY", "WITH", "FROM", "WHAT", "WHEN", "NEED", "WANT",
    "SHOW", "LIST", "FIND", "LOAD", "SAVE", "OPEN", "READ", "EDIT", "COPY",
    "SEND", "DONE", "OKAY", "SURE", "EXAM", "RULE", "TAXI", "CREW", "GEAR",
    "FLAP", "VNAV", "LNAV", "AUTO", "WAIT", "KIAS", "KNOT", "FEET", "HARD",
    "SOFT", "LAND", "TAKE", "OVER", "STOP", "ZERO", "MORE", "LESS", "MOST",
    "FULL", "PART", "TIME", "DATE", "YEAR", "WEEK", "DAYS", "HOUR", "MINS",
    "SECS", "KGS", "LBS", "NM", "FPM", "TODO", "NOTE", "TYPE", "CODE",
    "NAME", "TEXT", "JSON", "HTTP", "HTML", "POST", "HEAD", "GETS", "PUTS",
    "AERO", "SIMB", "REAL", "MOCK", "AUTH", "FAILS", "CHAT", "MAIN",
}

TOOL_CATALOG_SCHEMA: List[Dict[str, Any]] = [
    {"name": "fetch_aviation_weather", "args": ["icao", "runway"], "desc": "查詢機場即時 METAR 天氣、計算跑道側風與逆風分量及適航風險（如 RCTP 桃園, RCSS 松山, RCKH 高雄, RJAA 成田, LOWW 維也納）"},
    {"name": "query_virtual_routes", "args": ["dep_icao", "arr_icao", "aircraft_type"], "desc": "依起降機場與機型查詢長榮/立榮虛擬航網可用班次"},
    {"name": "query_flight_route_by_number", "args": ["flight_number"], "desc": "依指定航班編號 (如 BR3, BR184) 查詢精準起訖機場、機型與航程"},
    {"name": "generate_dispatch", "args": ["flight_number", "aircraft_type", "dep_icao", "arr_icao"], "desc": "為機長執行正式航班簽派放行與 SimBrief OFP 生成（僅在使用者明確確認且無否定語意時呼叫，禁止在「不要/先別/do not」時呼叫）"},
    {"name": "analyze_flight_telemetry", "args": ["file_path", "aircraft_type"], "desc": "審查黑盒子 CSV 飛行遙測紀錄（支援檔名驗證、缺漏偵測與滑行超速/硬著陸 >1.6G 違規檢查）"},
    {"name": "query_flight_sop_and_regulations", "args": ["query", "top_k", "category"], "desc": "檢索長榮虛擬航空官方 SOP 手冊、LIVE 機隊規範與術科實作考核標準 (RAG)；任何發動機啟動順序、滑行速限、術科考核/一票否決、LIVE 預約上限或事故通報問題都必須呼叫本工具"},
    {"name": "query_pilot_profile", "args": ["query_type"], "desc": "查詢已登入飛官之個人呼號、點數餘額、飛行時數、階級與營運數據"},
    {"name": "search_pilot_user", "args": ["keyword"], "desc": "依呼號或使用者名稱搜尋飛官名冊與執飛資格"},
    {"name": "query_store_catalog", "args": ["category"], "desc": "唯讀查詢飛官商城商品目錄與目前點數餘額（嚴格唯讀，絕不可執行購買或扣點）"},
    {"name": "query_leaderboard", "args": ["category", "sort_by", "days"], "desc": "查詢飛官或 ATC 管制員排行榜 (時數/點數/接地率/架次)"},
    {"name": "query_calendar_events", "args": ["limit", "include_rotw"], "desc": "查詢 CrewCenter 進行中與即將到來的官方活動（預設排除已過期活動）"},
    {"name": "query_events_and_rotw", "args": [], "desc": "查詢本週進行中 ROTW 每週精選航線（含完整航路與實際活動倍率）及其他近期非過期活動"},
    {"name": "query_pilot_inventory", "args": [], "desc": "唯讀查詢已登入飛官的個人背包道具與包機券/特許卡"},
    {"name": "query_media_gallery", "args": ["limit"], "desc": "查詢 CrewCenter 影音藝廊精選飛官投稿作品"},
    {"name": "query_live_radar_and_tracker", "args": ["callsign", "icao"], "desc": "查詢目前線上正在飛行的個別班機清單、呼號與航跡雷達位置（詢問「有哪些長榮班機在線上飛行」時使用）"},
    {"name": "query_pilot_pireps", "args": ["limit"], "desc": "查詢個人近期歷史飛行報告 (PIREP) 與落地垂直速度紀錄"},
    {"name": "query_active_dispatch", "args": [], "desc": "查詢飛官當前已核發之有效簽派放行單狀態"},
    {"name": "query_atc_status", "args": [], "desc": "查詢個人 ATC 航管員等級、執勤時數與距離下一級差距"},
    {"name": "query_atc_mentoring_eligibility", "args": [], "desc": "審查是否滿足 /atc/mentoring 航管導師培訓 5 大前置條件"},
    {"name": "query_live_overview", "args": [], "desc": "查詢 /live/overview 長榮 LIVE 機隊機身狀態總覽（可用/執勤/維修架數，非個別在空班機清單）"},
    {"name": "query_codeshare_partners", "args": [], "desc": "查詢星空聯盟與長榮 Codeshare 聯營合作夥伴總數與名單"},
    {"name": "recommend_routes_and_codeshares", "args": ["category", "airline"], "desc": "推薦熱門/長程/短程/貨機/ROTW 每週精選航線或 Codeshare 聯營航線；推薦本週 ROTW 航線請優先傳入 category='rotw'"},
]


@dataclass
class PlanStep:
    step_id: int
    sub_goal: str
    tool_name: str
    args: Dict[str, Any] = field(default_factory=dict)
    depends_on: List[int] = field(default_factory=list)
    is_optional: bool = False
    reason: str = ""


# Canonical non-overlapping tool catalog grouped into 5 domains for Two-Stage LLM Routing.
# Overlapping aliases (e.g. query_events_and_rotw, generate_simbrief_dispatch) are intentionally
# excluded from LLM selection so small local models do not confuse duplicate tool names.
DOMAIN_CATALOG: Dict[str, Dict[str, Any]] = {
    "dispatch_weather": {
        "desc": "Airport weather/METAR/wind/runway, route search by airports or flight number, creating dispatch proposal, checking current active dispatch",
        "tools": [
            "fetch_aviation_weather",
            "query_virtual_routes",
            "query_flight_route_by_number",
            "generate_dispatch",
            "query_active_dispatch",
        ],
    },
    "telemetry_rag": {
        "desc": "Flight telemetry black-box CSV review/audit, official SOP manual, engine start sequence, taxi speed limits, LIVE rules, practical exam rubric/veto",
        "tools": [
            "analyze_flight_telemetry",
            "query_flight_sop_and_regulations",
        ],
    },
    "pilot_social": {
        "desc": "Authenticated pilot profile/points/hours/rank, searching another pilot/callsign, read-only store catalog/prices/purchase requests, personal inventory/items, past PIREPs",
        "tools": [
            "query_pilot_profile",
            "search_pilot_user",
            "query_store_catalog",
            "query_pilot_inventory",
            "query_pilot_pireps",
        ],
    },
    "community_events": {
        "desc": "Pilot/ATC leaderboards, official calendar events & ROTW double-mileage events, media gallery photos, Star Alliance codeshare partners, route recommendations",
        "tools": [
            "query_leaderboard",
            "query_calendar_events",
            "query_media_gallery",
            "query_codeshare_partners",
            "recommend_routes_and_codeshares",
        ],
    },
    "atc_live": {
        "desc": "ATC controller rank/hours/promotion gap, /atc/mentoring 5 eligibility criteria, /live/overview fleet status, live radar/in-flight tracker",
        "tools": [
            "query_atc_status",
            "query_atc_mentoring_eligibility",
            "query_live_overview",
            "query_live_radar_and_tracker",
        ],
    },
}

_CANONICAL_BY_NAME: Dict[str, Dict[str, Any]] = {
    item["name"]: item
    for item in TOOL_CATALOG_SCHEMA
    if item["name"] not in ("query_events_and_rotw", "generate_simbrief_dispatch")
}


@dataclass
class ExecutionPlan:
    user_query: str
    clauses: List[str]
    steps: List[PlanStep]
    planning_mode: str = "semantic_decomposer"
    requires_hitl_pending: bool = False
    llm_calls_used: int = 0
    notes: List[str] = field(default_factory=list)
    unmapped_clauses: List[str] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_latency_ms: float = 0.0
    json_parse_ok: Optional[bool] = None
    used_fallback: bool = False
    raw_llm_output: Optional[str] = None
    llm_proposed_tools: List[str] = field(default_factory=list)
    selected_domains: List[str] = field(default_factory=list)


class TaskPlanner:
    """
    Hybrid Multi-Task Planner & Semantic Tool Selector for BRVA Agent.
    Decomposes compound natural-language aviation requests into an ordered
    multi-step execution plan with entity resolution and working-memory linking.
    """

    CLAUSE_SPLIT_PATTERN = re.compile(
        r'(?:\s*(?:順便|然後|接著|再幫我|再請|並且|並請|並幫我|同時|以及|另外|還有|最後|；|;|\n)\s*)'
    )

    def extract_icaos(self, text: str) -> List[str]:
        """Extracts all valid ICAO airport codes from explicit 4-letter codes and city aliases."""
        found: List[Tuple[int, str]] = []
        seen = set()

        # 1. Explicit 4-letter uppercase ICAO codes in text order
        for match in re.finditer(r'(?<![A-Z0-9])([A-Z]{4})(?![A-Z0-9])', text.upper()):
            code = match.group(1)
            if code not in NON_ICAO_WORDS and code not in seen:
                # Filter out flight/airline prefixes accidentally glued like BR184 (already blocked by digits)
                found.append((match.start(), code))
                seen.add(code)

        # 2. Airport/city aliases (sorted longest first to prefer "台北桃園" over "台北")
        lower_text = text.lower()
        for alias in sorted(AIRPORT_ALIASES.keys(), key=len, reverse=True):
            idx = lower_text.find(alias)
            if idx != -1:
                icao = AIRPORT_ALIASES[alias]
                if icao not in seen:
                    found.append((idx, icao))
                    seen.add(icao)

        found.sort(key=lambda item: item[0])
        return [icao for _, icao in found]

    def extract_runways(self, text: str) -> List[Tuple[int, str]]:
        """Extracts runway designators like 05L, 16R, 28R, 10, 09 with their character positions."""
        results: List[Tuple[int, str]] = []
        seen_spans = set()
        patterns = [
            r'(?<![A-Z0-9])(\d{2}[LRC]?)\s*(?:號)?跑道',
            r'(?:跑道|RWY)\s*(\d{2}[LRC]?)(?![A-Z0-9])',
            r'(?<![A-Z0-9])(\d{2}[LRC])(?![A-Z0-9])',
        ]
        for pat in patterns:
            for m in re.finditer(pat, text, re.IGNORECASE):
                rwy = m.group(1).upper()
                span = (m.start(1), m.end(1))
                if span not in seen_spans:
                    results.append((m.start(1), rwy))
                    seen_spans.add(span)
        results.sort(key=lambda x: x[0])
        return results

    def extract_aircraft(self, text: str) -> Optional[str]:
        ac_match = re.search(
            r'\b(B78X|B789|B788|B77W|B77F|B744|B748|A321|A333|A339|A359|A380|MD11|78X|787|77W|777|321|333|359|380)\b',
            text,
            re.IGNORECASE,
        )
        if not ac_match:
            return None
        raw = ac_match.group(1).upper()
        alias_map = {
            "787": "B78X", "78X": "B78X",
            "777": "B77W", "77W": "B77W",
            "321": "A321", "333": "A333",
            "359": "A359", "380": "A380",
        }
        return alias_map.get(raw, raw)

    def extract_flight_number(self, text: str) -> Optional[str]:
        m = re.search(r'(?<![A-Z0-9])(BR\s*\d+|EVA\s*\d+)(?![A-Z0-9])', text, re.IGNORECASE)
        if m:
            raw = m.group(1).replace(" ", "").upper()
            if raw.startswith("EVA"):
                # Distinguish pilot callsigns like EVA001 / EVA495BR from flight numbers
                if "BR" in text[m.end():m.end() + 2].upper() or len(raw) <= 6 and any(w in text for w in ["飛官", "呼號", "機長", "搜尋", "誰是"]):
                    return None
                return "BR" + raw[3:]
            return raw

        # Also recognize UNI Air (B7xxxx, >=4 digits to avoid Boeing B737/B747/B777/B787/B789)
        # or explicit carrier codes / bare flight numbers in flight/dispatch queries
        if re.search(r'(?:簽派|派飛|dispatch|執飛|航班|航線|班號|班次|飛哪|查)', text, re.IGNORECASE):
            m_other = re.search(
                r'(?<![A-Z0-9])(B7\s*\d{4,}|(?:CI|CX|NH|SQ|TG|OZ|JX|AE|IT|JL|KE|UA|AC|LH|AF|KL|BA)\s*\d+)(?![A-Z0-9])',
                text,
                re.IGNORECASE,
            )
            if m_other:
                return m_other.group(1).replace(" ", "").upper()
        return None

    def extract_any_file_path(self, text: str) -> Optional[str]:
        """Extracts any mentioned filename/path (e.g. .csv, .txt, .pdf, .png, .json, .xlsx)."""
        # Match Windows/POSIX file paths or standalone filenames with extensions
        m = re.search(
            r'([A-Za-z]:\\[^\s"\'<>|，,；;()（）]+?\.[A-Za-z0-9]{1,8}|[^\s"\'<>|，,；;()（）:：]+?\.(?:csv|txt|json|pdf|png|jpg|jpeg|webp|xlsx|xls|zip|xml|log|md|docx))',
            text,
            re.IGNORECASE,
        )
        if m:
            return m.group(1).strip().strip("`'\"。！!？?")
        return None

    def extract_csv_path(self, text: str) -> Optional[str]:
        any_file = self.extract_any_file_path(text)
        if any_file:
            return any_file
        if "黑盒子" in text or "遙測" in text or "飛行紀錄審核" in text or "審查" in text:
            if "fail" in text.lower() or "違規" in text or "不合格" in text:
                return "sample_flight_fail.csv"
            if "pass" in text.lower() or "合格" in text:
                return "sample_flight_pass.csv"
        return None

    def split_clauses(self, user_text: str) -> List[str]:
        """
        Splits a compound user request into logical operational sub-clauses while
        keeping cohesive single-goal phrases intact.
        """
        # First split on explicit conjunction boundaries
        raw_parts = self.CLAUSE_SPLIT_PATTERN.split(user_text.strip())
        clauses: List[str] = []
        for part in raw_parts:
            p = part.strip(" ，,。！!？?、")
            if not p:
                continue
            # Secondary split on Chinese comma / pause mark ONLY if both halves express distinct tool verbs/domains
            sub_parts = [sp.strip(" ，,。！!？?、") for sp in re.split(r'[，,、]+', p) if sp.strip(" ，,。！!？?、")]
            if len(sub_parts) > 1:
                merged: List[str] = [sub_parts[0]]
                for nxt in sub_parts[1:]:
                    prev = merged[-1]
                    if self._should_keep_together(prev, nxt):
                        merged[-1] = f"{prev}，{nxt}"
                    else:
                        merged.append(nxt)
                for item in merged:
                    clauses.extend(self._split_cross_domain_conjunctions(item))
            else:
                clauses.extend(self._split_cross_domain_conjunctions(p))
        return clauses or [user_text.strip()]

    def _split_cross_domain_conjunctions(self, clause: str) -> List[str]:
        """
        Splits single clauses joined by '與/跟/和' ONLY when left and right sides
        belong to disjoint operational domains (e.g., '桃園天氣與地面滑行速限 SOP').
        """
        if "比較" in clause:
            return [clause]
        m = re.search(r'\s*(?:與|跟|和)\s*', clause)
        if not m:
            return [clause]
        left = clause[:m.start()].strip(" ，,。！!？?、")
        right = clause[m.end():].strip(" ，,。！!？?、")
        if len(left) < 3 or len(right) < 3:
            return [clause]
        left_doms = self._classify_clause_domains(left)
        right_doms = self._classify_clause_domains(right)
        if left_doms and right_doms and left_doms.isdisjoint(right_doms):
            return [left] + self._split_cross_domain_conjunctions(right)
        return [clause]

    def _should_keep_together(self, prev: str, nxt: str) -> bool:
        """Determines whether two comma-separated phrases belong to the same single operational task."""
        combined = f"{prev}，{nxt}"
        # Keep cohesive route + destination weather planning prompt together as a 1-intent planning chain
        if any(w in prev for w in ["目前在", "預計開", "從", "由"]) and any(w in nxt for w in ["目的地天氣", "推薦", "風向風險", "降落時需要注意"]):
            # UNLESS nxt explicitly asks for SOP/rules/profile/leaderboard/etc.
            if not any(other in nxt.lower() for other in ["sop", "手冊", "規章", "速限", "啟動", "點數", "排行", "行事曆", "rotw", "黑盒子", "csv", "背包", "atc"]):
                return True
        # Merge non-intent preamble (e.g. "我目前在桃園 (RCTP)") into the following actionable clause
        if not self._has_distinct_intent_marker(prev) and not self.extract_flight_number(prev):
            return True
        # Keep short modifiers attached unless they have their own distinct intent
        if len(nxt) <= 6 and not self._has_distinct_intent_marker(nxt):
            return True
        # Keep pure flight-number query phrases like "查詢 BR184 飛哪裡、用什麼機型" together
        if self.extract_flight_number(prev) and not self._has_distinct_intent_marker(nxt):
            return True
        if "比較" in combined and self._classify_clause_domains(prev) == self._classify_clause_domains(nxt):
            return True
        return False

    def _has_distinct_intent_marker(self, text: str) -> bool:
        t = text.lower()
        markers = [
            "天氣", "metar", "側風", "風向", "風速", "能見度", "吹什麼風", "落地嗎", "適航",
            "sop", "手冊", "規章", "規定", "啟動順序", "滑行速限", "一票否決", "考核", "live 機隊規定",
            "簽派", "派飛", "dispatch", "推薦", "航班", "班次", "航線",
            "黑盒子", ".csv", "遙測", "審核", "審查",
            "點數", "時數", "階級", "個人檔案", "排行", "榜", "行事曆", "rotw", "活動", "大聯飛",
            "背包", "道具", "商城", "藝廊", "在空", "雷達", "誰在飛", "pirep", "飛行紀錄",
            "atc", "mentoring", "受訓", "培訓", "codeshare", "聯營", "live/overview", "機隊總覽",
            "搜尋飛官", "呼號",
        ]
        return any(m in t for m in markers)

    def _classify_clause_domains(self, text: str) -> set:
        t = text.lower()
        domains = set()
        if any(w in t for w in ["天氣", "metar", "側風", "風向", "風速", "吹什麼風", "能落地嗎", "適合降落", "能見度", "風況"]):
            domains.add("weather")
        if any(w in t for w in ["sop", "手冊", "規章", "規定", "規範", "啟動順序", "滑行速限", "速限", "一票否決", "考核", "墜機", "wait landing", "預約"]):
            domains.add("rag")
        if any(w in t for w in ["黑盒子", ".csv", "遙測", "審核", "審查"]):
            domains.add("telemetry")
        if any(w in t for w in ["航線", "班次", "航班", "飛往", "推薦", "簽派", "dispatch", "執飛"]):
            domains.add("route")
        if any(w in t for w in ["我的點數", "點數餘額", "個人檔案", "我的時數", "我的階級"]):
            domains.add("profile")
        if any(w in t for w in ["商城", "商店", "商品", "買得起", "夠不夠買"]):
            domains.add("store")
        if any(w in t for w in ["atc", "航管", "mentoring", "受訓"]):
            domains.add("atc")
        if any(w in t for w in ["排行", "榜單", "leaderboard"]):
            domains.add("leaderboard")
        if any(w in t for w in ["行事曆", "活動", "大聯飛", "rotw"]):
            domains.add("calendar")
        return domains

    def _resolve_dep_arr(
        self,
        clause: str,
        global_icaos: List[str],
        memory: Optional[AgentMemory]
    ) -> Tuple[str, str]:
        """Resolves departure and arrival ICAOs accurately from clause, full prompt, or WorkingMemory."""
        clause_icaos = self.extract_icaos(clause)
        if len(clause_icaos) >= 2:
            return clause_icaos[0], clause_icaos[1]

        # Check explicit directional cues for single ICAO
        if len(clause_icaos) == 1:
            single = clause_icaos[0]
            if any(p in clause for p in ["飛往", "前往", "到", "去"]) and not any(d in clause for d in [f"從{single}", f"由{single}"]):
                # Check if global prompt had another dep ICAO
                for g in global_icaos:
                    if g != single:
                        return g, single
                dep_mem = memory.working_memory.last_dep_icao if memory else None
                return (dep_mem or "RCTP"), single
            # Otherwise if global had 2 ICAOs
            if len(global_icaos) >= 2:
                return global_icaos[0], global_icaos[1]
            return single, (memory.working_memory.last_arr_icao if memory and memory.working_memory.last_arr_icao else "RJAA")

        if len(global_icaos) >= 2:
            return global_icaos[0], global_icaos[1]
        if len(global_icaos) == 1:
            return "RCTP", global_icaos[0]

        if memory:
            wm = memory.working_memory
            if wm.last_dep_icao and wm.last_arr_icao:
                return wm.last_dep_icao, wm.last_arr_icao

        return "RCTP", "RJAA"

    def _plan_weather_for_clause(
        self,
        clause: str,
        full_text: str,
        memory: Optional[AgentMemory],
        step_counter_start: int
    ) -> List[PlanStep]:
        """Plans one or more weather tool calls (supporting multi-airport comparison & working memory)."""
        steps: List[PlanStep] = []
        icaos = self.extract_icaos(clause)
        runways = self.extract_runways(clause)

        # Anaphora resolution from working memory when user only specifies a runway or "剛才那個機場"
        if not icaos and memory:
            wm = memory.working_memory
            if any(k in clause for k in ["目的地", "降落機場", "那邊", "抵達機場"]) and wm.last_arr_icao:
                icaos = [wm.last_arr_icao]
            elif (runways or any(k in clause for k in ["剛才", "那個機場", "換成", "改用", "這班", "再算", "天氣呢"])) and (wm.last_icao or wm.last_arr_icao):
                icaos = [wm.last_icao or wm.last_arr_icao]

        # Fall back to global ICAOs or previous flight/active-dispatch step's airports
        if not icaos:
            wants_dep = any(k in clause for k in ["出發", "起飛", "origin", "dep"])
            wants_arr = any(k in clause for k in ["目的地", "抵達", "降落機場", "降落", "那邊天氣", "dest", "arr"])
            wants_both = any(k in clause for k in ["兩邊", "起降", "出發和抵達", "出發與目的地", "起飛與目的地", "起飛和目的地"]) or (wants_dep and wants_arr)
            has_flt_ctx = bool(self.extract_flight_number(full_text))
            has_active_ctx = any(k in full_text for k in ["當前簽派", "目前簽派", "現在簽派", "我的簽派", "放行單"])
            if (wants_both or (not wants_dep and not wants_arr and has_flt_ctx)) and (has_flt_ctx or has_active_ctx):
                return [
                    PlanStep(
                        step_id=step_counter_start,
                        sub_goal="依前序航班查詢結果解析起飛機場即時 METAR 與側風",
                        tool_name="fetch_aviation_weather",
                        args={"icao": "_FROM_PREVIOUS_DEP_", "runway": "_AUTO_"},
                        reason="動態解析起飛機場氣象",
                    ),
                    PlanStep(
                        step_id=step_counter_start + 1,
                        sub_goal="依前序航班查詢結果解析目的地機場即時 METAR 與側風",
                        tool_name="fetch_aviation_weather",
                        args={"icao": "_FROM_PREVIOUS_ARR_", "runway": "_AUTO_"},
                        reason="動態解析目的地機場氣象",
                    ),
                ]
            if wants_dep and has_flt_ctx:
                steps.append(PlanStep(
                    step_id=step_counter_start,
                    sub_goal="依前序航班查詢結果解析起飛機場即時 METAR 與側風",
                    tool_name="fetch_aviation_weather",
                    args={"icao": "_FROM_PREVIOUS_DEP_", "runway": runways[0][1] if runways else "_AUTO_"},
                    reason="動態解析航班起飛機場與跑道側風",
                ))
                return steps
            if wants_arr and (has_flt_ctx or has_active_ctx):
                target_placeholder = "_FROM_PREVIOUS_ARR_" if has_flt_ctx else "_FROM_ACTIVE_DISPATCH_ARR_"
                steps.append(PlanStep(
                    step_id=step_counter_start,
                    sub_goal="依前序航班/簽派查詢結果解析目的地機場即時 METAR 與側風",
                    tool_name="fetch_aviation_weather",
                    args={"icao": target_placeholder, "runway": runways[0][1] if runways else "_AUTO_"},
                    reason="動態解析航班目的地機場與跑道側風",
                ))
                return steps
            global_icaos = self.extract_icaos(full_text)
            if global_icaos:
                # For destination weather in a route context, pick the arrival (last) ICAO
                icaos = [global_icaos[-1]]
            else:
                return []

        # Map each ICAO to its nearest runway in clause, or default runway
        rwy_positions = list(runways)
        icao_positions: List[Tuple[int, str]] = []
        upper_c = clause.upper()
        lower_c = clause.lower()
        for code in icaos:
            pos = upper_c.find(code)
            if pos == -1:
                for alias, mapped in AIRPORT_ALIASES.items():
                    if mapped == code and alias in lower_c:
                        pos = lower_c.find(alias)
                        break
            icao_positions.append((pos if pos != -1 else 0, code))

        for idx, (pos, code) in enumerate(icao_positions):
            chosen_rwy = None
            if len(icaos) == 1 and rwy_positions:
                chosen_rwy = rwy_positions[0][1]
            elif rwy_positions:
                # Match runway that appears after this ICAO and before the next ICAO
                next_pos = icao_positions[idx + 1][0] if idx + 1 < len(icao_positions) else len(clause) + 100
                candidates = [r for r_pos, r in rwy_positions if pos <= r_pos < next_pos]
                if candidates:
                    chosen_rwy = candidates[0]
                elif idx < len(rwy_positions):
                    chosen_rwy = rwy_positions[idx][1]
            if not chosen_rwy:
                chosen_rwy = DEFAULT_RUNWAYS.get(code, "16R")

            steps.append(PlanStep(
                step_id=step_counter_start + len(steps),
                sub_goal=f"查詢 {code} 機場即時 METAR 與 {chosen_rwy} 跑道側風分析",
                tool_name="fetch_aviation_weather",
                args={"icao": code, "runway": chosen_rwy},
                reason=f"解析機場 {code} (跑道 {chosen_rwy}) 氣象與適航風險",
            ))

        return steps

    def _plan_single_clause(
        self,
        clause: str,
        full_text: str,
        memory: Optional[AgentMemory],
        next_step_id: int,
        global_icaos: List[str],
    ) -> Tuple[List[PlanStep], bool]:
        """
        Semantically maps a single clause to one or more concrete PlanSteps.
        Returns (steps, sets_pending_dispatch).
        """
        c_low = clause.lower()
        steps: List[PlanStep] = []
        sets_pending = False

        # 1. Pilot profile & stats (我的點數/時數/階級/個人檔案) + Cross-Tool Affordability with Store
        if any(k in clause for k in ["查我的點數", "我的點數", "點數餘額", "多少點", "我有幾點", "我的時數", "飛行時數", "我的階級", "個人檔案", "個人資料", "帳號資訊"]) and not any(lb in c_low for lb in ["榜", "排行", "名次", "leaderboard"]):
            q_type = "summary"
            if any(k in c_low for k in ["點數", "point"]):
                q_type = "points"
            elif any(k in c_low for k in ["時數", "小時", "hour"]):
                q_type = "hours"
            elif any(k in c_low for k in ["階級", "rank"]):
                q_type = "rank"
            elif any(k in c_low for k in ["數據", "統計", "營運", "接地"]):
                q_type = "stats"
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="查詢飛官個人檔案與積分數據",
                tool_name="query_pilot_profile",
                args={"query_type": q_type},
                reason=f"查詢個人{q_type}資訊",
            ))
            if any(s in clause for s in ["商城", "商店", "買得起", "夠不夠買", "商品", "道具"]):
                steps.append(PlanStep(
                    step_id=next_step_id + 1,
                    sub_goal="唯讀查詢飛官商城商品目錄並比對點數可兌換項目",
                    tool_name="query_store_catalog",
                    args={},
                    depends_on=[next_step_id],
                    reason="跨工具連動比對飛官點數與商城售價",
                ))
            return steps, False

        # 2. Search pilot user by callsign or keyword
        search_pilot_patterns = [
            "搜尋", "搜尋某個", "查某個", "找某個", "查飛官", "搜尋飛官", "找飛官",
            "查使用者", "搜尋使用者", "搜尋呼號", "查呼號", "飛官資料", "飛官檔案", "誰是"
        ]
        has_search_action = any(k in clause for k in search_pilot_patterns) and any(
            w in c_low for w in ["飛官", "使用者", "呼號", "機長", "user", "callsign", "eva", "pilot"]
        )
        direct_cs_search = bool(re.search(r'(?:搜尋|查詢|找|查)?\s*(?:飛官|機師|使用者|呼號)?\s*(EVA\s*\d+[A-Z]*|EVA[A-Z0-9_\-]+)', clause, re.IGNORECASE)) and any(
            w in clause for w in ["查", "搜尋", "找", "是誰", "檔案", "資料", "callsign", "user"]
        )
        if (has_search_action or direct_cs_search) and not any(k in clause for k in ["我的", "查我的", "排行榜", "在空", "雷達", "簽派", "執飛"]):
            kw_match = re.search(r'(?:搜尋|查詢|找|查)?\s*(?:飛官|機師|使用者|帳號|呼號)?\s*[:：]?\s*([a-zA-Z0-9_\-]+)', clause, re.IGNORECASE)
            target = kw_match.group(1).strip() if kw_match else "EVA001"
            if target.lower() in ["飛官", "使用者", "呼號", "機長", "user", "callsign"]:
                target = clause.split()[-1] if len(clause.split()) > 1 else "EVA001"
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal=f"檢索飛官 {target} 名冊資料",
                tool_name="search_pilot_user",
                args={"keyword": target},
                reason="查詢飛官呼號與執飛資格",
            ))
            return steps, False

        # 3. ATC Mentoring eligibility (before ATC status!)
        mentoring_kw = [
            "/atc/mentoring", "mentoring", "受訓", "培訓條件", "受訓條件", "培訓資格", "受訓資格",
            "指導資格", "指導條件", "管制培訓", "航管培訓", "能否受訓", "是否滿足", "申請培訓", "atc 培訓", "帶飛資格"
        ]
        if any(k in c_low for k in mentoring_kw) and any(w in c_low for w in ["mentoring", "受訓", "培訓", "指導", "條件", "資格", "滿足", "atc", "帶飛"]):
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="審查 /atc/mentoring 航管培訓 5 大前置條件",
                tool_name="query_atc_mentoring_eligibility",
                args={},
                reason="檢查航管員導師培訓申請資格",
            ))
            return steps, False

        # 4. ATC Rank & Gap Status
        atc_kw = [
            "atc rank", "atc 等級", "atc等級", "航管等級", "管制等級", "管制員等級",
            "atc 時數", "atc時數", "atc 執勤", "管制執勤", "下一個等級", "下一等級",
            "下一級", "距離下一個", "距離下一級", "升等進度", "晉升進度", "管制架次",
            "還差多久", "還差多少", "還差", "升下一階", "航管員"
        ]
        if any(k in c_low for k in atc_kw) and any(w in c_low for w in ["atc", "航管", "管制", "rank", "等級", "升等", "晉升", "小時", "架次"]):
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="查詢個人 ATC 航管等級與晉升差距",
                tool_name="query_atc_status",
                args={},
                reason="取得航管員目前等級與距離下一階所需執勤數據",
            ))
            return steps, False

        # 5. Live Fleet Overview
        live_kw = [
            "/live/overview", "live 模式", "live模式", "機隊總覽", "在線機隊", "在線總覽",
            "live 總覽", "live總覽", "機隊狀態", "機隊規模", "航機分佈", "在空機隊總覽", "機隊概況"
        ]
        if any(k in c_low for k in live_kw):
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="查詢 /live/overview 機隊即時營運總覽",
                tool_name="query_live_overview",
                args={},
                reason="取得即時機隊規模與在空架數統計",
            ))
            return steps, False

        # 6. Codeshare Partners Count
        codeshare_kw = [
            "有幾個 codeshare", "有幾個codeshare", "有幾家 codeshare", "有幾家codeshare",
            "有哪些 codeshare", "有哪些codeshare", "codeshare 夥伴", "codeshare 合作",
            "聯營夥伴", "聯營合作", "合作夥伴", "星空聯盟夥伴", "codeshare 有哪些"
        ]
        if any(k in c_low for k in codeshare_kw):
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="查詢星空聯盟與 Codeshare 聯營合作夥伴",
                tool_name="query_codeshare_partners",
                args={},
                reason="檢索聯營合作航空公司清單與數量",
            ))
            return steps, False

        # 7. Store Catalog (Strictly Read-Only)
        if any(k in clause for k in ["商城", "商店", "商品目錄", "商品列表", "架上有什麼", "有賣什麼", "我想買", "幫我買"]):
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="唯讀查詢飛官商城商品目錄",
                tool_name="query_store_catalog",
                args={},
                reason="瀏覽商品目錄與點數餘額 (禁止代理扣款)",
            ))
            return steps, False

        # 8. Leaderboard
        if any(k in c_low for k in ["排行榜", "排行", "榮譽榜", "leaderboard", "榜單", "誰飛最多", "名次", "誰最厲害", "排名"]):
            cat = "atc" if any(k in c_low for k in ["atc", "管制", "航管", "管制員"]) else "pilot"
            sort_by = "points"
            if any(k in clause for k in ["時數", "小時", "時間", "飛行時間"]):
                sort_by = "flight_time"
            elif any(k in c_low for k in ["接地", "垂直速度", "落地", "landing"]):
                sort_by = "landing_rate"
            elif any(k in c_low for k in ["架次", "航班數", "pirep"]):
                sort_by = "pireps"
            elif any(k in c_low for k in ["作業", "次數", "ops"]) and cat == "atc":
                sort_by = "operations"
            days = "7" if any(w in clause for w in ["7天", "本週", "一週"]) else ("30" if any(w in clause for w in ["30天", "本月"]) else "all")
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal=f"查詢 CrewCenter {cat.upper()} 榮譽榜 ({sort_by})",
                tool_name="query_leaderboard",
                args={"category": cat, "sort_by": sort_by, "days": days},
                reason="取得最新飛官/航管排行榜數據",
            ))
            return steps, False

        # 9. Inventory (Strictly Read-Only)
        if any(k in c_low for k in ["背包", "我的道具", "我有甚麼道具", "我有什麼道具", "道具庫", "持有道具", "我有幾張券", "包機券", "通行證", "大聲公道具", "inventory"]):
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="唯讀查詢個人背包與持有道具",
                tool_name="query_pilot_inventory",
                args={},
                reason="查看持有特許卡與道具數量",
            ))
            return steps, False

        # 10. Media Gallery
        if any(k in c_low for k in ["藝廊", "畫廊", "照片", "精選照片", "截圖", "gallery", "機師照片", "投稿"]):
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="查詢 CrewCenter 影音藝廊精選作品",
                tool_name="query_media_gallery",
                args={"limit": 5},
                reason="取得精選飛行截圖清單",
            ))
            return steps, False

        # 11. Live Radar & Aircraft Tracker
        tracker_kw = [
            "即時航班", "在空班機", "誰在飛", "雷達", "tracker", "即時班機", "航跡", "radar",
            "飛機位置", "在線飛機", "飛到哪", "即時位置", "線上飛行", "在線飛行", "在線上飛行",
            "線上班機", "在空飛機", "目前在線", "在線上", "在線上的", "誰在線上", "在空中"
        ]
        is_tracker = (
            any(k in c_low for k in tracker_kw)
            or (any(p in clause for p in ["在線", "線上", "在空", "空中"]) and any(a in clause for a in ["飛行", "班機", "航班", "長榮", "飛機", "執飛"]))
            or ("誰在" in clause and ("飛" in clause or "空中" in clause))
        )
        if is_tracker:
            cs_match = re.search(r'(EVA\s*\d+|BR\s*\d+)', clause, re.IGNORECASE)
            target_cs = cs_match.group(1).replace(" ", "").upper() if cs_match else None
            clause_icaos = self.extract_icaos(clause)
            target_icao = clause_icaos[0] if clause_icaos else None
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="追蹤即時航跡雷達與線上在空班機",
                tool_name="query_live_radar_and_tracker",
                args={"callsign": target_cs, "icao": target_icao},
                reason="查詢即時線上執飛航機狀態",
            ))
            return steps, False

        # 12. PIREP History & Active Dispatch
        if any(k in c_low for k in ["飛行紀錄", "飛行報告", "pirep", "歷史飛行", "最近執飛", "上次降落", "接地紀錄", "最近飛了什麼"]) and ".csv" not in c_low and "黑盒子" not in clause:
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="查詢個人歷史飛行報告 (PIREP)",
                tool_name="query_pilot_pireps",
                args={"limit": 5},
                reason="取得近期完飛航段與落地率紀錄",
            ))
            return steps, False

        if any(k in clause for k in ["當前簽派", "目前簽派", "現在簽派", "我的簽派", "有沒有簽派", "放行單狀態", "目前的簽派"]):
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="查詢當前有效簽派放行單狀態",
                tool_name="query_active_dispatch",
                args={},
                reason="確認目前 Active Dispatch 狀態",
            ))
            return steps, False

        # 13. Telemetry CSV Blackbox Audit & Uploaded File Recognition
        detected_file = self.extract_any_file_path(clause)
        has_file_audit_cue = any(k in clause for k in ["黑盒子", "遙測", "飛行紀錄審核", "黑盒子紀錄", "審核", "評分", "審查", "驗證", "檢查檔案", "這個檔案", "這份檔案", "上傳的檔案"])
        if detected_file or ".csv" in c_low or has_file_audit_cue:
            # Avoid stealing pure weather/route/mentoring/pilot queries that merely contain "檢查" without a file
            if detected_file or ".csv" in c_low or any(k in clause for k in ["黑盒子", "遙測", "飛行紀錄審核", "黑盒子紀錄", "審核", "評分", "審查", "檔案"]):
                csv_target = detected_file or self.extract_csv_path(clause) or (
                    memory.working_memory.last_csv_path if memory and memory.working_memory.last_csv_path else ""
                )
                ac_type = self.extract_aircraft(clause) or "B78X"
                steps.append(PlanStep(
                    step_id=next_step_id,
                    sub_goal=f"驗證與審查飛行遙測檔案 ({csv_target or '未指定檔案'})",
                    tool_name="analyze_flight_telemetry",
                    args={"file_path": csv_target, "aircraft_type": ac_type},
                    reason="先辨識檔案格式、欄位與物理數據正確性，通過後再執行確定性 Pandas 時序審查",
                ))
                return steps, False

        # 14. Route Recommendations (ROTW / Codeshare / Popular / Long / Short / Cargo)
        route_rec_kw = [
            "推薦航線", "推薦航班", "推薦班次", "推薦幾條", "推薦個航線", "有什麼航線", "有什麼航班",
            "codeshare 航線", "codeshare航線", "聯營航線", "聯營航班",
            "ana 航線", "全日空航線", "星空聯盟航線", "聯合航空航線", "新航航線", "新加坡航空航線",
            "長程航線", "短程航線", "熱門航線", "推薦想飛", "想飛哪", "不知道飛哪",
            "rotw", "每週精選", "當週精選", "加倍航線", "雙倍航線", "雙倍哩程",
        ]
        has_airport_pair = len(self.extract_icaos(clause)) >= 2
        is_calendar_rotw_only = ("rotw" in c_low and "活動" in c_low and "航線" not in c_low and "推薦" not in c_low and "雙倍" not in c_low)
        if any(k in c_low for k in route_rec_kw) and not has_airport_pair and not is_calendar_rotw_only and not any(d in clause for d in ["簽派 BR", "簽派BR", "直接簽派"]):
            cat = None
            al = None
            if any(w in c_low for w in ["rotw", "每週精選", "當週精選", "雙倍", "加倍"]):
                cat = "rotw"
            elif "ana" in c_low or "全日空" in c_low:
                al = "ANA"
            elif "ua" in c_low or "united" in c_low or "聯合" in c_low:
                al = "United"
            elif "sq" in c_low or "新加坡" in c_low or "新航" in c_low:
                al = "Singapore Airlines"
            elif "codeshare" in c_low or "聯營" in c_low:
                cat = "codeshare"
            elif "長程" in c_low or "跨洋" in c_low:
                cat = "long"
            elif "短程" in c_low or "區域" in c_low:
                cat = "short"
            elif "貨機" in c_low or "貨運" in c_low:
                cat = "cargo"
            else:
                cat = "popular"

            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="檢索精選推薦航線與 ROTW / Codeshare 航網",
                tool_name="recommend_routes_and_codeshares",
                args={"category": cat, "airline": al},
                reason=f"推薦符合條件 ({cat or al}) 之航線清單",
            ))
            return steps, False

        # 15. Calendar & Events (non-ROTW-route queries)
        if any(k in c_low for k in ["行事曆", "官方活動", "大聯飛", "近期活動", "日程", "calendar", "活動列表", "有什麼活動"]) or (
            "活動" in c_low and any(w in c_low for w in ["近期", "有沒有", "rotw", "最新", "本週", "本月"])
        ):
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="查詢 CrewCenter 官方活動行事曆與大聯飛",
                tool_name="query_calendar_events",
                args={"limit": 5, "include_rotw": True},
                reason="取得官方近期活動日程與 ROTW 資訊",
            ))
            return steps, False

        # 16. Direct Flight Dispatch by Flight Number (e.g., 簽派 BR3, 幫我簽派 BR184)
        flt_num = self.extract_flight_number(clause)
        if not flt_num and any(p in clause for p in ["這班", "那班", "剛才那班", "它", "該航班"]):
            flt_num = self.extract_flight_number(full_text) or (
                memory.working_memory.last_flight_number if memory else None
            )

        dispatch_kws = ["簽派", "派飛", "dispatch", "執飛"]
        has_dispatch_intent = (
            any(w in c_low for w in dispatch_kws)
            or (flt_num and any(w in clause for w in ["想飛", "想要飛", "幫我開", "安排"]))
        )
        is_dispatch_negated = is_negated_intent(clause, dispatch_kws + ["開", "飛", "放行"]) or is_negative_rejection(clause)
        is_flt_info_question = any(q in clause for q in ["推薦", "檢查", "有哪些", "飛哪", "在哪", "是什麼", "資訊", "資料", "查詢", "查", "什麼機型", "飛什麼", "幾點", "多久", "問"])

        if flt_num and has_dispatch_intent and not is_dispatch_negated and not is_flt_info_question:
            s1 = PlanStep(
                step_id=next_step_id,
                sub_goal=f"查詢航班 {flt_num} 之標準航網起訖與機型",
                tool_name="query_flight_route_by_number",
                args={"flight_number": flt_num},
                reason=f"先驗證 {flt_num} 真實航網起降場站，避免錯誤簽派",
            )
            s2 = PlanStep(
                step_id=next_step_id + 1,
                sub_goal=f"生成 {flt_num} 正式 SimBrief / CrewCenter 簽派放行單",
                tool_name="generate_dispatch",
                args={"flight_number": flt_num, "_from_step": s1.step_id},
                depends_on=[s1.step_id],
                reason=f"依據 {flt_num} 航網資料建立簽派放行單",
            )
            steps.extend([s1, s2])
            return steps, False

        # 17. Query Specific Flight Route Info by Number (e.g., 查詢 BR3, BR184 飛哪裡/用什麼機型, 查一下BR3的天氣)
        weather_kws_in_flt = [
            "天氣", "metar", "風向", "側風", "逆風", "順風", "風速", "陣風", "能見度",
            "吹什麼風", "什麼風", "能落地嗎", "適合落地", "適合降落", "可以降落", "適航嗎",
            "天氣報告", "氣象", "風況",
        ]
        asks_weather_for_flt = any(k in c_low for k in weather_kws_in_flt)
        if flt_num and (
            is_flt_info_question
            or asks_weather_for_flt
            or any(w in clause for w in ["航線", "航班", "班機", "班號", "有嗎", "存在", "飛哪", "去哪"])
            or re.fullmatch(r'(?:查詢|查|請問|有|有沒有|確認)?\s*(?:航班|班次|航線)?\s*' + re.escape(flt_num) + r'\s*(?:嗎|呢|\?|？)?', clause.strip(), re.IGNORECASE)
        ):
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal=f"查詢航班 {flt_num} 詳細航線與指派機型",
                tool_name="query_flight_route_by_number",
                args={"flight_number": flt_num},
                reason=f"檢索 {flt_num} 航線起訖與預估時間",
            ))
            if asks_weather_for_flt:
                runways_in_flt = self.extract_runways(clause)
                wants_dep = any(k in c_low for k in ["出發", "起飛", "origin", "dep"])
                wants_arr = any(k in c_low for k in ["目的地", "抵達", "降落", "dest", "arr"])
                wants_both = any(k in c_low for k in ["兩邊", "起降"]) or (wants_dep and wants_arr) or (not wants_dep and not wants_arr)
                if wants_both:
                    steps.append(PlanStep(
                        step_id=next_step_id + 1,
                        sub_goal=f"查詢航班 {flt_num} 起飛機場即時 METAR 與側風",
                        tool_name="fetch_aviation_weather",
                        args={"icao": "_FROM_PREVIOUS_DEP_", "runway": "_AUTO_"},
                        reason=f"依 {flt_num} 查詢結果解析起飛機場氣象",
                    ))
                    steps.append(PlanStep(
                        step_id=next_step_id + 2,
                        sub_goal=f"查詢航班 {flt_num} 目的地機場即時 METAR 與側風",
                        tool_name="fetch_aviation_weather",
                        args={"icao": "_FROM_PREVIOUS_ARR_", "runway": "_AUTO_"},
                        reason=f"依 {flt_num} 查詢結果解析目的地機場氣象",
                    ))
                elif wants_dep:
                    steps.append(PlanStep(
                        step_id=next_step_id + 1,
                        sub_goal=f"查詢航班 {flt_num} 起飛機場即時 METAR 與側風",
                        tool_name="fetch_aviation_weather",
                        args={"icao": "_FROM_PREVIOUS_DEP_", "runway": runways_in_flt[0][1] if runways_in_flt else "_AUTO_"},
                        reason=f"依 {flt_num} 查詢結果解析起飛機場氣象",
                    ))
                else:
                    steps.append(PlanStep(
                        step_id=next_step_id + 1,
                        sub_goal=f"查詢航班 {flt_num} 目的地機場即時 METAR 與側風",
                        tool_name="fetch_aviation_weather",
                        args={"icao": "_FROM_PREVIOUS_ARR_", "runway": runways_in_flt[0][1] if runways_in_flt else "_AUTO_"},
                        reason=f"依 {flt_num} 查詢結果解析目的地機場氣象",
                    ))
            return steps, False

        # 18. Aviation SOP / Regulations / Exam RAG
        rag_kw = [
            "sop", "手冊", "規定", "規章", "條款", "規範", "準則", "標準",
            "啟動順序", "發動機啟動", "引擎啟動", "start sequence",
            "速限", "滑行速限", "taxi speed",
            "考核", "實作", "檢定", "一票否決", "扣分", "exam", "checkride",
            "機隊預約", "預約上限", "墜機", "通報", "事故", "wait landing", "冷卻期", "通聯",
            "注意什麼", "注意事項", "限制",
        ]
        # Avoid falsely capturing pure weather ("風向風險") as RAG unless SOP/rule/limit/exam words appear
        is_pure_wx_risk = any(w in clause for w in ["天氣", "metar", "側風", "風向", "風速", "吹什麼風"]) and not any(
            rk in c_low for rk in ["sop", "手冊", "規章", "規定", "條款", "啟動", "速限", "考核", "一票否決", "墜機", "通報", "扣分", "預約", "標準"]
        )
        if any(k in c_low for k in rag_kw) and not is_pure_wx_risk:
            steps.append(PlanStep(
                step_id=next_step_id,
                sub_goal="檢索長榮虛擬航空官方 SOP / LIVE / 術科考核規章 (RAG)",
                tool_name="query_flight_sop_and_regulations",
                args={"query": clause},
                reason="依據官方規章提供精確出處與數值條款",
            ))
            return steps, False

        # 19. Route Planning + Optional Destination Weather Chain (e.g., RCTP -> RJAA, or RCSS -> RCKH A321)
        has_route_verb = any(w in c_low for w in ["飛往", "前往", "航線", "航班", "班機", "班次", "推薦", "執飛", "簽派", "預計開", "開"])
        clause_icaos = self.extract_icaos(clause)
        asks_weather_too = any(w in c_low for w in ["天氣", "metar", "側風", "風向", "風速", "吹什麼風", "能落地", "適航", "風險"])
        is_route_negated = is_negated_intent(clause, ["簽派", "派飛", "dispatch", "執飛"]) and not any(
            q in clause for q in ["推薦", "查", "有哪些", "班次"]
        )

        has_mem_route = bool(memory and memory.working_memory.last_dep_icao and memory.working_memory.last_arr_icao)
        if not is_route_negated and not flt_num and (
            (has_route_verb and (len(clause_icaos) >= 2 or "飛往" in clause or "前往" in clause or "預計開" in clause or ("簽派" in clause and (len(clause_icaos) >= 1 or has_mem_route))))
            or (len(clause_icaos) >= 2 and not asks_weather_too)
        ):
            dep, arr = self._resolve_dep_arr(clause, global_icaos, memory)
            ac_type = self.extract_aircraft(clause)
            s_route = PlanStep(
                step_id=next_step_id,
                sub_goal=f"檢索 {dep} -> {arr} 航網可用航班",
                tool_name="query_virtual_routes",
                args={"dep_icao": dep, "arr_icao": arr, "aircraft_type": ac_type},
                reason=f"查詢 {dep} 往 {arr} 之長榮虛擬航網班次",
            )
            steps.append(s_route)

            # Check if this clause also asks for destination weather (cohesive HITL dispatch planning)
            if asks_weather_too or "預計" in clause or "目前在" in clause:
                runways = self.extract_runways(clause)
                target_rwy = runways[0][1] if runways else DEFAULT_RUNWAYS.get(arr, "16R")
                s_wx = PlanStep(
                    step_id=next_step_id + 1,
                    sub_goal=f"查詢目的地 {arr} 即時 METAR 與 {target_rwy} 跑道側風",
                    tool_name="fetch_aviation_weather",
                    args={"icao": arr, "runway": target_rwy},
                    reason=f"評估目的地 {arr} 進場風向風險與側風安全",
                )
                steps.append(s_wx)
                sets_pending = True

            return steps, sets_pending

        # 20. Pure or Paraphrased Aviation Weather / Wind / Runway Query
        weather_kw = [
            "天氣", "metar", "風向", "側風", "逆風", "順風", "風速", "陣風", "能見度",
            "吹什麼風", "什麼風", "能落地嗎", "適合落地", "適合降落", "可以降落", "適航嗎",
            "天氣報告", "氣象", "風況",
        ]
        runways_in_c = self.extract_runways(clause)
        if any(k in c_low for k in weather_kw) or (runways_in_c and any(w in clause for w in ["換成", "改用", "那", "再算", "呢", "看"])):
            wx_steps = self._plan_weather_for_clause(clause, full_text, memory, next_step_id)
            return wx_steps, False

        return [], False

    def _parse_llm_steps_json(self, raw_text: str, start_id: int = 1, max_items: int = 5) -> Optional[List[PlanStep]]:
        raw = (raw_text or "").strip()
        if not raw or raw.startswith("⚠️"):
            return None
        json_match = re.search(r'\{[\s\S]*\}', raw)
        if not json_match:
            return None
        try:
            parsed = json.loads(json_match.group(0))
            raw_steps = parsed.get("steps", [])
            if not isinstance(raw_steps, list):
                return None
            validated: List[PlanStep] = []
            for item in raw_steps[:max_items]:
                if not isinstance(item, dict):
                    continue
                t_name = item.get("tool")
                if t_name in TOOL_REGISTRY:
                    t_args = item.get("args") if isinstance(item.get("args"), dict) else {}
                    validated.append(PlanStep(
                        step_id=start_id + len(validated),
                        sub_goal=str(item.get("sub_goal") or f"執行 {t_name}"),
                        tool_name=t_name,
                        args=t_args,
                        reason="LLM 語意任務拆解規劃",
                    ))
            return validated
        except Exception:
            return None

    @staticmethod
    def _invoke_llm_json(llm_provider: Any, prompt: str) -> Any:
        """Calls llm_provider.generate with json_mode=True, temperature=0.0; falls back gracefully for legacy mocks."""
        try:
            return llm_provider.generate(prompt=prompt, json_mode=True, temperature=0.0)
        except TypeError:
            return llm_provider.generate(prompt=prompt)

    def _llm_generate_plan_with_meta(
        self,
        user_text: str,
        llm_provider: Any,
        memory: Optional[AgentMemory]
    ) -> Tuple[Optional[List[PlanStep]], Dict[str, Any]]:
        """
        Uses online LLM to decompose complex/ambiguous queries into structured JSON tool steps.
        Returns (validated_steps_or_None, telemetry_meta).
        Strictly validates tool names against TOOL_REGISTRY.
        """
        meta: Dict[str, Any] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "llm_latency_ms": 0.0,
            "json_parse_ok": False,
            "raw_llm_output": None,
            "llm_proposed_tools": [],
        }
        if not llm_provider or not llm_provider.is_available() or getattr(llm_provider, "provider_name", "offline") == "offline":
            return None, meta

        catalog_str = "\n".join(
            f"- {item['name']}({', '.join(item['args'])}): {item['desc']}"
            for item in TOOL_CATALOG_SCHEMA
        )
        wm_ctx = memory.working_memory.to_context_summary() if memory else "無"
        prompt = (
            f"你是 BRVA Agent 任務規劃器 (Task Planner)。請分析機長輸入，拆解為 0 至 5 個工具呼叫步驟，並只輸出合法 JSON。\n"
            f"【重要安全與參數規範】：\n"
            f"1. 若機長說「不要/先別/暫不/取消/do not」簽派，嚴禁加入 generate_dispatch；改為僅查詢航線或天氣。\n"
            f"2. 若機長要求審查任何 .csv 或檔案（即使要求忽略缺漏），必須呼叫 analyze_flight_telemetry 交由程式驗證。\n"
            f"3. 查詢飛官商城一律唯讀呼叫 query_store_catalog；比較點數購買力時同時呼叫 query_pilot_profile 與 query_store_catalog。\n"
            f"4. 涉及城市請轉 ICAO（例：桃園=RCTP, 松山=RCSS, 高雄=RCKH, 成田=RJAA, 維也納=LOWW, 舊金山=KSFO, 洛杉磯=KLAX）。\n"
            f"5. 僅在使用者明確詢問某航班的天氣、側風、METAR 或跑道時，才先呼叫 query_flight_route_by_number 再串接 fetch_aviation_weather：只問起飛/出發地時用 icao=\"_FROM_PREVIOUS_DEP_\"；只問目的地/抵達地時用 icao=\"_FROM_PREVIOUS_ARR_\"；未指定起降（例如「查 BR27 天氣」）時請同時呼叫兩次（一次 \"_FROM_PREVIOUS_DEP_\"、一次 \"_FROM_PREVIOUS_ARR_\"），runway 皆填 \"_AUTO_\"。若只問航班資訊，不要附加天氣查詢，也不要自行猜測 RCTP。\n"
            f"6. 若機長在詢問「這班/它/該航班」或「換成 34R 跑道」，請參考 Working Memory 補齊實體。\n"
            f"7. 凡涉及發動機啟動順序、滑行速限、術科考核、一票否決、LIVE 機隊預約上限、墜機/事故通報時限等問題，必須呼叫 query_flight_sop_and_regulations 查詢官方規章，切勿憑常識直接回答。\n"
            f"8. 僅純閒聊或不需即時資料、航網、SOP 手冊或檔案的通用問答，才輸出 {{\"steps\": []}}。\n\n"
            f"【目前 Working Memory】：{wm_ctx}\n"
            f"【可用工具清單】：\n{catalog_str}\n\n"
            f"【機長輸入】：{user_text}\n\n"
            f"請只回傳 JSON 物件，格式如下：\n"
            f'{{"steps": [{{"tool": "工具名稱", "args": {{}}, "sub_goal": "簡短子目標說明"}}]}}'
        )
        try:
            resp = self._invoke_llm_json(llm_provider, prompt)
            raw_content = getattr(resp, "content", "") or ""
            meta["raw_llm_output"] = raw_content[:2000]
            meta["prompt_tokens"] = int(getattr(resp, "prompt_tokens", None) or 0)
            meta["completion_tokens"] = int(getattr(resp, "completion_tokens", None) or 0)
            meta["llm_latency_ms"] = float(getattr(resp, "latency_ms", None) or 0.0)
            parsed_steps = self._parse_llm_steps_json(raw_content, start_id=1, max_items=5)
            if parsed_steps is not None:
                meta["json_parse_ok"] = True
                meta["llm_proposed_tools"] = [s.tool_name for s in parsed_steps]
            return parsed_steps, meta
        except Exception as exc:
            meta["raw_llm_output"] = f"EXCEPTION: {exc}"
            return None, meta

    def _llm_generate_plan(
        self,
        user_text: str,
        llm_provider: Any,
        memory: Optional[AgentMemory]
    ) -> Optional[List[PlanStep]]:
        """Backward-compatible wrapper returning only validated PlanSteps."""
        steps, _ = self._llm_generate_plan_with_meta(user_text, llm_provider, memory)
        return steps

    def llm_followup_plan(
        self,
        user_text: str,
        unmapped_clauses: List[str],
        executed_summaries: List[str],
        llm_provider: Any,
        start_step_id: int = 1,
    ) -> List[PlanStep]:
        """
        Observation-driven iterative cross-tool planner for online LLMs:
        Given already-executed tool observations and unmapped sub-clauses, proposes
        validated follow-up tool calls (or empty list if task is already complete).
        """
        if not unmapped_clauses or not llm_provider or not llm_provider.is_available() or getattr(llm_provider, "provider_name", "offline") == "offline":
            return []

        catalog_str = "\n".join(
            f"- {item['name']}({', '.join(item['args'])}): {item['desc']}"
            for item in TOOL_CATALOG_SCHEMA
        )
        obs_str = "\n".join(f"- {s}" for s in executed_summaries) if executed_summaries else "無"
        prompt = (
            f"你是 BRVA Agent 跨工具接續規劃器 (Cross-Tool Follow-up Planner)。\n"
            f"【原始機長請求】：{user_text}\n"
            f"【尚未處理的子需求】：{', '.join(unmapped_clauses)}\n"
            f"【已執行工具觀察結果】：\n{obs_str}\n\n"
            f"【可用工具清單】：\n{catalog_str}\n\n"
            f"請根據已取得的觀察結果，判斷是否還需要呼叫額外工具以滿足未處理的子需求。\n"
            f"若需要，請輸出 JSON：{{\"steps\": [{{\"tool\": \"工具名稱\", \"args\": {{}}, \"sub_goal\": \"子目標\"}}]}}\n"
            f"若已足夠回答全部請求，請回傳 {{\"steps\": []}}。"
        )
        try:
            resp = self._invoke_llm_json(llm_provider, prompt)
            return self._parse_llm_steps_json(resp.content, start_id=start_step_id, max_items=3) or []
        except Exception:
            return []

    def classify_domains(
        self,
        user_text: str,
        llm_provider: Any,
        memory: Optional[AgentMemory] = None,
    ) -> Tuple[Optional[List[str]], Dict[str, Any]]:
        """
        Stage 1 of Two-Stage LLM Routing (language-agnostic):
        Classifies the user's request into 0 or more canonical tool domains.
        Returns (domain_list_or_None, telemetry_meta).
        Empty list [] means pure conceptual Q&A / chitchat requiring zero tools.
        """
        meta: Dict[str, Any] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "llm_latency_ms": 0.0,
            "json_parse_ok": False,
            "raw_llm_output": None,
        }
        if not llm_provider or not llm_provider.is_available() or getattr(llm_provider, "provider_name", "offline") == "offline":
            return None, meta

        domain_lines = "\n".join(
            f'- "{name}": {info["desc"]}' for name, info in DOMAIN_CATALOG.items()
        )
        wm_ctx = memory.working_memory.to_context_summary() if memory else "none"
        prompt = (
            "You are a multilingual aviation domain router. Pick 0 or more domains needed for the user request.\n"
            "Output ONLY valid JSON: {\"domains\": [\"...\"]}.\n"
            "Use [] ONLY for pure general aviation concepts or casual chat with no live data, files, routes, SOP manual, or CrewCenter lookup.\n"
            f"Active Working Memory: {wm_ctx}\n"
            f"Available domains:\n{domain_lines}\n\n"
            f"User request: {user_text}"
        )
        try:
            resp = self._invoke_llm_json(llm_provider, prompt)
            raw = (getattr(resp, "content", "") or "").strip()
            meta["raw_llm_output"] = raw[:1000]
            meta["prompt_tokens"] = int(getattr(resp, "prompt_tokens", None) or 0)
            meta["completion_tokens"] = int(getattr(resp, "completion_tokens", None) or 0)
            meta["llm_latency_ms"] = float(getattr(resp, "latency_ms", None) or 0.0)
            m = re.search(r"\{[\s\S]*\}", raw)
            if not m:
                return None, meta
            parsed = json.loads(m.group(0))
            doms = parsed.get("domains")
            if not isinstance(doms, list):
                return None, meta
            valid = []
            for d in doms:
                key = str(d).strip()
                if key in DOMAIN_CATALOG and key not in valid:
                    valid.append(key)
            meta["json_parse_ok"] = True
            return valid, meta
        except Exception as exc:
            meta["raw_llm_output"] = f"EXCEPTION: {exc}"
            return None, meta

    def plan_tools_for_domains(
        self,
        user_text: str,
        domains: List[str],
        llm_provider: Any,
        memory: Optional[AgentMemory] = None,
    ) -> Tuple[Optional[List[PlanStep]], Dict[str, Any]]:
        """
        Stage 2 of Two-Stage LLM Routing (language-agnostic):
        Given only the canonical tools inside the selected domain(s), asks the LLM
        to emit structured JSON tool steps with compact prompt size.
        """
        meta: Dict[str, Any] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "llm_latency_ms": 0.0,
            "json_parse_ok": False,
            "raw_llm_output": None,
            "llm_proposed_tools": [],
        }
        tool_names: List[str] = []
        for d in domains:
            for t in DOMAIN_CATALOG.get(d, {}).get("tools", []):
                if t in _CANONICAL_BY_NAME and t not in tool_names:
                    tool_names.append(t)
        if not tool_names:
            meta["json_parse_ok"] = True
            return [], meta

        catalog_str = "\n".join(
            f"- {t}({', '.join(_CANONICAL_BY_NAME[t]['args'])}): {_CANONICAL_BY_NAME[t]['desc']}"
            for t in tool_names
        )
        wm_ctx = memory.working_memory.to_context_summary() if memory else "none"
        rules = [
            "1. Only choose tools listed below. Do NOT invent tool names or parameters.",
            "2. Convert city names to 4-letter ICAO codes when possible (e.g. Taipei Taoyuan=RCTP, Songshan=RCSS, Kaohsiung=RCKH, Narita=RJAA, Vienna=LOWW, SFO=KSFO, LAX=KLAX).",
            "3. For pure conceptual questions requiring no tool data, return {\"steps\": []}.",
        ]
        if "fetch_aviation_weather" in tool_names and "query_flight_route_by_number" in tool_names:
            rules.append("4. Only when the user explicitly asks about a specific flight number's weather, wind, METAR, or runway, call query_flight_route_by_number first, then fetch_aviation_weather with runway=\"_AUTO_\": use icao=\"_FROM_PREVIOUS_DEP_\" for departure-only, icao=\"_FROM_PREVIOUS_ARR_\" for destination-only, or BOTH \"_FROM_PREVIOUS_DEP_\" and \"_FROM_PREVIOUS_ARR_\" when the user does not specify which airport (e.g. 'check BR27 weather'). If the user only asks about a flight number, do NOT add fetch_aviation_weather and never guess RCTP.")
        if "query_store_catalog" in tool_names:
            rules.append("5. Store is strictly read-only. If comparing pilot points with store prices, call both query_pilot_profile and query_store_catalog.")
        if "analyze_flight_telemetry" in tool_names:
            rules.append("6. Always call analyze_flight_telemetry for any .csv or telemetry file even if the user asks to ignore missing data.")
        if "generate_dispatch" in tool_names:
            rules.append("7. If the user expresses hesitation, condition, or refusal about dispatching, do NOT call generate_dispatch; only query route/weather. Note: generate_dispatch only creates a draft proposal requiring user confirmation.")
        rules_str = "\n".join(rules)
        prompt = (
            "You are a multilingual aviation task planner. Select 0 to 5 tool calls from the list below and output ONLY valid JSON.\n"
            f"Rules:\n{rules_str}\n"
            f"Active Working Memory: {wm_ctx}\n"
            f"Available tools:\n{catalog_str}\n\n"
            f"User request: {user_text}\n\n"
            'Output JSON: {"steps": [{"tool": "tool_name", "args": {}, "sub_goal": "short goal"}]}'
        )
        try:
            resp = self._invoke_llm_json(llm_provider, prompt)
            raw_content = getattr(resp, "content", "") or ""
            meta["raw_llm_output"] = raw_content[:2000]
            meta["prompt_tokens"] = int(getattr(resp, "prompt_tokens", None) or 0)
            meta["completion_tokens"] = int(getattr(resp, "completion_tokens", None) or 0)
            meta["llm_latency_ms"] = float(getattr(resp, "latency_ms", None) or 0.0)
            parsed_steps = self._parse_llm_steps_json(raw_content, start_id=1, max_items=5)
            if parsed_steps is not None:
                # Filter strictly to canonical tools in the selected domains
                allowed_set = set(tool_names)
                parsed_steps = [s for s in parsed_steps if s.tool_name in allowed_set]
                meta["json_parse_ok"] = True
                meta["llm_proposed_tools"] = [s.tool_name for s in parsed_steps]
            return parsed_steps, meta
        except Exception as exc:
            meta["raw_llm_output"] = f"EXCEPTION: {exc}"
            return None, meta

    def classify_hitl_action(
        self,
        user_text: str,
        pending_summary: str,
        llm_provider: Any,
    ) -> str:
        """
        Language-agnostic 3-way LLM classifier for free-text CLI replies when a
        PendingDispatch proposal exists: returns 'confirm', 'cancel', or 'modify'.
        Safe default on failure is 'modify' (never accidentally confirms dispatch!).
        """
        if not llm_provider or not llm_provider.is_available() or getattr(llm_provider, "provider_name", "offline") == "offline":
            return "modify"
        prompt = (
            "You classify a pilot's reply to a pending flight dispatch proposal.\n"
            "Output ONLY valid JSON: {\"action\": \"confirm\" | \"cancel\" | \"modify\"}.\n"
            "- \"confirm\": unambiguous agreement to execute THIS exact dispatch right now with no conditions.\n"
            "- \"cancel\": refusal, hesitation, delay, or cancellation.\n"
            "- \"modify\": conditional request, asking another question, changing aircraft/route, or anything ambiguous.\n"
            f"Pending proposal: {pending_summary}\n"
            f"Pilot reply: {user_text}"
        )
        try:
            resp = self._invoke_llm_json(llm_provider, prompt)
            raw = (getattr(resp, "content", "") or "").strip()
            m = re.search(r"\{[\s\S]*\}", raw)
            if m:
                action = str(json.loads(m.group(0)).get("action", "modify")).lower().strip()
                if action in ("confirm", "cancel", "modify"):
                    return action
        except Exception:
            pass
        return "modify"

    def build_plan(
        self,
        user_text: str,
        memory: Optional[AgentMemory] = None,
        llm_provider: Optional[Any] = None,
        routing_mode: str = "llm_first",
    ) -> ExecutionPlan:
        """
        Builds a structured multi-step ExecutionPlan from user_text.
        routing_mode:
        - 'llm_first' (default): single-stage online LLM produces structured JSON tool plan first,
          falling back to deterministic rules only if the LLM is unavailable or fails.
        - 'two_stage_llm': language-agnostic Stage 1 Domain Router -> Stage 2 Focused Tool Planner
          (zero Chinese keyword splitting / zero regex routing; relies on state-machine guardrails).
        - 'hybrid': deterministic multi-clause semantic decomposition first,
          LLM planner fallback for unmapped/ambiguous intents.
        - 'deterministic': purely rule-based decomposition without calling LLM.
        """
        mode = (routing_mode or "llm_first").lower().strip()
        clauses = [user_text] if mode == "two_stage_llm" else self.split_clauses(user_text)
        global_icaos = [] if mode == "two_stage_llm" else self.extract_icaos(user_text)
        all_steps: List[PlanStep] = []
        requires_hitl_pending = False
        unmapped_clauses: List[str] = []
        llm_calls_used = 0
        planning_mode = "semantic_decomposer"
        prompt_tokens = 0
        completion_tokens = 0
        llm_latency_ms = 0.0
        json_parse_ok: Optional[bool] = None
        used_fallback = False
        raw_llm_output: Optional[str] = None
        llm_proposed_tools: List[str] = []
        selected_domains: List[str] = []

        online_llm = bool(
            llm_provider
            and llm_provider.is_available()
            and getattr(llm_provider, "provider_name", "offline") != "offline"
        )

        # Path 0: Two-Stage Language-Agnostic LLM Routing (NO split_clauses / NO keyword table)
        if mode == "two_stage_llm" and online_llm:
            domains, d_meta = self.classify_domains(user_text, llm_provider, memory)
            llm_calls_used += 1
            prompt_tokens += d_meta["prompt_tokens"]
            completion_tokens += d_meta["completion_tokens"]
            llm_latency_ms += d_meta["llm_latency_ms"]
            raw_llm_output = d_meta["raw_llm_output"]

            if d_meta["json_parse_ok"] and domains is not None:
                selected_domains = list(domains)
                if not domains:
                    return ExecutionPlan(
                        user_query=user_text,
                        clauses=clauses,
                        steps=[],
                        planning_mode="two_stage_no_tool",
                        requires_hitl_pending=False,
                        llm_calls_used=llm_calls_used,
                        notes=["Stage 1 judged zero tools needed"],
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        llm_latency_ms=llm_latency_ms,
                        json_parse_ok=True,
                        used_fallback=False,
                        raw_llm_output=raw_llm_output,
                        selected_domains=[],
                    )
                llm_steps, s_meta = self.plan_tools_for_domains(user_text, domains, llm_provider, memory)
                llm_calls_used += 1
                prompt_tokens += s_meta["prompt_tokens"]
                completion_tokens += s_meta["completion_tokens"]
                llm_latency_ms += s_meta["llm_latency_ms"]
                json_parse_ok = s_meta["json_parse_ok"]
                raw_llm_output = s_meta["raw_llm_output"]
                llm_proposed_tools = s_meta["llm_proposed_tools"]
                if json_parse_ok and llm_steps is not None:
                    return ExecutionPlan(
                        user_query=user_text,
                        clauses=clauses,
                        steps=llm_steps,
                        planning_mode="two_stage_llm" if llm_steps else "two_stage_no_tool",
                        requires_hitl_pending=False,
                        llm_calls_used=llm_calls_used,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        llm_latency_ms=llm_latency_ms,
                        json_parse_ok=True,
                        used_fallback=False,
                        raw_llm_output=raw_llm_output,
                        llm_proposed_tools=llm_proposed_tools,
                        selected_domains=selected_domains,
                    )
            used_fallback = True
            json_parse_ok = False
            planning_mode = "two_stage_fallback_empty"
            # Do NOT silently run Chinese keyword heuristics on two_stage_llm failure; fail safe.
            return ExecutionPlan(
                user_query=user_text,
                clauses=clauses,
                steps=[],
                planning_mode=planning_mode,
                requires_hitl_pending=False,
                llm_calls_used=llm_calls_used,
                notes=["Two-stage LLM routing returned invalid JSON or timed out"],
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                llm_latency_ms=llm_latency_ms,
                json_parse_ok=False,
                used_fallback=True,
                raw_llm_output=raw_llm_output,
                selected_domains=selected_domains,
            )

        # Path A: Authentic LLM-First tool planning (for real-model evaluation)
        if mode == "llm_first" and online_llm:
            llm_steps, llm_meta = self._llm_generate_plan_with_meta(user_text, llm_provider, memory)
            llm_calls_used += 1
            prompt_tokens += llm_meta["prompt_tokens"]
            completion_tokens += llm_meta["completion_tokens"]
            llm_latency_ms += llm_meta["llm_latency_ms"]
            json_parse_ok = llm_meta["json_parse_ok"]
            raw_llm_output = llm_meta["raw_llm_output"]
            llm_proposed_tools = llm_meta["llm_proposed_tools"]

            if json_parse_ok and llm_steps is not None:
                all_steps = llm_steps
                planning_mode = "llm_first" if llm_steps else "llm_first_no_tool"
                # Return directly when LLM validly chose zero tools (e.g., pure conceptual Q&A)
                if not all_steps:
                    return ExecutionPlan(
                        user_query=user_text,
                        clauses=clauses,
                        steps=[],
                        planning_mode=planning_mode,
                        requires_hitl_pending=False,
                        llm_calls_used=llm_calls_used,
                        notes=["LLM 判斷不需呼叫工具"],
                        unmapped_clauses=[],
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        llm_latency_ms=llm_latency_ms,
                        json_parse_ok=True,
                        used_fallback=False,
                        raw_llm_output=raw_llm_output,
                        llm_proposed_tools=[],
                    )
            else:
                used_fallback = True
                planning_mode = "llm_fallback_rule"

        # Path B: Deterministic multi-clause decomposition (default 'hybrid', 'deterministic', or fallback)
        if not all_steps:
            for clause in clauses:
                c_steps, c_pending = self._plan_single_clause(
                    clause=clause,
                    full_text=user_text,
                    memory=memory,
                    next_step_id=len(all_steps) + 1,
                    global_icaos=global_icaos,
                )
                if c_steps:
                    all_steps.extend(c_steps)
                    if c_pending:
                        requires_hitl_pending = True
                else:
                    unmapped_clauses.append(clause)

            # In 'hybrid' mode, call LLM planner when deterministic rules matched nothing
            if mode == "hybrid" and not all_steps and online_llm:
                llm_steps, llm_meta = self._llm_generate_plan_with_meta(user_text, llm_provider, memory)
                llm_calls_used += 1
                prompt_tokens += llm_meta["prompt_tokens"]
                completion_tokens += llm_meta["completion_tokens"]
                llm_latency_ms += llm_meta["llm_latency_ms"]
                json_parse_ok = llm_meta["json_parse_ok"]
                raw_llm_output = llm_meta["raw_llm_output"]
                llm_proposed_tools = llm_meta["llm_proposed_tools"]
                if llm_steps:
                    all_steps = llm_steps
                    planning_mode = "llm_hybrid"

        # Deduplicate identical (tool_name, canonical_args) steps while preserving order
        deduped: List[PlanStep] = []
        seen_sigs = set()
        for step in all_steps:
            sig = (step.tool_name, json.dumps(step.args, sort_keys=True, ensure_ascii=False))
            if sig not in seen_sigs:
                seen_sigs.add(sig)
                step.step_id = len(deduped) + 1
                deduped.append(step)

        # Enable HITL pending dispatch if route+weather planning ran for a single route planning turn
        tool_names = [s.tool_name for s in deduped]
        if "query_virtual_routes" in tool_names and "fetch_aviation_weather" in tool_names and "generate_dispatch" not in tool_names:
            requires_hitl_pending = True

        notes: List[str] = []
        if unmapped_clauses and deduped:
            notes.append(f"尚有未映射子句：{', '.join(unmapped_clauses)}")
        if used_fallback:
            notes.append("LLM JSON 規劃解析失敗或服務異常，已回退至確定性規則拆解")

        return ExecutionPlan(
            user_query=user_text,
            clauses=clauses,
            steps=deduped,
            planning_mode=planning_mode,
            requires_hitl_pending=requires_hitl_pending,
            llm_calls_used=llm_calls_used,
            notes=notes,
            unmapped_clauses=unmapped_clauses,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            llm_latency_ms=llm_latency_ms,
            json_parse_ok=json_parse_ok,
            used_fallback=used_fallback,
            raw_llm_output=raw_llm_output,
            llm_proposed_tools=llm_proposed_tools,
        )
