import time
import uuid
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any


@dataclass
class PendingDispatch:
    flight_number: str
    dep_icao: str
    arr_icao: str
    aircraft_type: str
    recommended_runway: str
    estimated_time: str
    crosswind_kts: float = 0.0
    proposal_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    created_at: float = field(default_factory=time.time)
    ttl_seconds: float = 600.0
    replaces_active_flight: Optional[str] = None

    def is_expired(self, now: Optional[float] = None) -> bool:
        curr = time.time() if now is None else now
        return (curr - self.created_at) > self.ttl_seconds


@dataclass
class WorkingMemory:
    """
    Structured short-term working memory tracking active aviation entities
    across multi-step execution and multi-turn pilot conversations.
    """
    last_icao: Optional[str] = None
    last_runway: Optional[str] = None
    last_dep_icao: Optional[str] = None
    last_arr_icao: Optional[str] = None
    last_flight_number: Optional[str] = None
    last_aircraft_type: Optional[str] = None
    last_csv_path: Optional[str] = None
    last_callsign: Optional[str] = None
    recent_tools: List[str] = field(default_factory=list)
    last_summary: Optional[str] = None

    def update(self, **kwargs: Any) -> None:
        for key, value in kwargs.items():
            if value is not None and hasattr(self, key):
                setattr(self, key, value)

    def record_tool(self, tool_name: str) -> None:
        self.recent_tools.append(tool_name)
        if len(self.recent_tools) > 10:
            self.recent_tools = self.recent_tools[-10:]

    def to_context_summary(self) -> str:
        parts = []
        if self.last_flight_number:
            parts.append(f"最近航班={self.last_flight_number}")
        if self.last_dep_icao and self.last_arr_icao:
            parts.append(f"最近航線={self.last_dep_icao}->{self.last_arr_icao}")
        if self.last_icao:
            rwy_str = f" (跑道 {self.last_runway})" if self.last_runway else ""
            parts.append(f"最近機場={self.last_icao}{rwy_str}")
        if self.last_aircraft_type:
            parts.append(f"最近機型={self.last_aircraft_type}")
        if self.last_csv_path:
            parts.append(f"最近遙測檔={self.last_csv_path}")
        if self.last_callsign:
            parts.append(f"最近查詢呼號={self.last_callsign}")
        return "；".join(parts) if parts else "無歷史實體紀錄"


@dataclass
class AgentMemory:
    """
    Manages conversational memory, structured working memory,
    and pending Human-in-the-Loop (HITL) dispatch state.
    """
    pending_dispatch: Optional[PendingDispatch] = None
    messages: List[Dict[str, Any]] = field(default_factory=list)
    working_memory: WorkingMemory = field(default_factory=WorkingMemory)

    def set_pending(self, dispatch: PendingDispatch):
        self.pending_dispatch = dispatch
        self.working_memory.update(
            last_flight_number=dispatch.flight_number,
            last_dep_icao=dispatch.dep_icao,
            last_arr_icao=dispatch.arr_icao,
            last_icao=dispatch.arr_icao,
            last_runway=dispatch.recommended_runway,
            last_aircraft_type=dispatch.aircraft_type,
        )

    def get_pending(self) -> Optional[PendingDispatch]:
        return self.pending_dispatch

    def clear_pending(self):
        self.pending_dispatch = None

    def add_message(self, role: str, content: str):
        self.messages.append({"role": role, "content": content})

    def get_recent_messages(self, limit: int = 6) -> List[Dict[str, Any]]:
        if limit <= 0:
            return []
        return list(self.messages[-limit:])

    def update_working_memory(self, **kwargs: Any):
        self.working_memory.update(**kwargs)

    def clear_history(self):
        self.messages.clear()
        self.pending_dispatch = None
        self.working_memory = WorkingMemory()
