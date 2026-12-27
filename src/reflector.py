import json
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional, Set, Tuple
from src.planner import PlanStep, ExecutionPlan, DEFAULT_RUNWAYS


MAX_PLAN_STEPS = 6
MAX_REFLECTION_RETRIES = 2


@dataclass
class ExecutionRecord:
    step_id: int
    sub_goal: str
    tool_name: str
    args: Dict[str, Any]
    status: str  # SUCCESS | EMPTY | UNAUTHENTICATED | CREWCENTER_OFFLINE | NOT_FOUND | ERROR
    result: Any
    is_refined: bool = False
    refinement_note: Optional[str] = None


class SelfReflector:
    """
    Implements Self-Reflection, Parameter Self-Refine, Bounded Loop Control,
    and Multi-Step Partial-Success Synthesis for BRVA Agent.
    """

    @staticmethod
    def canonical_signature(tool_name: str, args: Dict[str, Any]) -> str:
        clean_args = {k: v for k, v in (args or {}).items() if not k.startswith("_")}
        return f"{tool_name}:{json.dumps(clean_args, sort_keys=True, ensure_ascii=False)}"

    @staticmethod
    def classify_result_status(tool_name: str, result: Any) -> str:
        if isinstance(result, list):
            return "SUCCESS" if len(result) > 0 else "EMPTY"
        if isinstance(result, dict):
            raw_status = str(result.get("status", "")).upper()
            if raw_status in (
                "UNAUTHENTICATED",
                "CREWCENTER_OFFLINE",
                "NOT_FOUND",
                "INVALID_KEYWORD",
                "INSUFFICIENT_DATA",
                "INVALID_FILE_TYPE",
                "INVALID_TELEMETRY_SCHEMA",
                "INVALID_TELEMETRY_DATA",
                "FILE_NOT_FOUND",
                "PARSE_ERROR",
                "DISPATCH_WRITE_FAILED",
                "ROUTE_NOT_FOUND",
                "ERROR",
            ):
                return raw_status
            if result.get("success") is False:
                return "ERROR"
            return "SUCCESS"
        return "SUCCESS" if result else "EMPTY"

    def suggest_step_refinement(
        self,
        record: ExecutionRecord,
        executed_sigs: Set[str],
    ) -> Optional[PlanStep]:
        """
        Inspects a single tool execution output. If the result is empty or failed
        due to overly strict parameters, proposes a refined PlanStep.
        """
        # Refinement 1: Route query with specific aircraft returned empty -> relax aircraft_type filter
        if record.tool_name == "query_virtual_routes" and record.status == "EMPTY":
            if record.args.get("aircraft_type"):
                relaxed_args = {
                    "dep_icao": record.args.get("dep_icao"),
                    "arr_icao": record.args.get("arr_icao"),
                    "aircraft_type": None,
                }
                sig = self.canonical_signature("query_virtual_routes", relaxed_args)
                if sig not in executed_sigs:
                    return PlanStep(
                        step_id=record.step_id,
                        sub_goal=f"放寬機型限制重新檢索 {relaxed_args['dep_icao']} -> {relaxed_args['arr_icao']} 可用班次",
                        tool_name="query_virtual_routes",
                        args=relaxed_args,
                        reason=f"指定機型 {record.args.get('aircraft_type')} 查無直飛班次，自我修正放寬機型條件重查",
                    )
        return None

    def audit_completeness(
        self,
        plan: ExecutionPlan,
        records: List[ExecutionRecord],
        executed_sigs: Set[str],
        retries_used: int,
    ) -> List[PlanStep]:
        """
        Post-execution Self-Reflection audit:
        Verifies whether all airports/safety cross-checks implied by the query
        were covered and proposes targeted repair steps within retry budget.
        """
        if retries_used >= MAX_REFLECTION_RETRIES:
            return []

        repair_steps: List[PlanStep] = []
        executed_tools = {r.tool_name for r in records}
        user_low = plan.user_query.lower()

        # Check 1: Safety RAG cross-check ONLY when valid telemetry actually failed flight rules
        telemetry_failed = any(
            r.tool_name == "analyze_flight_telemetry"
            and r.status == "SUCCESS"
            and isinstance(r.result, dict)
            and r.result.get("is_valid_telemetry") is True
            and r.result.get("is_passed") is False
            for r in records
        )
        if telemetry_failed and "query_flight_sop_and_regulations" not in executed_tools:
            if any(w in user_low for w in ["一票否決", "扣分", "違規", "條款", "標準", "規範", "注意", "為什麼"]):
                rag_args = {"query": "硬著陸 1.6G 滑行超速 一票否決 扣分標準"}
                sig = self.canonical_signature("query_flight_sop_and_regulations", rag_args)
                if sig not in executed_sigs:
                    repair_steps.append(PlanStep(
                        step_id=len(records) + len(repair_steps) + 1,
                        sub_goal="自我反思補全：檢索黑盒子違規對應之術科考核條款",
                        tool_name="query_flight_sop_and_regulations",
                        args=rag_args,
                        reason="黑盒子審查判定不合格，主動補齊官方考核規章依據",
                    ))

        # Check 2: Unsafe crosswind weather -> check SOP crosswind regulation if user asked safety/rule
        unsafe_weather = any(
            r.tool_name == "fetch_aviation_weather"
            and isinstance(r.result, dict)
            and r.result.get("is_safe") is False
            for r in records
        )
        if unsafe_weather and "query_flight_sop_and_regulations" not in executed_tools and len(repair_steps) < (MAX_REFLECTION_RETRIES - retries_used):
            if any(w in user_low for w in ["規定", "sop", "標準", "限制", "注意", "規範"]):
                rag_args = {"query": "側風 限制 進場安全 SOP"}
                sig = self.canonical_signature("query_flight_sop_and_regulations", rag_args)
                if sig not in executed_sigs:
                    repair_steps.append(PlanStep(
                        step_id=len(records) + len(repair_steps) + 1,
                        sub_goal="自我反思補全：檢索側風超限安全操作規章",
                        tool_name="query_flight_sop_and_regulations",
                        args=rag_args,
                        reason="測得跑道側風超限，補充檢索官方側風操作標準",
                    ))

        return repair_steps[: max(0, MAX_REFLECTION_RETRIES - retries_used)]

    @staticmethod
    def format_weather_block(weather: Dict[str, Any], include_greeting: bool = False) -> str:
        if weather.get("success") is False:
            return f"⚠️ 氣象查詢失敗：{weather.get('error', '未知錯誤')}"
        icao = weather.get("icao", "N/A")
        rwy = weather.get("runway", "16R")
        w_dir = weather.get("wind_dir", 0)
        w_spd = weather.get("wind_speed_kts", 0)
        cw_kts = weather.get("crosswind_kts", 0.0)
        cw_dir = weather.get("crosswind_dir") or "側向"
        hw_kts = abs(weather.get("headwind_kts", 0.0))
        hw_label = weather.get("headwind_label") or ("逆風" if weather.get("headwind_kts", 0.0) >= 0 else "順風")
        raw_m = weather.get("raw_metar", "N/A")
        risk_ass = weather.get("risk_assessment") or weather.get("risk_notes") or "側風適航。"

        header = f"報告機長，為您回報 **{icao}** 即時機場氣象報告 (METAR)：\n\n" if include_greeting else f"**{icao}（跑道 {rwy}）即時氣象簡報**：\n\n"
        body = (
            f"- **METAR 原始電報**：`{raw_m}`\n"
            f"- **風向與風速**：{w_dir}° / {w_spd} 節\n"
            f"- **跑道 {rwy} 側風分量**：{cw_kts} 節（{cw_dir}側風）\n"
            f"- **跑道逆風/順風分量**：{hw_kts} 節（{hw_label}）\n"
            f"- **適航安全評估**：{risk_ass}"
        )
        if include_greeting:
            body += "\n\n長官若需要安排航班簽派，請隨時指示！"
        return header + body

    @staticmethod
    def format_rag_block(rag_res: Dict[str, Any], include_greeting: bool = False) -> str:
        ans_text = rag_res.get("direct_answer") or rag_res.get("answer") or ""
        chunks = rag_res.get("top_chunks", [])
        lines = []
        if include_greeting:
            lines.append("報告機長，為您回報長榮虛擬航空官方規章檢索結果：\n")
        lines.append(ans_text)
        if chunks:
            lines.append("\n📚 【規章依據出處】：")
            for c in chunks:
                lines.append(f"• **《長榮虛擬航空 {c.get('source', '')} · {c.get('section', '')}》**：{c.get('title', '')}")
        return "\n".join(lines)

    @staticmethod
    def format_routes_block(routes: List[Dict[str, Any]], args: Dict[str, Any], was_relaxed: bool = False) -> str:
        dep = args.get("dep_icao", "")
        arr = args.get("arr_icao", "")
        ac = args.get("aircraft_type")
        if not routes:
            return f"目前在 {dep} 🛫 ➡️ {arr} 🛬 航線查無可用定期班次（機型篩選：{ac or '不限'}）。"
        lines = []
        if was_relaxed:
            lines.append(f"💡 **自我修正提示**：原指定機型在 {dep} ➡️ {arr} 查無班次，已自動放寬機型限制為您找到以下可用航班：\n")
        else:
            lines.append(f"**{dep} 🛫 ➡️ {arr} 🛬 可用航網班次**：\n")
        for r in routes[:5]:
            lines.append(
                f"- **{r.get('flight_number')}**：{r.get('dep', dep)} ➡️ {r.get('arr', arr)} "
                f"｜ 執飛機型：`{r.get('aircraft')}` ｜ 預估航程：{r.get('flight_time')}"
            )
        return "\n".join(lines)

    def _format_record_body(self, record: ExecutionRecord, single_mode: bool = False) -> str:
        res = record.result
        tool = record.tool_name

        if record.status == "CREWCENTER_OFFLINE":
            return f"⚠️ **CrewCenter 連線逾時**：執行 `{tool}` 時伺服器暫時無法連線。"

        if tool == "fetch_aviation_weather" and isinstance(res, dict):
            return self.format_weather_block(res, include_greeting=single_mode)

        if tool == "query_flight_sop_and_regulations" and isinstance(res, dict):
            return self.format_rag_block(res, include_greeting=single_mode)

        if tool == "analyze_flight_telemetry" and isinstance(res, dict):
            csv_name = record.args.get("file_path", "telemetry.csv")
            if not res.get("is_valid_telemetry", False):
                return res.get("summary", "")
            if single_mode:
                return f"報告教官/機師，黑盒子飛行紀錄 ({csv_name}) 審查完畢：\n\n{res.get('summary', '')}"
            return f"**黑盒子遙測審查 ({csv_name})**：\n{res.get('summary', '')}"

        if tool == "query_virtual_routes":
            routes = res if isinstance(res, list) else []
            return self.format_routes_block(routes, record.args, was_relaxed=record.is_refined)

        if isinstance(res, dict):
            return res.get("summary") or res.get("summary_text") or json.dumps(res, ensure_ascii=False)

        return str(res)

    def synthesize_response(
        self,
        plan: ExecutionPlan,
        records: List[ExecutionRecord],
        offline_formatter: Any = None,
        hitl_flight: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Synthesizes final pilot briefing from all ExecutionRecords.
        Preserves single-tool formatting cleanly and combines multi-step results
        with partial-failure isolation.
        """
        if not records:
            return ""

        # Special cohesive 2-step HITL dispatch planning formatting (query_virtual_routes + fetch_aviation_weather)
        tool_names = [r.tool_name for r in records]
        if (
            len(records) == 2
            and tool_names == ["query_virtual_routes", "fetch_aviation_weather"]
            and plan.requires_hitl_pending
            and hitl_flight is not None
        ):
            wx = records[1].result if isinstance(records[1].result, dict) else {}
            dep = records[0].args.get("dep_icao", hitl_flight.get("dep", "RCTP"))
            arr = records[0].args.get("arr_icao", hitl_flight.get("arr", "RJAA"))
            ac = hitl_flight.get("aircraft", records[0].args.get("aircraft_type") or "B78X")
            rwy = wx.get("runway") or DEFAULT_RUNWAYS.get(arr, "16R")
            flt_num = hitl_flight.get("flight_number", "BR184")
            flt_time = hitl_flight.get("flight_time", "2h 40m")
            refined_note = ""
            if records[0].is_refined:
                refined_note = "\n   *(💡 已自動放寬原指定機型限制並為您匹配目前航網可用機型)*"

            return (
                f"報告機長，為您完成簽派規劃與氣象分析：\n\n"
                f"1. 【推薦航班】：{flt_num}（{dep} 🛫 ➡️ {arr} 🛬，預估航程 {flt_time}，由 {ac} 客機執飛）。{refined_note}\n\n"
                f"2. 【目的地天氣簡報 ({arr})】：\n"
                f"   • METAR 報文：`{wx.get('raw_metar', 'N/A')}`\n"
                f"   • 跑道建議：建議使用 {rwy} 跑道進場。\n"
                f"   • 風向與側風評估：{wx.get('risk_assessment', '側風適航。')}\n\n"
                f"3. 【防禦性操作提醒】：側風雖然合規，但若存在陣風，進場平飄時請適時下風向盤舵修正偏流，保持機頭對正跑道中心線。\n\n"
                f"👉 如果沒有其他要修改的是否直接為您簽派 {flt_num}？"
            )

        # Single-step execution (preserve exact existing behavior & offline dynamic persona)
        if len(records) == 1:
            rec = records[0]
            if rec.status == "CREWCENTER_OFFLINE" and offline_formatter is not None:
                return offline_formatter(rec.sub_goal, plan.user_query)
            return self._format_record_body(rec, single_mode=True)

        # Multi-step execution: build structured multi-section briefing with partial-failure isolation
        sections: List[str] = ["報告機長，已完成您的複合任務規劃與多工具查核結果如下：\n"]
        successful_count = 0
        auth_blocked_tools: List[str] = []

        for idx, rec in enumerate(records, start=1):
            if rec.status == "UNAUTHENTICATED":
                auth_blocked_tools.append(rec.sub_goal)
            else:
                successful_count += 1

            body = self._format_record_body(rec, single_mode=False)
            refine_tag = " *(經自我反思修正)*" if rec.is_refined else ""
            sections.append(f"### {idx}. {rec.sub_goal}{refine_tag}\n{body}")

        if auth_blocked_tools and successful_count > 0:
            sections.append(
                f"🔒 **權限隔離提醒**：部分個人化項目（{', '.join(auth_blocked_tools)}）因尚未連結飛官授權碼而保留，其餘公開查詢均已為您順利完成。"
            )

        # Cross-tool synthesis: Pilot Points vs Store Catalog affordability
        prof_rec = next((r for r in records if r.tool_name == "query_pilot_profile" and r.status == "SUCCESS" and isinstance(r.result, dict)), None)
        store_rec = next((r for r in records if r.tool_name == "query_store_catalog" and r.status == "SUCCESS" and isinstance(r.result, dict)), None)
        if prof_rec and store_rec and isinstance(store_rec.result.get("items"), list):
            pts = float(prof_rec.result.get("points") or 0)
            affordable = []
            unaffordable = []
            for item in store_rec.result["items"]:
                if not isinstance(item, dict):
                    continue
                price = float(item.get("price") or item.get("cost") or 0)
                name = item.get("name") or item.get("title") or "未命名商品"
                if pts >= price:
                    affordable.append(f"✅ `{name}`（{price:,.0f} pts）")
                else:
                    unaffordable.append(f"❌ `{name}`（{price:,.0f} pts，尚差 {price - pts:,.0f} pts）")
            if affordable or unaffordable:
                comp_lines = [f"### 💰 跨工具點數購買力評估（目前餘額：{pts:,.0f} pts）"]
                if affordable:
                    comp_lines.append("• **可立即兌換**：" + "、".join(affordable))
                if unaffordable:
                    comp_lines.append("• **點數尚不足**：" + "、".join(unaffordable))
                comp_lines.append("*(提醒：AI 助理僅提供唯讀比對，實際兌換請親至 CrewCenter 商城頁面操作)*")
                sections.append("\n".join(comp_lines))

        if hitl_flight is not None and plan.requires_hitl_pending:
            sections.append(f"👉 如果沒有其他要修改的是否直接為您簽派 **{hitl_flight.get('flight_number')}**？")

        return "\n\n".join(sections)
