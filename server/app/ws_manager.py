import asyncio
from typing import Any, Dict, Optional

from fastapi import WebSocket


class ConnectionManager:
    """Tracks currently-connected agent WebSockets and correlates commands
    sent to a device with the command_result reply that comes back on the
    same connection.
    """

    def __init__(self):
        self._connections: Dict[str, WebSocket] = {}
        self._pending: Dict[str, "asyncio.Future[Dict[str, Any]]"] = {}

    def is_online(self, device_id: str) -> bool:
        return device_id in self._connections

    def register(self, device_id: str, websocket: WebSocket):
        self._connections[device_id] = websocket

    def unregister(self, device_id: str):
        self._connections.pop(device_id, None)

    async def send_command(
        self,
        device_id: str,
        command_id: str,
        action: str,
        payload: Optional[dict],
        timeout: float,
    ) -> Dict[str, Any]:
        websocket = self._connections.get(device_id)
        if websocket is None:
            raise ConnectionError('device is not connected')

        future: "asyncio.Future[Dict[str, Any]]" = asyncio.get_event_loop().create_future()
        self._pending[command_id] = future
        try:
            await websocket.send_json({
                'type': 'command',
                'command_id': command_id,
                'action': action,
                'payload': payload,
            })
            return await asyncio.wait_for(future, timeout=timeout)
        finally:
            self._pending.pop(command_id, None)

    def resolve_command(self, command_id: str, success: bool, result: Any):
        future = self._pending.get(command_id)
        if future and not future.done():
            future.set_result({'success': success, 'result': result})


manager = ConnectionManager()
