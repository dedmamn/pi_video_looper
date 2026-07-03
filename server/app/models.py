from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel


class Device(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    device_id: str = Field(index=True, unique=True)
    token_hash: str
    name: str
    hostname: Optional[str] = None
    ip_addresses: Optional[str] = None  # comma separated
    agent_version: Optional[str] = None
    uptime_seconds: Optional[float] = None
    disk_free_mb: Optional[int] = None
    playback_status: Optional[str] = None  # JSON blob reported by the agent
    is_online: bool = False
    last_seen: Optional[datetime] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class CommandLog(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    command_id: str = Field(index=True)
    device_id: str = Field(index=True)
    action: str
    payload: Optional[str] = None  # JSON blob
    success: Optional[bool] = None
    result: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
