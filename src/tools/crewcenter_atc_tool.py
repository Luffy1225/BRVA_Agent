from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field
from src.client import backend_client
from src.context import UserContext

class AtcStatusInput(BaseModel):
    pass

class AtcMentoringInput(BaseModel):
    pass

def query_atc_status(user_context: Optional[UserContext] = None) -> Dict[str, Any]:
    """
    Queries the pilot's ATC controller rank, accumulated duty hours/operations,
    next rank targets, progress percentage, and exact remaining requirements.
    """
    token = user_context.delegation_token if (user_context and user_context.is_authenticated) else None
    if not token:
        unauth_msg = (
            "⚠️ 長官，檢測到您目前尚未在側邊欄登入 CrewCenter 連結飛官帳號！\n"
            "請先在左側邊欄【飛官帳號連結】貼入有效的授權碼，我才能為您查詢真實的 ATC 航管等級與執勤進度。"
        )
        return {
            "status": "UNAUTHENTICATED",
            "summary": unauth_msg,
            "summary_text": unauth_msg,
        }

    # Fetch live ATC stats (strict live backend; no fake mock fallback)
    backend_res = backend_client.get("/api/atc/stats", user_token=token)

    if isinstance(backend_res, dict) and backend_res.get("_status_code") in (401, 403):
        unauth_msg = "⚠️ 長官，您的授權碼無效、已過期或權限不足，無法存取 CrewCenter ATC 統計資料 (`/api/atc/stats`)，請重新連結帳號。"
        return {
            "status": "UNAUTHENTICATED",
            "summary": unauth_msg,
            "summary_text": unauth_msg,
        }

    if not backend_res or not isinstance(backend_res, dict) or not backend_res.get("success"):
        offline_msg = "⚠️ 報告長官，目前無法連線至 CrewCenter 航管統計 API (`/api/atc/stats`)，系統不會以假資料替代，請稍後重試。"
        return {
            "status": "CREWCENTER_OFFLINE",
            "summary": offline_msg,
            "summary_text": offline_msg,
        }

    data = backend_res.get("data") or {}
    curr_rank_obj = data.get("currentRank") or {}
    next_rank_obj = data.get("nextRank") or {}

    curr_name = curr_rank_obj.get("name") or "見習航管員"
    curr_level = curr_rank_obj.get("level") or 1
    total_mins = data.get("totalAtcDutyMinutes") or 0
    duty_hours = round(total_mins / 60, 1)
    ops = data.get("atcOperations") or 0
    t_mins = data.get("towerAtcMinutes") or 0
    g_mins = data.get("groundAtcMinutes") or 0
    r_mins = data.get("radarAtcMinutes") or 0
    raw_progress = data.get("progress") or 0.0
    progress_pct = round(raw_progress * 100, 1)

    next_name = next_rank_obj.get("name")
    next_level = next_rank_obj.get("level")

    if next_rank_obj:
        req_duty = next_rank_obj.get("minDutyHours") or 0.0
        req_ops = next_rank_obj.get("minOperations") or 0
        req_tower = next_rank_obj.get("minTowerHours") or 0.0
        req_radar = next_rank_obj.get("minRadarHours") or 0.0

        duty_gap = max(0.0, req_duty - duty_hours)
        ops_gap = max(0, req_ops - ops)
        tower_ground_hrs = (t_mins + g_mins) / 60.0
        tower_gap = max(0.0, req_tower - tower_ground_hrs)

        progress_bar = f"[{'█' * int(progress_pct // 10)}{'░' * (10 - int(progress_pct // 10))}]"

        summary_text = (
            f"🎧 **長榮航管中心 · 航管員等級與晉升進度**\n\n"
            f"• **當前航管等級**：`{curr_name}` (Level {curr_level})\n"
            f"• **累計管制執勤**：`{duty_hours:.1f}` 小時 (塔台: {round(t_mins/60,1)}h ｜ 地面: {round(g_mins/60,1)}h ｜ 雷達: {round(r_mins/60,1)}h)\n"
            f"• **累計管制架次**：`{ops:,}` 架次\n"
            f"• **目標晉升等級**：🎯 `{next_name}` (Level {next_level})\n"
            f"• **晉升達成進度**：`{progress_pct:.1f}%` {progress_bar}\n\n"
            f"📊 **距離下一個等級門檻差距**：\n"
            f"• ⏱️ 還需總執勤：`{duty_gap:.1f}` 小時 (目前 {duty_hours:.1f}h / 門檻 {req_duty:.1f}h)\n"
            f"• 📡 還需管制架次：`{ops_gap:,}` 架次 (目前 {ops:,} 架 / 門檻 {req_ops:,} 架)\n"
        )
        if req_tower > 0:
            summary_text += f"• 🗼 還需塔台/地面時數：`{tower_gap:.1f}` 小時 (目前 {tower_ground_hrs:.1f}h / 門檻 {req_tower:.1f}h)\n"
    else:
        duty_gap = 0.0
        ops_gap = 0
        summary_text = (
            f"🎧 **長榮航管中心 · 航管員等級與執勤榮譽**\n\n"
            f"• **當前航管等級**：`{curr_name}` (最高權限等級 · Level {curr_level})\n"
            f"• **累計管制執勤**：`{duty_hours:.1f}` 小時\n"
            f"• **累計管制架次**：`{ops:,}` 架次\n"
            f"• **狀態**：🏆 您已榮獲頂級管制官資格，感謝長官為航網飛安保駕護航！"
        )

    return {
        "status": "SUCCESS",
        "current_rank": curr_name,
        "current_level": curr_level,
        "next_rank": next_name,
        "next_level": next_level,
        "duty_hours": duty_hours,
        "operations": ops,
        "progress_percent": progress_pct,
        "duty_hours_remaining": duty_gap,
        "operations_remaining": ops_gap,
        "summary": summary_text,
        "summary_text": summary_text
    }

def query_atc_mentoring_eligibility(user_context: Optional[UserContext] = None) -> Dict[str, Any]:
    """
    Checks if the pilot satisfies the 5 prerequisite criteria for the ATC Mentoring program (/atc/mentoring).
    Inspects Silver card tier, ATC REP duty hours (1h+), operations (50+), training tuition (3000 pts), and IF account link.
    Also returns the active mentoring role (visitor, trainee, mentor) and enrollment state.
    """
    token = user_context.delegation_token if (user_context and user_context.is_authenticated) else None
    if not token:
        unauth_msg = (
            "⚠️ 長官，檢測到您目前尚未在側邊欄登入 CrewCenter 連結飛官帳號！\n"
            "請先在左側邊欄【飛官帳號連結】貼入有效的授權碼，我才能為您查詢真實的 ATC Mentoring 培訓申請資格。"
        )
        return {
            "status": "UNAUTHENTICATED",
            "summary": unauth_msg,
            "summary_text": unauth_msg,
        }

    # Fetch live prerequisites (accepts delegation token; /mentoring/state intentionally blocks delegation per BUG-395)
    prereq_res = backend_client.get("/api/atc/mentoring/prerequisites", user_token=token)

    if isinstance(prereq_res, dict) and prereq_res.get("_status_code") in (401, 403):
        unauth_msg = "⚠️ 長官，您的授權碼無效、已過期或權限不足，無法存取 `/api/atc/mentoring/prerequisites`，請重新連結帳號。"
        return {
            "status": "UNAUTHENTICATED",
            "summary": unauth_msg,
            "summary_text": unauth_msg,
        }

    if not prereq_res or not isinstance(prereq_res, dict) or not prereq_res.get("success"):
        offline_msg = "⚠️ 報告長官，目前無法連線至 CrewCenter Mentoring 資格 API (`/api/atc/mentoring/prerequisites`)，系統不會以假資料替代，請稍後重試。"
        return {
            "status": "CREWCENTER_OFFLINE",
            "summary": offline_msg,
            "summary_text": offline_msg,
        }

    p_data = prereq_res.get("data") or {}

    can_apply = p_data.get("canApply", False)
    is_open = p_data.get("isMentoringOpen", True)
    paused_reason = p_data.get("mentoringPausedReason")
    is_enrolled = p_data.get("isAlreadyEnrolled", False)
    raw_criteria = p_data.get("criteria", [])
    role = p_data.get("role") or ("trainee" if is_enrolled else "visitor")

    status_badge = "✅ 符合申請資格 (ELIGIBLE)" if can_apply else "❌ 尚未滿足全部條件 (INELIGIBLE)"
    if is_enrolled:
        status_badge = "👨‍🎓 已錄取培訓學員 (ACTIVE TRAINEE)"
    if not is_open:
        status_badge = f"⏸️ 培訓申請暫時關閉 ({paused_reason or '名額已滿'})"

    summary_text = (
        f"🎓 **ATC Mentoring 培訓受訓資格審查 (/atc/mentoring)**\n\n"
        f"• **受訓申請判定**：{status_badge}\n"
        f"• **學院招募狀態**：{'🟢 開放報名中' if is_open else f'⏸️ 暫停收案 ({paused_reason})'}\n"
        f"• **當前學員身分**：`{role.upper()}`\n\n"
        f"📋 **5 大考核條件檢驗**：\n"
    )

    for c in raw_criteria:
        passed = c.get("passed", False)
        tag = "✅" if passed else "❌"
        t = c.get("title") or c.get("id")
        cur = c.get("currentValue")
        req = c.get("requirement")
        summary_text += f"{tag} **{t}**：`{cur}` (要求: {req})\n"

    # Note: detailed mentor/session schedule requires a direct CrewCenter session (delegation tokens are scoped out of /mentoring/state)
    if is_enrolled:
        summary_text += (
            "\n📚 **您的培訓進度**：\n"
            "• 已具培訓學員身分；完整指導教官與課表請前往 CrewCenter `/atc/mentoring` 頁面檢視（Delegation Token 不直接存取敏感培訓狀態端點）。\n"
        )

    return {
        "status": "SUCCESS",
        "role": role,
        "can_apply": can_apply,
        "is_mentoring_open": is_open,
        "is_already_enrolled": is_enrolled,
        "criteria": raw_criteria,
        "summary": summary_text,
        "summary_text": summary_text
    }
