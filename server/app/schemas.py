from typing import Any, Dict, Optional

from pydantic import BaseModel


class CommandRequest(BaseModel):
    action: str
    payload: Optional[Dict[str, Any]] = None
    timeout: Optional[float] = None


class ConfigSetRequest(BaseModel):
    content: str
    restart: bool = False
