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
    media_ids: Optional[str] = None  # JSON list of MediaFile.id assigned to this device, in order
    media_sync_mode: Optional[str] = 'replace'  # 'replace' or 'add', same wording as copymode


class MediaFile(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    filename: str
    sha256: str = Field(index=True)
    size: int
    storage_path: str
    uploaded_at: datetime = Field(default_factory=datetime.utcnow)


class PendingPairing(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    pairing_id: str = Field(index=True, unique=True)
    code: str
    name_hint: Optional[str] = None
    status: str = 'pending'  # pending, approved, denied, expired
    device_id: Optional[str] = None
    device_token: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    expires_at: datetime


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
