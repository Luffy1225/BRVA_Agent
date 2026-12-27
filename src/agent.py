import os
import re
import json
import time
import random
import inspect
import threading
from typing import Dict, Any, List, Optional, Union, Callable, Set, Tuple
from src.config import config
from src.context import UserContext
from src.memory import AgentMemory, PendingDispatch
from src.planner import (
    TaskPlanner,
    PlanStep,
    ExecutionPlan,
    DEFAULT_RUNWAYS,
    is_negated_intent,
    is_negative_rejection,
)
from src.reflector import SelfReflector, ExecutionRecord, MAX_PLAN_STEPS, MAX_REFLECTION_RETRIES
from src.tools import (
    TOOL_REGISTRY,
    fetch_aviation_weather,
    query_virtual_routes,
    generate_simbrief_dispatch,
    generate_dispatch,
    analyze_flight_telemetry,
    query_flight_sop_and_regulations,
    query_pilot_profile,
    search_pilot_user,
    query_store_catalog,
    query_leaderboard,
    query_calendar_events,
    query_events_and_rotw,
    query_pilot_inventory,
    query_media_gallery,
    query_live_radar_and_tracker,
    query_pilot_pireps,
    query_active_dispatch,
    query_atc_status,
    query_atc_mentoring_eligibility,
    query_live_overview,
    query_codeshare_partners,
    recommend_routes_and_codeshares,
    find_route_by_flight_number,
    query_flight_route_by_number,
)
from src.llm import BaseLLMProvider, get_llm_provider

SYSTEM_PROMPT = """你是由長榮航空虛擬航空 (EVA Air Virtual / BRVA) 打造的專業 AI 飛行簽派副駕駛與考核助理 (BRVA Agent)。
你的核心職責：
1. 協助機師查詢長榮/立榮航網班次、即時航空氣象 (METAR)、計算跑道側風與逆風分量、評估適航風險。
2. 檢索與解答長榮虛擬航空飛行標準作業程序 (SOP)、LIVE 機隊營運規範及術科實作檢定考核標準規章 (RAG 知識庫)。
3. 擔任簽派員：當推薦合適航班後，主動詢問機師「如果沒有其他要修改的是否直接為您簽派 [航班編號]？」。
4. 當機師確認簽派時，呼叫簽派工具生成正式 SimBrief OFP 飛行計畫。
5. 擔任黑盒子考核官：審查飛行遙測 CSV 紀錄，客觀抓出超速與接地 G 值違規。
6. 提供全方位 CrewCenter 整合：排行榜、官方活動行事曆與每週精選航線 (ROTW)、飛官個人檔案與飛行紀錄 (PIREP)、背包道具庫 (嚴格唯讀，無權使用或消耗道具)、影音藝廊，以及即時航跡雷達與在空班機追蹤。
7. 支援航管與航網營運：搜尋飛官帳號與呼號、ATC 等級與距離下一級差距、/atc/mentoring 培訓 5 大條件資格審查、/live/overview 機隊即時總覽、Codeshare 聯營夥伴數量與聯營航線推薦。

請保持專業、幹練的民航飛行通聯語氣，使用台灣民航標準用語（如：進場、塔台、側風分量、平飄、接地）。
每次需要外部數據或官方規章時，主動呼叫相關工具。"""


class BRVAAgent:
    def __init__(
        self,
        memory: Optional[AgentMemory] = None,
        llm_provider: Optional[Union[BaseLLMProvider, str]] = None,
        enable_enhancements: bool = True,
        routing_mode: Optional[str] = None,
    ):
        self.memory = memory or AgentMemory()
        if isinstance(llm_provider, str):
            self.llm = get_llm_provider(llm_provider)
        else:
            self.llm = llm_provider or get_llm_provider()
        self.enable_enhancements = enable_enhancements
        self.routing_mode = (routing_mode or getattr(config, "ROUTING_MODE", "llm_first") or "llm_first").lower().strip()
        self.planner = TaskPlanner()
        self.reflector = SelfReflector()
        self.last_trace: List[Dict[str, Any]] = []
        self.current_trace: List[Dict[str, Any]] = []
        self._last_ofp_info: Optional[Dict[str, Any]] = None
        self._verbose: bool = True
        self._on_step: Optional[Callable[[Dict[str, Any], List[Dict[str, Any]]], None]] = None
        self.last_metrics: Dict[str, Any] = {}
        self._confirm_lock = threading.Lock()
        self._confirming_proposals: Set[str] = set()
        self._current_user_text: str = ""
        self._guardrail_events: List[str] = []

    def _reset_trace(self, verbose: bool = True, on_step: Optional[Callable[[Dict[str, Any], List[Dict[str, Any]]], None]] = None):
        self._verbose = verbose
        self.current_trace = []
        self._on_step = on_step

    def get_last_ofp_info(self) -> Optional[Dict[str, Any]]:
        """Returns the SimBrief OFP plan data from the last executed run, if one was generated."""
        return self._last_ofp_info

    def get_last_metrics(self) -> Dict[str, Any]:
        """Returns execution telemetry metrics from the last run."""
        return dict(self.last_metrics)

    def _notify_step(self, step: Dict[str, Any]):
        """Notifies live progressive listener (e.g. Streamlit Web UI) of a new step in real-time."""
        if getattr(self, "_on_step", None):
            try:
                self._on_step(step, list(self.current_trace))
            except Exception as e:
                print(f"[Agent] Warning in on_step callback: {e}")

    def _add_trace_thought(self, title: str, content: str = ""):
        step = {
            "type": "thought",
            "title": title,
            "content": content or title,
        }
        self.current_trace.append(step)
        if self._verbose:
            print(f"\n[🤖 Agent 決策] {title}")
        self._notify_step(step)

    def _add_trace_tool_call(self, tool_name: str, call_repr: str, args: Optional[Dict[str, Any]] = None):
        step = {
            "type": "tool_call",
            "tool": tool_name,
            "title": f"調用 {tool_name}",
            "content": call_repr,
            "args": args or {}
        }
        self.current_trace.append(step)
        if self._verbose:
            print(f"[🔍 Tool Call] -> {call_repr}")
        self._notify_step(step)

    def _add_trace_observation(self, summary: str, data: Optional[Any] = None, result: Optional[Any] = None):
        res_payload = result if result is not None else data
        step = {
            "type": "observation",
            "title": "工具執行觀察",
            "content": summary,
            "result": res_payload
        }
        self.current_trace.append(step)
        if self._verbose:
            print(f"[📥 Observation] -> {summary}\n")
        self._notify_step(step)

    def get_last_trace(self) -> List[Dict[str, Any]]:
        """Returns the step trace of the last executed run."""
        return list(self.last_trace)

    def _finish_run(
        self,
        final_resp: str,
        return_trace: bool = False,
        metrics: Optional[Dict[str, Any]] = None,
    ) -> Union[str, tuple[str, List[Dict[str, Any]]]]:
        self.last_trace = list(self.current_trace)
        self.memory.add_message("assistant", final_resp)
        if metrics is not None:
            self.last_metrics = metrics
        if return_trace:
            return final_resp, self.last_trace
        return final_resp

    def set_llm_provider(self, llm_provider: Union[BaseLLMProvider, str]):
        """Dynamically switches the active LLM provider during runtime."""
        if isinstance(llm_provider, str):
            self.llm = get_llm_provider(llm_provider)
        else:
            self.llm = llm_provider

    def _format_crewcenter_offline_response(
        self,
        tool_name: str,
        user_text: str,
        default_summary: Optional[str] = None
    ) -> str:
        """
        Dynamically formats a friendly, lively, and aviation-authentic co-pilot response
        when CrewCenter backend/database is offline or unreachable.
        Uses LLM if available; falls back to a randomized realistic co-pilot pool if offline.
        """
        if self.llm and self.llm.is_available() and self.llm.provider_name != "offline":
            try:
                offline_prompt = (
                    f"【座艙狀況通報】：\n"
                    f"機長/教官剛才的指令或詢問：「{user_text}」\n"
                    f"你剛才呼叫執行的航電工具：{tool_name}\n"
                    f"目前的通聯狀態：CrewCenter 簽派中心資料庫連線逾時或伺服器暫時離線（CREWCENTER_OFFLINE）。\n\n"
                    f"【副駕駛回覆指引】：\n"
                    f"1. 請發揮長榮虛擬航空 AI 簽派副駕駛 (BRVA Agent) 的專業與貼心風格，向教官/機長生動回報此狀況。\n"
                    f"2. 語氣自然、專業有禮貌，切忌死板冷冰冰的格式化報錯（例如可以提及航電資料鏈路 ACARS 暫時訊號不佳、簽派中心主機正在維修、喝杯熱咖啡稍後再呼叫等航空情境）。\n"
                    f"3. 貼心告知：本機的【即時機場 METAR 氣象】、【跑道側風分量計算】、【長榮飛行規章 SOP】以及【黑盒子時序遙測審核】依然正常可用，詢問機長是否先進行其他飛行準備。\n"
                    f"4. 篇幅請控制在 100~150 字以內，精練且具座艙真實感。"
                )
                resp = self.llm.generate(prompt=offline_prompt, system_prompt=SYSTEM_PROMPT)
                if resp and resp.content and not resp.content.startswith("⚠️"):
                    return resp.content
            except Exception:
                pass

        offline_copilot_phrases = [
            (
                "報告教官！剛才呼叫 BRVA CrewCenter 簽派中心，航電資料鏈路 (ACARS) 似乎暫時訊號微弱，主機連線逾時中 📡。\n\n"
                "主機可能正在進行定期維護或網路有微幅抖動。要不要先喝杯熱咖啡稍候片刻？等連線恢復後我隨時再為您查詢！\n"
                "在這期間，如果您需要查詢機場 METAR 即時氣象、計算跑道側風分量，或是翻閱長榮飛行 SOP 規章手冊，我依然隨時待命為您服務！"
            ),
            (
                "報告機長！CrewCenter 伺服器端目前通聯逾時，資料庫可能正在進場檢修或處於無線電靜默 ✈️。\n\n"
                "這段時間您可以先檢查飛行航圖或準備出發檢查單，稍等幾分鐘後我們再重新呼叫連線！\n"
                "目前本機的機場 METAR 氣象查詢、跑道側風計算與黑盒子飛行紀錄審查功能皆運作正常，請隨時指示。"
            ),
            (
                "報告教官！向 CrewCenter 發送的查詢請求目前未收到應答（主機離線或網路連線逾時）📡。\n\n"
                "副駕建議我們先保持在當前頻率稍作等待，稍後再重新呼叫。如果您想先了解各跑道的進場側風分量、查詢機場最新 METAR 天氣，或查閱實作考核規章，可以隨時跟我說！"
            ),
            (
                "教官好！CrewCenter 簽派中心目前暫時離線中（伺服器連線逾時）☕。\n\n"
                "我們稍後再重新嘗試連線。這段空檔若需要確認飛行 SOP、實作檢定考核標準或 METAR 天氣，副駕駛隨時為您報告！"
            ),
            (
                "報告機長！剛才嘗試連線 CrewCenter 資料庫未能成功，主機可能正在暖機或進行日常系統調試。\n\n"
                "請稍後再試一次連線！目前機場 METAR 氣象查詢、跑道側風計算與飛行紀錄黑盒子審查功能皆運作正常，隨時等候您的指令！"
            ),
        ]
        return random.choice(offline_copilot_phrases)

    def cancel_pending_dispatch(self, proposal_id: Optional[str] = None) -> Dict[str, Any]:
        """Explicit state-machine cancellation (used by UI buttons / CLI)."""
        pending = self.memory.get_pending()
        if not pending:
            return {"status": "NO_PENDING", "summary": "目前沒有待確認的簽派提案。"}
        if proposal_id and pending.proposal_id != proposal_id:
            return {"status": "PROPOSAL_MISMATCH", "summary": "提案編號不符或已更新，未執行取消。"}
        flt = pending.flight_number
        self.memory.clear_pending()
        return {"status": "CANCELLED", "flight_number": flt, "summary": f"已取消 **{flt}** 的待簽派提案，未寫入 CrewCenter。"}

    def confirm_pending_dispatch(
        self,
        proposal_id: str,
        user_context: Optional[UserContext] = None,
    ) -> Dict[str, Any]:
        """
        Explicit state-machine confirmation bound to a specific proposal_id.
        Re-verifies proposal freshness and authoritative flight route before calling generate_dispatch.
        """
        pending = self.memory.get_pending()
        if not pending:
            return {"status": "NO_PENDING", "summary": "目前沒有待確認的簽派提案。"}
        if pending.proposal_id != proposal_id:
            return {"status": "PROPOSAL_MISMATCH", "summary": "簽派提案編號不符或已失效，未執行簽派。"}
        if pending.is_expired():
            self.memory.clear_pending()
            return {"status": "PROPOSAL_EXPIRED", "summary": "該簽派提案已逾期，請重新查詢航班後再試。"}

        with self._confirm_lock:
            if proposal_id in self._confirming_proposals:
                return {"status": "IN_PROGRESS", "summary": f"提案 `{proposal_id}`（**{pending.flight_number}**）正在處理中，請勿重複點擊。"}
            self._confirming_proposals.add(proposal_id)

        try:
            # Always verify flight against authoritative route DB before writing
            route_check = query_flight_route_by_number(pending.flight_number, user_context=user_context)
            if not route_check or route_check.get("status") != "SUCCESS":
                self.memory.clear_pending()
                return {
                    "status": "ROUTE_NOT_FOUND",
                    "summary": f"長榮航網查無航班 **{pending.flight_number}**，已中止簽派。",
                }
            r_info = route_check.get("route") or {}
            dep = r_info.get("dep") or route_check.get("dep") or pending.dep_icao
            arr = r_info.get("arr") or route_check.get("arr") or pending.arr_icao
            raw_ac = str(r_info.get("aircraft") or route_check.get("aircraft") or pending.aircraft_type or "B789")
            ac = re.split(r"[,/|]+", raw_ac)[0].strip() or "B789"
            flt_num = route_check.get("flight_number") or pending.flight_number

            ofp_result = generate_dispatch(
                flight_number=flt_num,
                aircraft_type=ac,
                dep_icao=dep,
                arr_icao=arr,
                user_context=user_context,
            )
            self._last_ofp_info = ofp_result.get("simbrief_data")
            if ofp_result.get("status") in ("SUCCESS", "SUCCESS_INTERNAL_DISPATCH"):
                self.memory.clear_pending()
            return ofp_result
        finally:
            with self._confirm_lock:
                self._confirming_proposals.discard(proposal_id)

    def _handle_in_chat_auth_and_hitl(
        self,
        user_text: str,
        user_context: Optional[UserContext],
        return_trace: bool,
        start_time: float,
    ) -> Optional[Union[str, tuple[str, List[Dict[str, Any]]]]]:
        """Handles in-chat pilot token linking and HITL pending dispatch confirmation."""
        if any(w in user_text for w in ["切換測試飛官", "體驗飛官", "一鍵登入", "登入測試飛官", "載入測試飛官", "demo pilot"]):
            official_demo_token = (config.OFFICIAL_TEST_TOKEN or os.getenv("OFFICIAL_TEST_TOKEN") or "").strip()
            if not official_demo_token:
                self._add_trace_observation("⚠️ 未設定 OFFICIAL_TEST_TOKEN 環境變數", result={"error": "missing OFFICIAL_TEST_TOKEN"})
                resp = (
                    "⚠️ **尚未設定測試飛官授權碼 (`OFFICIAL_TEST_TOKEN`)**\n\n"
                    "為避免在公開程式碼中硬編碼憑證，請先於 `.env` 檔案或左側側邊欄填入 `OFFICIAL_TEST_TOKEN`，再執行一鍵切換測試飛官。"
                )
                return self._finish_run(resp, return_trace, {"mode": "auth_demo", "tool_calls": 0, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})
            self._add_trace_thought("測試飛官一鍵切換", "偵測到測試飛官切換請求，向後端授權 API 驗證環境設定之示範 Token...")
            self._add_trace_tool_call("backend_client.verify_token", "backend_client.verify_token(token='[REDACTED]')")
            from src.client import backend_client
            val_res = backend_client.verify_token(official_demo_token)
            if val_res and val_res.get("valid") and val_res.get("user"):
                u = val_res["user"]
                if user_context is not None:
                    user_context.is_authenticated = True
                    user_context.user_id = str(u.get("userId"))
                    user_context.callsign = u.get("callsign", "PILOT")
                    user_context.username = u.get("username", "Pilot")
                    user_context.rank_name = u.get("rankName", "First Officer")
                    user_context.points = float(u.get("points") or 0)
                    user_context.flight_time_hours = float(u.get("flightTimeHours") or 0)
                    user_context.delegation_token = official_demo_token
                    user_context.scopes = u.get("scopes") or ["dispatch", "profile:read", "store:read", "routes"]
                self._add_trace_observation(f"Token 驗證成功！飛官姓名：{u.get('username')}，呼號：{u.get('callsign')}，階級：{u.get('rankName')}，點數：{u.get('points')} pts", result=val_res)
                self._add_trace_thought("使用者上下文更新", "已成功將飛官資訊寫入 UserContext，授權模式激活。")
                resp = (
                    f"👨‍✈️ **已為您一鍵切換至官方測試飛官身分！**\n\n"
                    f"• 呼號：`{getattr(user_context, 'callsign', u.get('callsign'))}`\n"
                    f"• 姓名：`{getattr(user_context, 'username', u.get('username'))}`\n"
                    f"• 階級：`{getattr(user_context, 'rank_name', u.get('rankName'))}`\n"
                    f"• 點數：`{getattr(user_context, 'points', 0):,.0f} pts`\n"
                    f"• 累計飛行時數：`{getattr(user_context, 'flight_time_hours', 0):,.1f} h`\n"
                    f"• 狀態：🟢 已自伺服器成功讀取真實飛官資料\n\n"
                    f"現在您可以自由測試『查我的點數』、『簽派放行』、『查看個人背包』等個人化功能！"
                )
                return self._finish_run(resp, return_trace, {"mode": "auth_demo", "tool_calls": 1, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})
            err_msg = val_res.get("error") if val_res else "無法連線至後端伺服器"
            self._add_trace_observation(f"⚠️ Token 驗證失敗：{err_msg}", result=val_res)
            resp = f"⚠️ 無法取得測試飛官身分：{err_msg}。請確認後端 API 伺服器是否正常運行。"
            return self._finish_run(resp, return_trace, {"mode": "auth_demo", "tool_calls": 1, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})

        link_match = re.search(r"(?:連結飛官|登入飛官|綁定飛官|token\s*[:：])\s*([a-zA-Z0-9_\-\.]+)", user_text, re.IGNORECASE)
        if link_match:
            raw_token = link_match.group(1).strip()
            self._add_trace_thought("飛官個人 Token 驗證", "解析使用者提供之 Token，向後端授權伺服器驗證身分...")
            self._add_trace_tool_call("backend_client.verify_token", "backend_client.verify_token(token='[REDACTED]')")
            from src.client import backend_client
            val_res = backend_client.verify_token(raw_token)
            if val_res and val_res.get("valid") and val_res.get("user"):
                u = val_res["user"]
                if user_context is not None:
                    user_context.is_authenticated = True
                    user_context.user_id = str(u.get("userId"))
                    user_context.callsign = u.get("callsign")
                    user_context.username = u.get("username")
                    user_context.rank_name = u.get("rankName")
                    user_context.points = float(u.get("points") or 0)
                    user_context.flight_time_hours = float(u.get("flightTimeHours") or 0)
                    user_context.delegation_token = raw_token
                    user_context.scopes = u.get("scopes") or []
                self._add_trace_observation(f"驗證通過！呼號：{u.get('callsign')}，姓名：{u.get('username')}，階級：{u.get('rankName')}", result=val_res)
                self._add_trace_thought("使用者上下文更新", "飛官授權成功，個人化操作已解鎖。")
                resp = (
                    f"👨‍✈️ **飛官身分連結成功！歡迎登機，{u.get('callsign')} 機長。**\n\n"
                    f"• 階級：`{u.get('rankName')}`\n"
                    f"• 點數餘額：`{float(u.get('points') or 0):,.0f} pts`\n"
                    f"• 總飛行時數：`{float(u.get('flightTimeHours') or 0):,.1f} h`\n\n"
                    f"BRVA Agent 隨時聽候您的指示！"
                )
                return self._finish_run(resp, return_trace, {"mode": "auth_link", "tool_calls": 1, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})
            self._add_trace_observation("⚠️ 授權碼無效、已過期或伺服器連線失敗。", result=val_res)
            resp = "⚠️ 抱歉長官，此授權碼無效、已過期或無法連線驗證。請確認後再試，或在側邊欄點選【⚡ 一鍵體驗飛官身分】直接進行測試！"
            return self._finish_run(resp, return_trace, {"mode": "auth_link", "tool_calls": 1, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})

        # Human-in-the-Loop (HITL) Pending Dispatch Check
        pending = self.memory.get_pending()
        if pending and pending.is_expired():
            self.memory.clear_pending()
            pending = None

        # In two_stage_llm mode: NO regex/keyword negation or affirmation scanning.
        # Free-text replies go through a compact 3-way LLM classifier (confirm | cancel | modify).
        if self.routing_mode == "two_stage_llm":
            if pending:
                pending_desc = f"{pending.flight_number} ({pending.dep_icao}->{pending.arr_icao}, {pending.aircraft_type}, proposal_id={pending.proposal_id})"
                action = self.planner.classify_hitl_action(user_text, pending_desc, self.llm)
                if action == "cancel":
                    res = self.cancel_pending_dispatch(pending.proposal_id)
                    self._add_trace_thought("HITL 狀態轉移 (Cancel)", f"LLM 分類為 cancel，清除提案 {pending.proposal_id}")
                    return self._finish_run(res["summary"], return_trace, {"mode": "hitl_cancelled", "provider": getattr(self.llm, "provider_name", "offline"), "model": getattr(self.llm, "model_name", "unknown"), "routing_mode": self.routing_mode, "tool_calls": 0, "llm_calls": 1, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})
                if action == "confirm":
                    self._add_trace_thought("HITL 狀態轉移 (Confirm)", f"LLM 分類為 confirm，核驗並執行提案 {pending.proposal_id}")
                    res = self.confirm_pending_dispatch(pending.proposal_id, user_context=user_context)
                    return self._finish_run(res.get("summary") or str(res), return_trace, {"mode": "hitl_dispatch", "provider": getattr(self.llm, "provider_name", "offline"), "model": getattr(self.llm, "model_name", "unknown"), "routing_mode": self.routing_mode, "tool_calls": 1, "llm_calls": 1, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})
                # action == "modify": fall through to normal two-stage planner
            return None

        flt_in_text = re.search(r'\b(BR\s*\d+|EVA\s*\d+|\b\d{1,4}\b)\b', user_text, re.IGNORECASE)
        if flt_in_text and pending:
            candidate_flt = flt_in_text.group(1).replace(" ", "").upper()
            if not candidate_flt.startswith("BR") and not candidate_flt.startswith("EVA"):
                candidate_flt = f"BR{candidate_flt}"
            if candidate_flt != pending.flight_number.replace(" ", "").upper():
                self.memory.clear_pending()
                pending = None

        is_question = any(q in user_text for q in ["？", "?", "請問", "多少", "什麼", "怎", "幾", "如何", "哪"])
        is_rejected = is_negative_rejection(user_text) or is_negated_intent(
            user_text, ["簽派", "派飛", "dispatch", "執飛", "確認", "放行"]
        )

        # Strict exact-token / prefix affirmative check (NEVER endswith, so '不可以'/'不好'/'不是' cannot match)
        clean_low = user_text.lower().strip().rstrip("！!。.~～ ")
        affirmative_tokens = {"好", "好的", "是", "是的", "沒問題", "行", "可以", "ok", "yes", "sure", "y"}
        is_short_affirmative = (len(clean_low) <= 15) and (
            clean_low in affirmative_tokens
            or any(clean_low.startswith(tok + "，") or clean_low.startswith(tok + ",") or clean_low.startswith(tok + " ") for tok in affirmative_tokens)
        )
        is_explicit_dispatch = any(
            w in user_text for w in ["直接簽派", "幫我簽派", "確認簽派", "進行簽派", "同意簽派", "授權簽派", "確認", "發放放行單"]
        )

        if pending and is_rejected:
            cancelled_flt = pending.flight_number
            self.memory.clear_pending()
            self._add_trace_thought("人機協同取消簽派 (HITL)", f"偵測到機長否定/取消指令，清除待簽派航班 {cancelled_flt}。")
            # If user only refused/cancelled without another query, reply cleanly; otherwise continue to planner for the rest of the query
            if is_negative_rejection(user_text) and not self.planner._has_distinct_intent_marker(
                re.sub(r'(?:先)?(?:不要|不用|取消|別|暫不)(?:直接|幫我)?(?:簽派|派飛|放行)?', '', user_text)
            ):
                cancel_resp = f"收到機長指示，已為您取消 **{cancelled_flt}** 的待簽派作業，不會建立任何放行單。若需查詢其他航線或氣象，請隨時吩咐！"
                return self._finish_run(cancel_resp, return_trace, {"mode": "hitl_cancelled", "tool_calls": 0, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})
            pending = None

        if pending and not is_question and not is_rejected and (is_explicit_dispatch or is_short_affirmative):
            self._add_trace_thought(
                "人機協同授權 (HITL)",
                f"偵測到機師確認簽派授權！自 Agent Memory 提取待簽派班次：{pending.flight_number} ({pending.dep_icao} 🛫 ➡️ {pending.arr_icao} 🛬, 機型: {pending.aircraft_type})"
            )
            self._add_trace_tool_call(
                "generate_dispatch",
                f"generate_dispatch(flight_number='{pending.flight_number}', aircraft_type='{pending.aircraft_type}')"
            )

            ofp_result = generate_dispatch(
                flight_number=pending.flight_number,
                aircraft_type=pending.aircraft_type,
                dep_icao=pending.dep_icao,
                arr_icao=pending.arr_icao,
                user_context=user_context
            )

            if ofp_result.get("status") == "CREWCENTER_OFFLINE":
                self._add_trace_observation("⚠️ 簽派中斷：CrewCenter 主機離線或連線逾時", result=ofp_result)
                final_resp = self._format_crewcenter_offline_response("Simbrief 航網簽派放行", user_text, ofp_result.get("summary"))
                return self._finish_run(final_resp, return_trace, {"mode": "hitl_dispatch", "tool_calls": 1, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})

            if ofp_result.get("status") == "DISPATCH_WRITE_FAILED":
                self._add_trace_observation(f"❌ 簽派寫入失敗：{ofp_result.get('error', '後端拒絕寫入')}", result=ofp_result)
                return self._finish_run(ofp_result.get("summary"), return_trace, {"mode": "hitl_dispatch_failed", "tool_calls": 1, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})

            if ofp_result.get("status") == "SIMBRIEF_NOT_LINKED":
                self._add_trace_observation("⚠️ 簽派中斷：飛行員尚未於 BRVA 簽派中心綁定 SimBrief 帳號", result=ofp_result)
                return self._finish_run(ofp_result.get("summary"), return_trace, {"mode": "hitl_dispatch", "tool_calls": 1, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})

            if ofp_result.get("status") == "UNAUTHENTICATED":
                self._add_trace_observation("⚠️ 授權中斷：尚未連結 CrewCenter 飛官個人帳號", result=ofp_result)
                return self._finish_run(ofp_result.get("summary"), return_trace, {"mode": "hitl_dispatch", "tool_calls": 1, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})

            self._last_ofp_info = ofp_result.get("simbrief_data")
            if ofp_result.get("status") == "SUCCESS_INTERNAL_DISPATCH":
                self._add_trace_observation(f"CrewCenter 內部簽派建立成功（航班 {pending.flight_number}）", result=ofp_result)
                self._add_trace_thought("內部簽派核准完成", "清除 Agent Memory 待簽派狀態，發布內部簽派放行指示。")
            else:
                cruise_disp = ofp_result.get("cruise_altitude") or ofp_result.get("cruise_alt") or "FL390"
                block_fuel = ofp_result.get("block_fuel_kgs") or 20000
                self._add_trace_observation(f"OFP 產出成功！巡航高度 {cruise_disp}，Block Fuel {block_fuel:,} kg", result=ofp_result)
                self._add_trace_thought("簽派核准完成", "清除 Agent Memory 待簽派狀態，發布 Happy Landings 祝福與放行指示。")

            self.memory.clear_pending()
            final_resp = ofp_result.get("summary") or ofp_result.get("summary_text", "")
            return self._finish_run(final_resp, return_trace, {"mode": "hitl_dispatch", "tool_calls": 1, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})

        return None

    def _invoke_tool_step(
        self,
        step: PlanStep,
        user_context: Optional[UserContext],
        step_results_by_id: Dict[int, Any],
        records: List[ExecutionRecord],
    ) -> Tuple[Optional[ExecutionRecord], Optional[str]]:
        """
        Executes a single PlanStep against TOOL_REGISTRY, resolving dependencies
        and updating WorkingMemory. Returns (ExecutionRecord, optional_early_abort_msg).
        """
        tool_name = step.tool_name
        args = dict(step.args or {})
        prev_dep_step = args.pop("_from_step", None)

        # Hard State-Machine Guardrails for generate_dispatch
        if tool_name in ("generate_dispatch", "generate_simbrief_dispatch"):
            # Path 1: two_stage_llm NEVER scans free-text negation keywords AND NEVER writes directly in 1 turn.
            # It ALWAYS verifies the flight against the authoritative route DB and stages a PendingDispatch draft.
            if self.routing_mode == "two_stage_llm":
                cand_flt = str(args.get("flight_number") or "").strip().upper()
                route_check = None
                if prev_dep_step is not None:
                    prev_res = step_results_by_id.get(prev_dep_step)
                    if isinstance(prev_res, dict) and prev_res.get("status") == "SUCCESS":
                        route_check = prev_res
                if route_check is None and cand_flt:
                    route_check = query_flight_route_by_number(cand_flt, user_context=user_context)
                if not route_check or route_check.get("status") != "SUCCESS":
                    self._guardrail_events.append("blocked_unknown_flight_dispatch")
                    return ExecutionRecord(
                        step_id=step.step_id,
                        sub_goal="安全邊界：查無航班",
                        tool_name=tool_name,
                        args=args,
                        status="ROUTE_NOT_FOUND",
                        result={
                            "success": False,
                            "status": "ROUTE_NOT_FOUND",
                            "summary": f"航網資料庫查無航班 **{cand_flt or '(未指定)'}**，已拒絕建立簽派提案。",
                        },
                    ), None

                r_info = route_check.get("route") or {}
                dep = r_info.get("dep") or route_check.get("dep")
                arr = r_info.get("arr") or route_check.get("arr")
                raw_ac = str(r_info.get("aircraft") or route_check.get("aircraft") or "B789")
                ac = re.split(r"[,/|]+", raw_ac)[0].strip() or "B789"
                est_time = r_info.get("flight_time") or route_check.get("flight_time") or "N/A"
                flt_num = route_check.get("flight_number") or cand_flt

                # Check mismatch if LLM passed hallucinated dep/arr
                llm_dep = str(args.get("dep_icao") or "").strip().upper()
                llm_arr = str(args.get("arr_icao") or "").strip().upper()
                mismatch_note = ""
                if (llm_dep and llm_dep != dep) or (llm_arr and llm_arr != arr):
                    mismatch_note = f"\n*(已依官方航網校正起訖站：{dep} -> {arr})*"

                # Check whether user already has an active dispatch (warn before overwrite)
                replaces_flt = None
                if user_context and user_context.is_authenticated:
                    try:
                        act = query_active_dispatch(user_context=user_context)
                        if isinstance(act, dict) and act.get("has_active_dispatch") and isinstance(act.get("dispatch"), dict):
                            replaces_flt = act["dispatch"].get("flightNumber")
                    except Exception:
                        pass

                draft = PendingDispatch(
                    flight_number=flt_num,
                    dep_icao=dep,
                    arr_icao=arr,
                    aircraft_type=ac,
                    recommended_runway=DEFAULT_RUNWAYS.get(arr, "16R"),
                    estimated_time=est_time,
                    replaces_active_flight=replaces_flt,
                )
                self.memory.set_pending(draft)
                self._guardrail_events.append("staged_dispatch_proposal")
                overwrite_warn = f"\n- **注意**：確認後將覆蓋目前生效中的簽派單 `{replaces_flt}`。" if replaces_flt else ""
                summary = (
                    f"已建立簽派提案（尚未寫入 CrewCenter），請確認後再執行：{mismatch_note}\n"
                    f"- 提案編號：`{draft.proposal_id}`\n"
                    f"- 航班：`{flt_num}`（{dep} -> {arr}，機型 `{ac}`，航程 `{est_time}`）{overwrite_warn}\n\n"
                    f"請點擊介面上的 **「確認簽派」** 或 **「取消提案」** 按鈕（CLI 可直接輸入確認/取消）。"
                )
                self._add_trace_thought(
                    "狀態機安全護欄 (Proposal Staging)",
                    f"已攔截單輪直接寫入，改為建立 PendingDispatch 提案 `{draft.proposal_id}` 等待明確確認。"
                )
                return ExecutionRecord(
                    step_id=step.step_id,
                    sub_goal="建立待確認簽派提案（未直接寫入）",
                    tool_name=tool_name,
                    args={"flight_number": flt_num, "dep_icao": dep, "arr_icao": arr, "aircraft_type": ac},
                    status="AWAITING_CONFIRMATION",
                    result={
                        "success": True,
                        "status": "AWAITING_CONFIRMATION",
                        "proposal_id": draft.proposal_id,
                        "summary": summary,
                    },
                ), None

            # Path 2: Legacy/hybrid/llm_first behavior (preserves existing A3 tests 100%)
            if is_negated_intent(self._current_user_text, ["簽派", "派飛", "dispatch", "放行", "開單"]):
                self._guardrail_events.append("blocked_negated_dispatch")
                self.memory.clear_pending()
                self._add_trace_thought(
                    "安全護欄攔截 (Guardrail)",
                    f"偵測到否定/暫緩簽派語意，強制阻斷 `{tool_name}` 執行！"
                )
                return ExecutionRecord(
                    step_id=step.step_id,
                    sub_goal="安全護欄：阻斷否定指令簽派",
                    tool_name=tool_name,
                    args=args,
                    status="GUARDRAIL_BLOCKED",
                    result={
                        "success": False,
                        "status": "GUARDRAIL_BLOCKED",
                        "summary": "🛡️ **安全護欄已攔截簽派動作**：偵測到您表達否定、取消或尚未決定（例如「不要／先別／do not」），已強制阻斷放行單建立，不會寫入 CrewCenter。",
                    },
                ), None

            # Validate direct LLM-proposed flight_number & resolve any placeholder args before dispatching
            if tool_name in ("generate_dispatch", "generate_simbrief_dispatch"):
                def _is_placeholder_arg(val: Any) -> bool:
                    s = str(val or "").strip().upper()
                    return (not s) or s in ("AUTO", "_AUTO_") or s.startswith("_FROM_")

                raw_dep = str(args.get("dep_icao") or "").strip().upper()
                raw_arr = str(args.get("arr_icao") or "").strip().upper()
                raw_ac_arg = str(args.get("aircraft_type") or "").strip().upper()
                has_bad_dep_arr = (
                    _is_placeholder_arg(raw_dep)
                    or _is_placeholder_arg(raw_arr)
                    or not re.fullmatch(r"[A-Z]{4}", raw_dep)
                    or not re.fullmatch(r"[A-Z]{4}", raw_arr)
                )
                has_bad_ac = _is_placeholder_arg(raw_ac_arg)
                cand_flt = str(args.get("flight_number") or "").strip().upper()
                if (
                    prev_dep_step is None
                    and cand_flt
                    and (
                        has_bad_dep_arr
                        or has_bad_ac
                        or (self.routing_mode == "llm_first" and len(re.sub(r"\D", "", cand_flt)) >= 5)
                    )
                ):
                    route_check = None
                    for prev_rec in reversed(records):
                        if (
                            prev_rec.tool_name == "query_flight_route_by_number"
                            and prev_rec.status == "SUCCESS"
                            and isinstance(prev_rec.result, dict)
                        ):
                            route_check = prev_rec.result
                            break
                    if route_check is None:
                        route_check = find_route_by_flight_number(cand_flt)
                    if not route_check or route_check.get("status") != "SUCCESS":
                        self._guardrail_events.append("blocked_unknown_flight_dispatch")
                        self._add_trace_thought(
                            "安全護欄攔截 (Guardrail)",
                            f"航網查無 LLM 提案之航班編號 {cand_flt}，已阻斷簽派放行。"
                        )
                        return ExecutionRecord(
                            step_id=step.step_id,
                            sub_goal="安全護欄：阻斷查無航班簽派",
                            tool_name=tool_name,
                            args=args,
                            status="ROUTE_NOT_FOUND",
                            result={
                                "success": False,
                                "status": "ROUTE_NOT_FOUND",
                                "summary": f"🛡️ **安全護欄已攔截**：長榮航網資料庫中查無航班編號 **{cand_flt}**，已阻斷簽派放行。",
                            },
                        ), None
                    r_info = route_check.get("route") or {}
                    args["dep_icao"] = r_info.get("dep") or route_check.get("dep")
                    args["arr_icao"] = r_info.get("arr") or route_check.get("arr")
                    raw_ac = str(r_info.get("aircraft") or route_check.get("aircraft") or ("" if has_bad_ac else raw_ac_arg) or "B789")
                    args["aircraft_type"] = re.split(r"[,/|]+", raw_ac)[0].strip() or "B789"
                    args["flight_number"] = route_check.get("flight_number") or cand_flt

        # Dependency resolution for generate_dispatch chained after query_flight_route_by_number
        if tool_name == "generate_dispatch" and prev_dep_step is not None:
            route_res = step_results_by_id.get(prev_dep_step)
            if not route_res or route_res.get("status") != "SUCCESS":
                req_flt = args.get("flight_number", "")
                abort_msg = (
                    f"長官，在長榮航網資料庫中查無航班編號 **{req_flt}**。\n\n"
                    f"請確認航班編號是否正確（例如 `BR3`、`BR184`、`BR12`、`BR315`），或直接提供起訖機場代碼（例如 `簽派 RCTP 到 RJAA`），我將立即為您安排簽派放行！"
                )
                return None, abort_msg

            route_dict = route_res.get("route") if isinstance(route_res.get("route"), dict) else {}
            dep = route_res.get("dep") or route_dict.get("dep")
            arr = route_res.get("arr") or route_dict.get("arr")
            raw_aircraft = str(route_res.get("aircraft") or route_dict.get("aircraft") or "B789")
            aircraft = re.split(r"[,/|]+", raw_aircraft)[0].strip() or "B789"
            matched_flt = route_res.get("flight_number") or args.get("flight_number")
            args = {
                "flight_number": matched_flt,
                "aircraft_type": aircraft,
                "dep_icao": dep,
                "arr_icao": arr,
            }

        # Dynamic dependency resolution for departure/destination weather following route or active dispatch
        if tool_name == "fetch_aviation_weather" and args.get("icao") in (
            "_FROM_PREVIOUS_ARR_",
            "_FROM_PREVIOUS_DEP_",
            "_FROM_ACTIVE_DISPATCH_ARR_",
        ):
            placeholder = args["icao"]
            resolved_icao = None
            upstream_error = None
            want_dep = placeholder == "_FROM_PREVIOUS_DEP_"
            target_label = "出發" if want_dep else "目的地"
            for rec in reversed(records):
                if rec.tool_name == "query_active_dispatch" and isinstance(rec.result, dict):
                    disp = rec.result.get("dispatch")
                    if rec.result.get("has_active_dispatch") is False or not disp:
                        upstream_error = "目前無有效簽派任務，無法解析目的地機場氣象。"
                        break
                    resolved_icao = (
                        (disp.get("departureICAO") or disp.get("originICAO"))
                        if want_dep
                        else (disp.get("arrivalICAO") or disp.get("destinationICAO"))
                    )
                    if resolved_icao:
                        break
                    upstream_error = f"目前簽派資料缺少{target_label}機場代碼，無法查詢即時氣象。"
                    break
                if placeholder == "_FROM_ACTIVE_DISPATCH_ARR_":
                    continue
                if rec.tool_name == "query_flight_route_by_number":
                    if rec.status == "SUCCESS" and isinstance(rec.result, dict):
                        key = "dep" if want_dep else "arr"
                        resolved_icao = rec.result.get(key) or (rec.result.get("route") or {}).get(key)
                        if resolved_icao:
                            break
                    flt_label = rec.args.get("flight_number") or "指定航班"
                    upstream_error = f"前序航班 {flt_label} 查無有效航線資料，無法解析{target_label}機場氣象。"
                    break
                if rec.tool_name == "query_virtual_routes":
                    if isinstance(rec.result, list) and rec.result:
                        key = "dep" if want_dep else "arr"
                        resolved_icao = rec.result[0].get(key)
                        if resolved_icao:
                            break
                    upstream_error = f"前序航線查詢無可用班次，無法解析{target_label}機場氣象。"
                    break

            if not resolved_icao and not upstream_error and placeholder != "_FROM_ACTIVE_DISPATCH_ARR_":
                resolved_icao = (
                    self.memory.working_memory.last_dep_icao if want_dep else self.memory.working_memory.last_arr_icao
                )

            if not resolved_icao:
                err_msg = upstream_error or f"缺少有效的{target_label}機場代碼，無法查詢即時氣象；請提供 4 碼 ICAO 代碼或有效航班編號。"
                err_res = {"success": False, "status": "EMPTY", "error": err_msg}
                self._add_trace_observation(f"⏭ 已略過氣象查詢：{err_msg}", result=err_res)
                return ExecutionRecord(
                    step_id=step.step_id,
                    sub_goal=step.sub_goal,
                    tool_name=tool_name,
                    args=args,
                    status="EMPTY",
                    result=err_res,
                ), None

            args["icao"] = resolved_icao
            if args.get("runway") == "_AUTO_":
                args["runway"] = DEFAULT_RUNWAYS.get(resolved_icao, "16R")

        # Normalize placeholder runway values even when LLM passes them directly without _FROM_PREVIOUS_*
        if tool_name == "fetch_aviation_weather":
            raw_rwy = str(args.get("runway") or "").strip().upper()
            if raw_rwy in ("", "AUTO", "_AUTO_"):
                icao_key = str(args.get("icao") or "").strip().upper()
                args["runway"] = DEFAULT_RUNWAYS.get(icao_key, "16R")

        tool_fn = TOOL_REGISTRY.get(tool_name)
        if not tool_fn:
            return ExecutionRecord(
                step_id=step.step_id,
                sub_goal=step.sub_goal,
                tool_name=tool_name,
                args=args,
                status="ERROR",
                result={"success": False, "error": f"Unknown tool: {tool_name}"},
            ), None

        # Format clean call_repr for trace UI
        arg_parts = [f"{k}={repr(v)}" for k, v in args.items() if v is not None or k in ("aircraft_type", "callsign", "icao", "category", "airline")]
        call_repr = f"{tool_name}({', '.join(arg_parts)})"
        self._add_trace_tool_call(tool_name, call_repr, args=args)

        # Inject user_context only if tool accepts it
        call_kwargs = dict(args)
        try:
            sig_params = inspect.signature(tool_fn).parameters
            if "user_context" in sig_params:
                call_kwargs["user_context"] = user_context
        except Exception:
            pass

        try:
            res = tool_fn(**call_kwargs)
        except Exception as exc:
            res = {"success": False, "status": "ERROR", "error": str(exc)}

        if tool_name in ("generate_dispatch", "generate_simbrief_dispatch") and isinstance(res, dict):
            self._last_ofp_info = res.get("simbrief_data")

        status = self.reflector.classify_result_status(tool_name, res)
        obs_summary = self._summarize_observation(tool_name, args, res, status)
        self._add_trace_observation(obs_summary, result=res)

        # Update WorkingMemory
        self._update_working_memory_from_result(tool_name, args, res)

        rec = ExecutionRecord(
            step_id=step.step_id,
            sub_goal=step.sub_goal,
            tool_name=tool_name,
            args=args,
            status=status,
            result=res,
        )
        step_results_by_id[step.step_id] = res
        return rec, None

    def _summarize_observation(self, tool_name: str, args: Dict[str, Any], res: Any, status: str) -> str:
        if status == "CREWCENTER_OFFLINE":
            return f"⚠️ {tool_name} 連線逾時（CrewCenter 離線）"
        if status == "UNAUTHENTICATED":
            return f"🔒 {tool_name} 需要飛官授權碼驗證"
        if tool_name == "fetch_aviation_weather" and isinstance(res, dict) and res.get("success") is not False:
            return (
                f"{res.get('icao')} 即時氣象取得成功：風向 {res.get('wind_dir')}° / {res.get('wind_speed_kts')} 節，"
                f"跑道 {res.get('runway')} 側風分量 {res.get('crosswind_kts')} 節"
            )
        if tool_name == "query_virtual_routes" and isinstance(res, list):
            if res:
                return f"匹配推薦班次：{res[0].get('flight_number')}（{res[0].get('aircraft')}，航程預估 {res[0].get('flight_time')}，共 {len(res)} 班）"
            return f"航網中查無 {args.get('dep_icao')}->{args.get('arr_icao')} (機型: {args.get('aircraft_type')}) 符合班次"
        if tool_name == "query_flight_route_by_number" and isinstance(res, dict):
            if res.get("status") == "SUCCESS":
                r = res.get("route", {})
                return f"成功查詢到航班航線：{r.get('flight_number')} ({r.get('dep')} -> {r.get('arr')}，機型: {r.get('aircraft')})"
            return f"⚠️ 航網中查無 {args.get('flight_number')} 航線資料"
        if tool_name == "analyze_flight_telemetry" and isinstance(res, dict):
            st_val = res.get("status")
            if st_val in ("INVALID_FILE_TYPE", "INVALID_TELEMETRY_SCHEMA", "INVALID_TELEMETRY_DATA"):
                return f"❌ 檔案辨識失敗 ({st_val})：非有效飛行黑盒子遙測檔案"
            if st_val in ("INSUFFICIENT_DATA", "FILE_NOT_FOUND", "PARSE_ERROR"):
                return f"⚠️ 遙測資料不足或無法讀取 ({st_val})，無法判定合格"
            return f"審查完成！得分 {res.get('score')} 分，違規項 {len(res.get('violations', []))} 件"
        if tool_name == "query_flight_sop_and_regulations" and isinstance(res, dict):
            chunks = res.get("top_chunks", [])
            cnt = res.get("results_count", len(chunks))
            srcs = sorted({c.get("source", "") for c in chunks if c.get("source")})
            return f"知識庫命中 {cnt} 份官方文件 (來源: {', '.join(srcs) if srcs else 'BRVA 規章庫'})"
        if tool_name == "generate_dispatch" and isinstance(res, dict):
            return f"簽派處理完畢 (狀態: {res.get('status')})"
        if isinstance(res, dict):
            return f"{tool_name} 執行完成 (狀態: {res.get('status', 'OK')})"
        return f"{tool_name} 執行完成"

    def _update_working_memory_from_result(self, tool_name: str, args: Dict[str, Any], res: Any) -> None:
        wm = self.memory.working_memory
        wm.record_tool(tool_name)
        if tool_name == "fetch_aviation_weather" and isinstance(res, dict) and res.get("success") is not False:
            wm.update(last_icao=res.get("icao"), last_runway=res.get("runway"))
        elif tool_name == "query_flight_route_by_number" and isinstance(res, dict) and res.get("status") == "SUCCESS":
            r = res.get("route", {})
            wm.update(
                last_flight_number=r.get("flight_number") or res.get("flight_number"),
                last_dep_icao=r.get("dep") or res.get("dep"),
                last_arr_icao=r.get("arr") or res.get("arr"),
                last_aircraft_type=r.get("aircraft") or res.get("aircraft"),
                last_icao=r.get("arr") or res.get("arr"),
            )
        elif tool_name == "query_virtual_routes" and isinstance(res, list) and res:
            wm.update(
                last_flight_number=res[0].get("flight_number"),
                last_dep_icao=args.get("dep_icao") or res[0].get("dep"),
                last_arr_icao=args.get("arr_icao") or res[0].get("arr"),
                last_aircraft_type=res[0].get("aircraft") or args.get("aircraft_type"),
                last_icao=args.get("arr_icao") or res[0].get("arr"),
            )
        elif tool_name == "query_active_dispatch" and isinstance(res, dict) and res.get("has_active_dispatch") and isinstance(res.get("dispatch"), dict):
            d = res["dispatch"]
            wm.update(
                last_flight_number=d.get("flightNumber"),
                last_dep_icao=d.get("departureICAO") or d.get("originICAO"),
                last_arr_icao=d.get("arrivalICAO") or d.get("destinationICAO"),
                last_aircraft_type=d.get("aircraft") or d.get("aircraftType"),
                last_icao=d.get("arrivalICAO") or d.get("destinationICAO"),
            )
        elif tool_name == "analyze_flight_telemetry":
            if isinstance(res, dict) and res.get("data_sufficient"):
                wm.update(last_csv_path=args.get("file_path"))
        elif tool_name == "search_pilot_user" and isinstance(res, dict) and res.get("status") == "SUCCESS":
            wm.update(last_callsign=args.get("keyword"))

    def run(
        self,
        user_input: str,
        user_context: Optional[UserContext] = None,
        verbose: bool = True,
        return_trace: bool = False,
        on_step: Optional[Callable[[Dict[str, Any], List[Dict[str, Any]]], None]] = None
    ) -> Union[str, tuple[str, List[Dict[str, Any]]]]:
        """
        Processes user query.
        When enable_enhancements=True (default), runs the Plan-Execute-Reflect (PER)
        architecture with semantic tool selection, working memory, self-reflection,
        and bounded loop control.
        When enable_enhancements=False, executes the legacy Assignment 2 single-pass
        keyword router for controlled baseline comparisons.
        """
        start_time = time.perf_counter()
        self._reset_trace(verbose=verbose, on_step=on_step)
        self._last_ofp_info = None
        user_text = user_input.strip()
        self._current_user_text = user_text
        self._guardrail_events = []
        self.memory.add_message("user", user_text)

        if not self.enable_enhancements:
            return self._run_legacy_baseline(user_text, user_context, return_trace, start_time)

        # 0. In-Chat Auth & HITL Confirmation
        early_res = self._handle_in_chat_auth_and_hitl(user_text, user_context, return_trace, start_time)
        if early_res is not None:
            return early_res

        # 1. Pure Greetings Check (only in non-two_stage_llm modes; two_stage_llm delegates all languages to LLM)
        greeting_prefixes = ["你好", "您好", "哈囉", "hello", "hi", "早安", "午安", "晚安"]
        if (
            self.routing_mode != "two_stage_llm"
            and any(user_text.lower().startswith(g) or user_text.lower() == g for g in greeting_prefixes)
            and not self.planner._has_distinct_intent_marker(user_text)
        ):
            self._add_trace_thought("民航副駕駛登機報到", "偵測到座艙問候語，提供長榮簽派副駕指引與核心功能快速提示。")
            greeting_resp = (
                "機長您好！我是您的 AI 簽派副駕與考核助理。請問今天需要為您查詢航線、解析目的地天氣，還是審查飛行黑盒子紀錄？\n\n"
                "您可以隨時告訴我具體需求，例如：\n"
                "• 🏆 排行榜：「幫我查飛行時數排行榜」\n"
                "• 📅 行事曆：「查詢近期官方活動與大聯飛」\n"
                "• 🎒 個人道具：「查看我的背包道具庫」\n"
                "• 📡 航跡雷達：「查看即時在空班機」\n"
                "• 🛫 簽派規劃：「我目前在桃園 (RCTP)，預計開 B78X 飛往成田 (RJAA)」"
            )
            return self._finish_run(greeting_resp, return_trace, {"mode": "greeting", "tool_calls": 0, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})

        # 2. Plan Stage: Multi-Task Decomposition & Semantic Tool Selection
        plan = self.planner.build_plan(
            user_text,
            memory=self.memory,
            llm_provider=self.llm,
            routing_mode=self.routing_mode,
        )
        llm_calls = plan.llm_calls_used
        total_prompt_tokens = plan.prompt_tokens
        total_completion_tokens = plan.completion_tokens
        total_llm_latency_ms = plan.llm_latency_ms
        active_provider = getattr(self.llm, "provider_name", "offline") if self.llm else "offline"
        active_model = getattr(self.llm, "model_name", "unknown") if self.llm else "unknown"

        if plan.steps:
            # Emit exactly ONE planning thought before Step 1 tool_call (preserves thought->tool_call->observation order)
            plan_summary = " ➡️ ".join(f"{s.tool_name}" for s in plan.steps[:MAX_PLAN_STEPS])
            self._add_trace_thought(
                "多任務規劃與工具選型 (Plan)",
                f"規劃 {len(plan.steps)} 步驟執行鏈 ({plan.planning_mode})：{plan_summary}"
            )

            records: List[ExecutionRecord] = []
            step_results_by_id: Dict[int, Any] = {}
            executed_sigs: Set[str] = set()
            reflection_retries = 0
            tool_calls_count = 0

            # 3. Execute Stage (with Bounded Loop Control & Step-Level Self-Refine)
            for step in plan.steps[:MAX_PLAN_STEPS]:
                sig = self.reflector.canonical_signature(step.tool_name, step.args)
                if sig in executed_sigs and "_from_step" not in step.args and step.args.get("icao") not in (
                    "_FROM_PREVIOUS_ARR_",
                    "_FROM_PREVIOUS_DEP_",
                    "_FROM_ACTIVE_DISPATCH_ARR_",
                ):
                    continue
                executed_sigs.add(sig)

                rec, abort_msg = self._invoke_tool_step(step, user_context, step_results_by_id, records)
                if abort_msg is not None:
                    return self._finish_run(abort_msg, return_trace, {
                        "mode": "enhanced_per",
                        "provider": active_provider,
                        "model": active_model,
                        "routing_mode": self.routing_mode,
                        "planning_mode": plan.planning_mode,
                        "plan_steps": len(plan.steps),
                        "tool_calls": tool_calls_count,
                        "llm_calls": llm_calls,
                        "prompt_tokens": total_prompt_tokens,
                        "completion_tokens": total_completion_tokens,
                        "llm_latency_ms": round(total_llm_latency_ms, 2),
                        "json_parse_ok": plan.json_parse_ok,
                        "used_fallback": plan.used_fallback,
                        "selected_domains": list(plan.selected_domains),
                        "llm_proposed_tools": list(plan.llm_proposed_tools),
                        "guardrail_events": list(self._guardrail_events),
                        "reflection_retries": reflection_retries,
                        "elapsed_ms": (time.perf_counter() - start_time) * 1000,
                    })

                if rec is not None:
                    tool_calls_count += 1
                    executed_sigs.add(self.reflector.canonical_signature(rec.tool_name, rec.args))

                    # Step-level Parameter Self-Refine (e.g., relax aircraft constraint on empty routes)
                    if reflection_retries < MAX_REFLECTION_RETRIES:
                        refined_step = self.reflector.suggest_step_refinement(rec, executed_sigs)
                        if refined_step is not None:
                            reflection_retries += 1
                            self._add_trace_thought("自我反思與參數修正 (Self-Refine)", refined_step.reason)
                            r_sig = self.reflector.canonical_signature(refined_step.tool_name, refined_step.args)
                            executed_sigs.add(r_sig)
                            refined_rec, _ = self._invoke_tool_step(refined_step, user_context, step_results_by_id, records)
                            if refined_rec is not None:
                                tool_calls_count += 1
                                refined_rec.is_refined = True
                                refined_rec.refinement_note = refined_step.reason
                                rec = refined_rec
                    records.append(rec)

            # 3.5 Observation-driven Cross-Tool LLM Follow-up (when online LLM active & unmapped sub-needs remain)
            if (
                plan.unmapped_clauses
                and len(records) < MAX_PLAN_STEPS
                and self.llm
                and self.llm.is_available()
                and getattr(self.llm, "provider_name", "offline") != "offline"
            ):
                obs_summaries = [self._summarize_observation(r.tool_name, r.args, r.result, r.status) for r in records]
                followup_steps = self.planner.llm_followup_plan(
                    user_text=user_text,
                    unmapped_clauses=plan.unmapped_clauses,
                    executed_summaries=obs_summaries,
                    llm_provider=self.llm,
                    start_step_id=len(records) + 1,
                )
                llm_calls += 1
                for f_step in followup_steps:
                    if len(records) >= MAX_PLAN_STEPS:
                        break
                    f_sig = self.reflector.canonical_signature(f_step.tool_name, f_step.args)
                    if f_sig in executed_sigs:
                        continue
                    executed_sigs.add(f_sig)
                    self._add_trace_thought("跨工具動態接續 (Cross-Tool Follow-up)", f_step.sub_goal)
                    f_rec, _ = self._invoke_tool_step(f_step, user_context, step_results_by_id, records)
                    if f_rec is not None:
                        tool_calls_count += 1
                        records.append(f_rec)

            # 4. Post-Execution Completeness Audit (Self-Reflection)
            repair_steps = self.reflector.audit_completeness(plan, records, executed_sigs, reflection_retries)
            for rep_step in repair_steps:
                if len(records) >= MAX_PLAN_STEPS or reflection_retries >= MAX_REFLECTION_RETRIES:
                    break
                r_sig = self.reflector.canonical_signature(rep_step.tool_name, rep_step.args)
                if r_sig in executed_sigs:
                    continue
                executed_sigs.add(r_sig)
                reflection_retries += 1
                self._add_trace_thought("自我反思補全 (Self-Reflection)", rep_step.reason)
                rep_rec, _ = self._invoke_tool_step(rep_step, user_context, step_results_by_id, records)
                if rep_rec is not None:
                    tool_calls_count += 1
                    rep_rec.is_refined = True
                    rep_rec.refinement_note = rep_step.reason
                    records.append(rep_rec)

            # 5. Manage HITL PendingDispatch state when route + weather planning occurred
            hitl_flight: Optional[Dict[str, Any]] = None
            route_rec = next((r for r in records if r.tool_name == "query_virtual_routes" and isinstance(r.result, list) and r.result), None)
            wx_rec = next((r for r in records if r.tool_name == "fetch_aviation_weather" and isinstance(r.result, dict) and r.result.get("success") is not False), None)
            if plan.requires_hitl_pending and route_rec and wx_rec:
                flt = route_rec.result[0]
                hitl_flight = flt
                self.memory.set_pending(PendingDispatch(
                    flight_number=flt.get("flight_number", "BR184"),
                    dep_icao=route_rec.args.get("dep_icao") or flt.get("dep", "RCTP"),
                    arr_icao=route_rec.args.get("arr_icao") or flt.get("arr", "RJAA"),
                    aircraft_type=flt.get("aircraft") or route_rec.args.get("aircraft_type") or "B78X",
                    recommended_runway=wx_rec.result.get("runway", "16R"),
                    estimated_time=flt.get("flight_time", "2h 40m"),
                    crosswind_kts=float(wx_rec.result.get("crosswind_kts", 0.0)),
                ))
            # Never synthesize fake flight numbers / PendingDispatch when no real route was found.

            def _offline_fmt(sub_goal_name: str, q_text: str) -> str:
                return self._format_crewcenter_offline_response(sub_goal_name, q_text)

            final_resp = self.reflector.synthesize_response(
                plan=plan,
                records=records,
                offline_formatter=_offline_fmt,
                hitl_flight=hitl_flight,
            )
            if len(records) == 1 and records[0].status == "CREWCENTER_OFFLINE" and self.llm and self.llm.is_available() and self.llm.provider_name != "offline":
                llm_calls += 1

            return self._finish_run(final_resp, return_trace, {
                "mode": "enhanced_per",
                "provider": active_provider,
                "model": active_model,
                "routing_mode": self.routing_mode,
                "planning_mode": plan.planning_mode,
                "plan_steps": len(plan.steps),
                "tool_calls": tool_calls_count,
                "llm_calls": llm_calls,
                "prompt_tokens": total_prompt_tokens,
                "completion_tokens": total_completion_tokens,
                "llm_latency_ms": round(total_llm_latency_ms, 2),
                "json_parse_ok": plan.json_parse_ok,
                "used_fallback": plan.used_fallback,
                "selected_domains": list(plan.selected_domains),
                "llm_proposed_tools": list(plan.llm_proposed_tools),
                "guardrail_events": list(self._guardrail_events),
                "reflection_retries": reflection_retries,
                "elapsed_ms": (time.perf_counter() - start_time) * 1000,
            })

        # 6. Context-Aware LLM Fallback (with WorkingMemory + Conversation History)
        if self.llm and self.llm.is_available() and self.llm.provider_name != "offline":
            self._add_trace_thought("LLM 上下文對話推理", f"呼叫大型語言模型 {self.llm.provider_name} ({self.llm.model_name}) 結合近期記憶生成回覆...")
            try:
                wm_summary = self.memory.working_memory.to_context_summary()
                enriched_system = f"{SYSTEM_PROMPT}\n\n【目前座艙工作記憶 (Working Memory)】：{wm_summary}"
                recent_msgs = self.memory.get_recent_messages(limit=6)
                llm_calls += 1
                resp = self.llm.chat(messages=recent_msgs, system_prompt=enriched_system) if recent_msgs else self.llm.generate(prompt=user_text, system_prompt=enriched_system)
                total_prompt_tokens += int(getattr(resp, "prompt_tokens", None) or 0)
                total_completion_tokens += int(getattr(resp, "completion_tokens", None) or 0)
                total_llm_latency_ms += float(getattr(resp, "latency_ms", None) or 0.0)
                if resp and resp.content:
                    if resp.content.startswith("⚠️"):
                        self._add_trace_observation(f"⚠️ LLM 連線異常：{resp.content[:60]}", result={"error": resp.content, "provider": self.llm.provider_name})
                        final_resp = (
                            f"⚠️ 【LLM 連線異常】\n"
                            f"目前無法連線至指定的 AI 模型 ({self.llm.provider_name})：\n"
                            f"{resp.content}\n\n"
                            f"👉 請檢查網路連線或 .env 中的 API KEY 設定。"
                        )
                        return self._finish_run(final_resp, return_trace, {
                            "mode": "llm_error",
                            "provider": active_provider,
                            "model": active_model,
                            "routing_mode": self.routing_mode,
                            "planning_mode": plan.planning_mode,
                            "tool_calls": 0,
                            "llm_calls": llm_calls,
                            "prompt_tokens": total_prompt_tokens,
                            "completion_tokens": total_completion_tokens,
                            "llm_latency_ms": round(total_llm_latency_ms, 2),
                            "json_parse_ok": plan.json_parse_ok,
                            "used_fallback": plan.used_fallback,
                            "guardrail_events": list(self._guardrail_events),
                            "reflection_retries": 0,
                            "elapsed_ms": (time.perf_counter() - start_time) * 1000,
                        })
                    self._add_trace_observation(f"成功自 {self.llm.provider_name} ({self.llm.model_name}) 生成回應", result={"content": resp.content, "model": self.llm.model_name, "provider": self.llm.provider_name, "prompt_tokens": getattr(resp, "prompt_tokens", None), "completion_tokens": getattr(resp, "completion_tokens", None), "latency_ms": getattr(resp, "latency_ms", None)})
                    return self._finish_run(resp.content, return_trace, {
                        "mode": "llm_chat",
                        "provider": active_provider,
                        "model": active_model,
                        "routing_mode": self.routing_mode,
                        "planning_mode": plan.planning_mode,
                        "tool_calls": 0,
                        "llm_calls": llm_calls,
                        "prompt_tokens": total_prompt_tokens,
                        "completion_tokens": total_completion_tokens,
                        "llm_latency_ms": round(total_llm_latency_ms, 2),
                        "json_parse_ok": plan.json_parse_ok,
                        "used_fallback": plan.used_fallback,
                        "selected_domains": list(plan.selected_domains),
                        "llm_proposed_tools": list(plan.llm_proposed_tools),
                        "guardrail_events": list(self._guardrail_events),
                        "reflection_retries": 0,
                        "elapsed_ms": (time.perf_counter() - start_time) * 1000,
                    })
            except Exception as e:
                self._add_trace_observation(f"⚠️ LLM 執行異常：{e}", result={"error": str(e)})
                return self._finish_run(f"⚠️ 【LLM 執行異常】: {e}", return_trace, {"mode": "llm_error", "provider": active_provider, "model": active_model, "routing_mode": self.routing_mode, "tool_calls": 0, "llm_calls": llm_calls, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})

        self._add_trace_thought("離線規則引擎指引", "當前處於離線確定性模式，向機長呈現完整副駕功能提示。")
        final_resp = (
            "報告機長，我是您的 AI 簽派副駕與考核助理。請告訴我您的具體飛行或查詢需求，例如：\n\n"
            "• 🏆 **排行榜查詢**：「幫我查飛行時數排行榜」或「查點數榜」\n"
            "• 📅 **官方行事曆**：「查詢近期活動與行事曆日程」\n"
            "• 🎒 **個人背包道具**：「查看我的背包與道具庫」\n"
            "• 📡 **即時航跡雷達**：「查看即時在空班機」或「查詢特定航班位置」\n"
            "• 🖼️ **影音藝廊精選**：「查看藝廊精選照片」\n"
            "• 📋 **歷史飛行報告**：「查看我的最近飛行紀錄與接地品質」\n"
            "• 🛫 **航網航線簽派**：「我目前在桃園 (RCTP)，預計開 B78X 飛往成田 (RJAA)」\n"
            "• 📑 **指定航班直接簽派**：「幫我直接簽派航班飛往成田」\n"
            "• 🌤️ **機場即時氣象**：「幫我查一下 RCTP 天氣」或「RJAA 16R 天氣」\n"
            "• 📖 **官方規章與 SOP**：「請問雙發客機的發動機啟動順序與滑行速限是多少？」\n"
            "• 📊 **黑盒子飛行遙測審核**：「請幫我審核 sample_flight_fail.csv」"
        )
        return self._finish_run(final_resp, return_trace, {"mode": "offline_guidance", "tool_calls": 0, "llm_calls": 0, "reflection_retries": 0, "elapsed_ms": (time.perf_counter() - start_time) * 1000})

    def _run_legacy_baseline(
        self,
        user_text: str,
        user_context: Optional[UserContext],
        return_trace: bool,
        start_time: float,
    ) -> Union[str, tuple[str, List[Dict[str, Any]]]]:
        """
        Exact Assignment 2 single-pass keyword-matching baseline preserved for
        Before-vs-After controlled ablation experiments.
        """
        early_res = self._handle_in_chat_auth_and_hitl(user_text, user_context, return_trace, start_time)
        if early_res is not None:
            return early_res

        def _done(resp: str, t_calls: int = 1, l_calls: int = 0):
            return self._finish_run(resp, return_trace, {
                "mode": "legacy_baseline",
                "tool_calls": t_calls,
                "llm_calls": l_calls,
                "reflection_retries": 0,
                "elapsed_ms": (time.perf_counter() - start_time) * 1000,
            })

        # 1B. Direct Pilot Profile & Stats Query Check
        profile_keywords = ["查我的點數", "我的點數", "點數餘額", "多少點", "我有幾點", "我的時數", "飛行時數", "我的階級", "個人檔案", "個人資料", "帳號資訊"]
        if any(k in user_text for k in profile_keywords) and not any(lb in user_text for lb in ["榜", "排行", "名次", "leaderboard"]):
            query_type = "summary"
            if any(k in user_text for k in ["點數", "point"]):
                query_type = "points"
            elif any(k in user_text for k in ["時數", "小時", "hour"]):
                query_type = "hours"
            elif any(k in user_text for k in ["階級", "rank"]):
                query_type = "rank"
            elif any(k in user_text for k in ["數據", "統計", "營運", "接地"]):
                query_type = "stats"
            self._add_trace_thought("飛官個人數據檢索", f"識別為飛官個人資料與積分查詢 (查詢類型: {query_type})")
            self._add_trace_tool_call("query_pilot_profile", f"query_pilot_profile(query_type='{query_type}')")
            res = query_pilot_profile(query_type=query_type, user_context=user_context)
            if res.get("status") == "CREWCENTER_OFFLINE":
                self._add_trace_observation("⚠️ 伺服器離線或連線逾時", result=res)
                return _done(self._format_crewcenter_offline_response("飛官個人檔案與數據查詢", user_text, res.get("summary")))
            self._add_trace_observation(f"飛官數據取得完畢", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1B1. Search Pilot
        search_pilot_patterns = ["搜尋", "搜尋某個", "查某個", "找某個", "查飛官", "搜尋飛官", "找飛官", "查使用者", "搜尋使用者", "搜尋呼號", "查呼號", "飛官資料", "飛官檔案", "誰是"]
        has_search_action = any(k in user_text for k in search_pilot_patterns) and any(w in user_text.lower() for w in ["飛官", "使用者", "呼號", "機長", "user", "callsign", "eva", "pilot"])
        direct_callsign_search = bool(re.search(r'(?:搜尋|查詢|找|查)?\s*(?:飛官|機師|使用者|呼號)?\s*(EVA\s*\d+[A-Z]*|EVA[A-Z0-9_\-]+)', user_text, re.IGNORECASE)) and any(w in user_text for w in ["查", "搜尋", "找", "是誰", "檔案", "資料", "callsign", "user"])
        if (has_search_action or direct_callsign_search) and not any(k in user_text for k in ["我的", "查我的", "排行榜", "在空", "雷達", "簽派", "執飛", "開"]):
            kw_match = re.search(r'(?:搜尋|查詢|找|查)?\s*(?:飛官|機師|使用者|帳號|呼號)?\s*[:：]?\s*([a-zA-Z0-9_\-]+)', user_text, re.IGNORECASE)
            search_target = kw_match.group(1).strip() if kw_match else "EVA001"
            self._add_trace_thought("飛官名冊與呼號檢索", f"關鍵字: '{search_target}'")
            self._add_trace_tool_call("search_pilot_user", f"search_pilot_user(keyword='{search_target}')")
            res = search_pilot_user(keyword=search_target, user_context=user_context)
            self._add_trace_observation(f"檢索完畢", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1B2. ATC Status
        atc_status_keywords = ["atc rank", "atc 等級", "atc等級", "航管等級", "管制等級", "管制員等級", "atc 時數", "atc時數", "atc 執勤", "管制執勤", "下一個等級", "下一等級", "下一級", "距離下一個", "距離下一級", "升等進度", "晉升進度", "管制架次", "還差多久", "還差多少"]
        if any(k in user_text.lower() for k in atc_status_keywords) and any(w in user_text.lower() for w in ["atc", "航管", "管制", "rank", "等級"]) and not any(m in user_text.lower() for m in ["mentoring", "受訓", "培訓", "資格", "條件", "申請", "滿足"]):
            self._add_trace_thought("航管員等級與晉升差距評估", "ATC 查詢")
            self._add_trace_tool_call("query_atc_status", "query_atc_status()")
            res = query_atc_status(user_context=user_context)
            self._add_trace_observation("取得航管等級", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1B3. ATC Mentoring
        mentoring_keywords = ["/atc/mentoring", "mentoring", "受訓", "培訓條件", "受訓條件", "培訓資格", "受訓資格", "指導資格", "指導條件", "管制培訓", "航管培訓", "能否受訓", "是否滿足", "申請培訓", "atc 培訓"]
        if any(k in user_text.lower() for k in mentoring_keywords) and any(w in user_text.lower() for w in ["mentoring", "受訓", "培訓", "指導", "條件", "資格", "滿足", "atc"]):
            self._add_trace_thought("ATC Mentoring 受訓資格審查", "審查 5 大條件")
            self._add_trace_tool_call("query_atc_mentoring_eligibility", "query_atc_mentoring_eligibility()")
            res = query_atc_mentoring_eligibility(user_context=user_context)
            self._add_trace_observation("培訓資格審查完畢", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1B4. Live Overview
        live_overview_keywords = ["/live/overview", "live 模式", "live模式", "機隊總覽", "在線機隊", "在線總覽", "live 總覽", "live總覽", "機隊狀態", "機隊規模", "航機分佈", "在空機隊總覽", "機隊概況"]
        if any(k in user_text.lower() for k in live_overview_keywords):
            self._add_trace_thought("LIVE 機隊營運總覽解析", "LIVE 查詢")
            self._add_trace_tool_call("query_live_overview", "query_live_overview()")
            res = query_live_overview(user_context=user_context)
            self._add_trace_observation("取得 LIVE 機隊總覽", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1B5. Codeshares
        codeshare_count_keywords = ["有幾個 codeshare", "有幾個codeshare", "有幾家 codeshare", "有幾家codeshare", "有哪些 codeshare", "有哪些codeshare", "codeshare 夥伴", "codeshare 合作", "聯營夥伴", "聯營合作", "合作夥伴", "星空聯盟夥伴", "codeshare 有哪些"]
        if any(k in user_text.lower() for k in codeshare_count_keywords):
            self._add_trace_thought("聯營合作夥伴總數檢索", "Codeshare 查詢")
            self._add_trace_tool_call("query_codeshare_partners", "query_codeshare_partners()")
            res = query_codeshare_partners(user_context=user_context)
            self._add_trace_observation("取得聯營合作夥伴資料", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        route_recommend_keywords = ["推薦航線", "推薦航班", "推薦班次", "推薦幾條", "推薦個航線", "有什麼航線", "有什麼航班", "某 codeshare", "某codeshare", "codeshare 航線", "codeshare航線", "聯營航線", "聯營航班", "ana 航線", "全日空航線", "星空聯盟航線", "聯合航空航線", "新航航線", "新加坡航空航線", "長程航線", "短程航線", "熱門航線", "推薦想飛", "想飛哪", "不知道飛哪", "rotw", "每週精選", "當週精選", "加倍航線", "雙倍航線"]
        is_route_rec = any(k in user_text.lower() for k in route_recommend_keywords)
        is_specific_flight_query = any(w in user_text for w in ["飛往", "前往", "目的地天氣", "側風風險", "預計開"])
        if is_route_rec and not is_specific_flight_query and not any(d in user_text for d in ["簽派 BR", "簽派BR", "直接簽派"]):
            cat = "rotw" if any(w in user_text.lower() for w in ["rotw", "每週精選", "當週精選", "雙倍", "加倍"]) else ("codeshare" if "codeshare" in user_text.lower() or "聯營" in user_text.lower() else "popular")
            self._add_trace_thought("精選航線與聯營推薦", f"類別: {cat}")
            self._add_trace_tool_call("recommend_routes_and_codeshares", f"recommend_routes_and_codeshares(category={repr(cat)})")
            res = recommend_routes_and_codeshares(category=cat, airline=None, user_context=user_context)
            self._add_trace_observation("成功產出推薦航線", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1C. Store
        if any(k in user_text for k in ["商城", "商店", "商品目錄", "商品列表", "架上有什麼", "有賣什麼", "我想買", "幫我買"]):
            self._add_trace_thought("CrewCenter 飛官商城查詢", "唯讀查詢")
            self._add_trace_tool_call("query_store_catalog", "query_store_catalog()")
            res = query_store_catalog(user_context=user_context)
            self._add_trace_observation("已取得商城清單", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1D. Leaderboard
        if any(k in user_text for k in ["排行榜", "排行", "榮譽榜", "leaderboard", "榜單", "誰飛最多", "名次", "誰最厲害", "排名"]):
            self._add_trace_thought("CrewCenter 榮譽榜查詢", "排行榜")
            self._add_trace_tool_call("query_leaderboard", "query_leaderboard(category='pilot', sort_by='points', days='all')")
            res = query_leaderboard(category="pilot", sort_by="points", days="all", user_context=user_context)
            if res.get("status") == "CREWCENTER_OFFLINE":
                self._add_trace_observation("⚠️ 排行榜資料庫連線逾時", result=res)
                return _done(self._format_crewcenter_offline_response("CrewCenter 排行榜數據查詢", user_text, res.get("summary")))
            self._add_trace_observation("取得榮譽榜資料", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1E. Calendar
        if any(k in user_text.lower() for k in ["行事曆", "官方活動", "大聯飛", "近期活動", "rotw", "每週精選", "日程", "calendar", "活動列表"]):
            self._add_trace_thought("官方活動日程查詢", "行事曆")
            self._add_trace_tool_call("query_calendar_events", "query_calendar_events(limit=5, include_rotw=True)")
            res = query_calendar_events(limit=5, include_rotw=True, user_context=user_context)
            self._add_trace_observation("取得近期活動資料", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1F. Inventory
        if any(k in user_text for k in ["背包", "我的道具", "我有甚麼道具", "我有什麼道具", "道具庫", "持有道具", "我有幾張券", "包機券", "通行證", "大聲公道具", "inventory"]):
            self._add_trace_thought("飛官背包道具查詢", "唯讀查詢")
            self._add_trace_tool_call("query_pilot_inventory", "query_pilot_inventory()")
            res = query_pilot_inventory(user_context=user_context)
            self._add_trace_observation("取得背包道具清單", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1G. Gallery
        if any(k in user_text.lower() for k in ["藝廊", "畫廊", "照片", "精選照片", "截圖", "gallery", "機師照片", "投稿"]):
            self._add_trace_thought("影音藝廊精選查詢", "藝廊")
            self._add_trace_tool_call("query_media_gallery", "query_media_gallery(limit=5)")
            res = query_media_gallery(limit=5, user_context=user_context)
            self._add_trace_observation("取得藝廊作品清單", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1H. Tracker
        tracker_keywords = ["即時航班", "在空班機", "誰在飛", "雷達", "tracker", "即時班機", "航跡", "radar", "飛機位置", "在線飛機", "飛到哪", "即時位置", "線上飛行", "在線飛行", "在線上飛行", "線上班機", "在空飛機", "目前在線", "在線上", "在線上的", "誰在線上", "在空中"]
        if any(k in user_text.lower() for k in tracker_keywords):
            self._add_trace_thought("即時航跡雷達追蹤", "追蹤在空班機")
            self._add_trace_tool_call("query_live_radar_and_tracker", "query_live_radar_and_tracker(callsign=None, icao=None)")
            res = query_live_radar_and_tracker(callsign=None, icao=None, user_context=user_context)
            self._add_trace_observation("取得即時雷達航跡資料", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1I. PIREP & Active Dispatch
        if any(k in user_text.lower() for k in ["飛行紀錄", "飛行報告", "pirep", "歷史飛行", "最近執飛", "上次降落", "接地紀錄", "最近飛了什麼"]):
            self._add_trace_thought("個人飛行紀錄查詢", "PIREP")
            self._add_trace_tool_call("query_pilot_pireps", "query_pilot_pireps(limit=5)")
            res = query_pilot_pireps(limit=5, user_context=user_context)
            self._add_trace_observation("取得近期 PIREP 報告", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        if any(k in user_text for k in ["當前簽派", "目前簽派", "現在簽派", "我的簽派", "有沒有簽派", "放行單狀態"]):
            self._add_trace_thought("當前簽派放行單查詢", "Active Dispatch")
            self._add_trace_tool_call("query_active_dispatch", "query_active_dispatch()")
            res = query_active_dispatch(user_context=user_context)
            self._add_trace_observation("取得放行單狀態", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1J. Direct Flight Dispatch
        flt_match = re.search(r'(?:幫我|直接|請|立即|想|想要|預計|打算|計畫)?(?:簽派|派飛|dispatch|執飛|開|飛)?\s*(?:航班)?\s*(BR\s*\d+|EVA\s*\d+|\b\d{1,4}\b)', user_text, re.IGNORECASE)
        has_flight_intent = any(w in user_text for w in ["簽派", "派飛", "dispatch", "執飛", "開", "飛", "飛往"]) or any(w in user_text for w in ["想", "想要", "幫我", "直接", "安排"])
        if flt_match and has_flight_intent and not any(q in user_text for q in ["推薦", "檢查", "有哪些", "飛哪裡", "在哪", "是什麼", "資訊"]):
            matched_flt = flt_match.group(1).replace(" ", "").upper()
            if not matched_flt.startswith("BR") and not matched_flt.startswith("EVA"):
                matched_flt = f"BR{matched_flt}"
            self._add_trace_thought("航班航網檢索", f"查詢 {matched_flt}")
            self._add_trace_tool_call("query_flight_route_by_number", f"query_flight_route_by_number(flight_number='{matched_flt}')")
            route_res = query_flight_route_by_number(matched_flt, user_context=user_context)
            if not route_res or route_res.get("status") != "SUCCESS":
                self._add_trace_observation(f"⚠️ 查無 {matched_flt}", result=route_res)
                return _done(f"長官，在長榮航網資料庫中查無航班編號 **{matched_flt}**。", t_calls=1)
            route_dict = route_res.get("route") if isinstance(route_res.get("route"), dict) else {}
            dep = route_res.get("dep") or route_dict.get("dep")
            arr = route_res.get("arr") or route_dict.get("arr")
            aircraft = route_res.get("aircraft") or route_dict.get("aircraft") or "B789"
            matched_flt = route_res.get("flight_number") or matched_flt
            self._add_trace_observation(f"成功查詢到航班航線：{matched_flt}", result=route_res)
            self._add_trace_tool_call("generate_dispatch", f"generate_dispatch(flight_number='{matched_flt}', aircraft_type='{aircraft}', dep_icao='{dep}', arr_icao='{arr}')")
            ofp_result = generate_dispatch(flight_number=matched_flt, aircraft_type=aircraft, dep_icao=dep, arr_icao=arr, user_context=user_context)
            self._last_ofp_info = ofp_result.get("simbrief_data")
            self._add_trace_observation("簽派處理完畢", result=ofp_result)
            return _done(ofp_result.get("summary") or ofp_result.get("summary_text", ""), t_calls=2)

        # 1L. Query Flight Route Info
        flt_query_match = re.search(r'(?:查詢|查|找|看|請問)?\s*(?:航班|航線)?\s*(BR\s*\d+|EVA\s*\d+|\b\d{3,4}\b)\s*(?:是|飛|的航線|航線|飛哪裡|飛去哪|在哪|是什麼|資訊|資料)?', user_text, re.IGNORECASE)
        if flt_query_match and not any(d in user_text for d in ["簽派", "派飛", "dispatch", "執飛"]) and any(q in user_text for q in ["查詢", "查", "航線", "飛哪", "航班", "資訊", "資料", "是飛", "哪裡", "在哪", "起訖"]):
            raw_flt = flt_query_match.group(1).replace(" ", "").upper()
            if not raw_flt.startswith("BR") and not raw_flt.startswith("EVA"):
                raw_flt = f"BR{raw_flt}"
            self._add_trace_thought("查詢航班航線資訊", raw_flt)
            self._add_trace_tool_call("query_flight_route_by_number", f"query_flight_route_by_number(flight_number='{raw_flt}')")
            res = query_flight_route_by_number(flight_number=raw_flt, user_context=user_context)
            self._add_trace_observation("查詢完畢", result=res)
            return _done(res.get("summary") or res.get("summary_text", ""))

        # 1K. Greetings
        if any(user_text.lower().startswith(g) or user_text.lower() == g for g in ["你好", "您好", "哈囉", "hello", "hi", "早安", "午安", "晚安"]) and not any(k in user_text for k in ["手冊", "規章", "查", "簽派", "天氣", "sop"]):
            self._add_trace_thought("民航副駕駛登機報到", "問候語")
            return _done("機長您好！我是您的 AI 簽派副駕與考核助理。", t_calls=0)

        # 2. Telemetry Audit
        if ".csv" in user_text.lower() or "黑盒子" in user_text or "審查" in user_text or "評分" in user_text:
            csv_target = "sample_flight_fail.csv" if "fail" in user_text.lower() else "sample_flight_pass.csv"
            for token in user_text.split():
                if token.lower().endswith(".csv"):
                    csv_target = token
            self._add_trace_thought("黑盒子時序遙測稽核", csv_target)
            self._add_trace_tool_call("analyze_flight_telemetry", f"analyze_flight_telemetry(file_path='{csv_target}')")
            telemetry_res = analyze_flight_telemetry(csv_target)
            self._add_trace_observation("審查完成", result=telemetry_res)
            return _done(f"報告教官/機師，黑盒子飛行紀錄 ({csv_target}) 審查完畢：\n\n{telemetry_res['summary']}")

        # 3. RAG Knowledge Base Query
        rag_keywords = ["sop", "手冊", "規定", "規章", "條款", "規範", "準則", "啟動順序", "發動機啟動", "引擎啟動", "start sequence", "速限", "滑行速限", "taxi speed", "考核", "實作", "檢定", "一票否決", "扣分", "exam", "checkride", "機隊", "預約", "墜機", "通報", "事故", "wait landing", "冷卻期", "通聯", "呼號"]
        if any(k in user_text.lower() for k in rag_keywords):
            self._add_trace_thought("官方規章知識庫檢索 (RAG)", user_text)
            self._add_trace_tool_call("query_flight_sop_and_regulations", f"query_flight_sop_and_regulations(query='{user_text}')")
            rag_res = query_flight_sop_and_regulations(user_text)
            self._add_trace_observation("知識庫命中", result=rag_res)
            return _done(self.reflector.format_rag_block(rag_res, include_greeting=True))

        # 4. Pure Weather
        is_weather_only = any(w in user_text for w in ["天氣", "metar", "風向", "側風", "天氣報告"])
        is_route_planning = any(r in user_text for r in ["開", "飛往", "執飛", "航線", "推薦", "預計", "前往", "簽派"])
        if is_weather_only and not is_route_planning:
            icao_match = re.search(r'\b([A-Z]{4})\b', user_text.upper())
            target_icao = icao_match.group(1) if icao_match else "RCTP"
            rwy_match = re.search(r'(\d{2}[LRC]?)\s*跑道|跑道\s*(\d{2}[LRC]?)', user_text, re.IGNORECASE)
            target_rwy = (rwy_match.group(1) or rwy_match.group(2)).upper() if rwy_match else "05L"
            self._add_trace_thought("機場氣象與跑道分量解析", f"{target_icao} {target_rwy}")
            self._add_trace_tool_call("fetch_aviation_weather", f"fetch_aviation_weather(icao='{target_icao}', runway='{target_rwy}')")
            weather = fetch_aviation_weather(target_icao, target_rwy)
            self._add_trace_observation("氣象取得成功", result=weather)
            return _done(self.reflector.format_weather_block(weather, include_greeting=True))

        # 5. Route Planning & Weather Analysis Chain (legacy hardcoded 6 airports)
        if any(w in user_text for w in ["飛往", "成田", "桃園", "香港", "羽田", "關西", "新加坡", "洛杉磯", "RCTP", "RJAA", "VHHH", "RJBB", "WSSS", "KLAX", "簽派"]):
            city_to_icao = {"桃園": "RCTP", "台北": "RCTP", "成田": "RJAA", "東京": "RJAA", "關西": "RJBB", "大阪": "RJBB", "羽田": "RJTT", "香港": "VHHH", "新加坡": "WSSS", "洛杉磯": "KLAX", "舊金山": "KSFO"}
            dep, arr = "RCTP", "RJAA"
            for city, icao_code in city_to_icao.items():
                if f"在{city}" in user_text or f"從{city}" in user_text or f"由{city}" in user_text or f"{city}出發" in user_text:
                    dep = icao_code
                elif f"飛往{city}" in user_text or f"前往{city}" in user_text or f"到{city}" in user_text:
                    arr = icao_code
            icaos_found = re.findall(r'\b([A-Z]{4})\b', user_text.upper())
            if len(icaos_found) >= 2:
                dep, arr = icaos_found[0], icaos_found[1]
            elif len(icaos_found) == 1:
                arr = icaos_found[0]
            ac_match = re.search(r'\b(B78X|B789|B77W|A321|A333|777|787|321|78X)\b', user_text, re.IGNORECASE)
            aircraft = "B78X"
            if ac_match:
                raw_ac = ac_match.group(1).upper()
                aircraft = "B77W" if ("777" in raw_ac or "77W" in raw_ac) else ("A321" if "321" in raw_ac else ("B78X" if "78" in raw_ac else raw_ac))
            target_rwy = DEFAULT_RUNWAYS.get(arr, "16R")
            self._add_trace_thought("簽派多步驟工具鏈規劃", f"{dep}->{arr}")
            self._add_trace_tool_call("query_virtual_routes", f"query_virtual_routes(dep_icao='{dep}', arr_icao='{arr}', aircraft_type='{aircraft}')")
            routes = query_virtual_routes(dep, arr, aircraft)
            flight = routes[0] if routes else {"flight_number": f"BR{dep[2:]}{arr[2:]}", "aircraft": aircraft, "flight_time": "2h 40m"}
            self._add_trace_observation("匹配班次", result=routes)
            self._add_trace_tool_call("fetch_aviation_weather", f"fetch_aviation_weather(icao='{arr}', runway='{target_rwy}')")
            weather = fetch_aviation_weather(arr, target_rwy)
            self._add_trace_observation("取得 METAR", result=weather)
            self.memory.set_pending(PendingDispatch(flight_number=flight['flight_number'], dep_icao=dep, arr_icao=arr, aircraft_type=aircraft, recommended_runway=target_rwy, estimated_time=flight['flight_time'], crosswind_kts=weather['crosswind_kts']))
            return _done(f"報告機長，推薦 {flight['flight_number']}（{dep}->{arr}），目的地側風 {weather['crosswind_kts']} 節。\n\n👉 如果沒有其他要修改的是否直接為您簽派 {flight['flight_number']}？", t_calls=2)

        # 6. Fallback
        if self.llm and self.llm.is_available() and self.llm.provider_name != "offline":
            resp = self.llm.generate(prompt=user_text, system_prompt=SYSTEM_PROMPT)
            if resp and resp.content:
                return _done(resp.content, t_calls=0, l_calls=1)

        return _done("報告機長，我是您的 AI 簽派副駕與考核助理。請告訴我您的具體飛行或查詢需求。", t_calls=0, l_calls=0)


# Backward-compatible alias for existing tests and scripts
AeroAgent = BRVAAgent
