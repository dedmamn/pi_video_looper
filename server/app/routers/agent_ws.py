import json
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlmodel import Session, select

from ..config import ENROLLMENT_TOKEN
from ..db import engine
from ..models import Device
from ..security import generate_token, hash_token
from ..ws_manager import manager

router = APIRouter()


async def _authenticate(websocket: WebSocket) -> Optional[str]:
    """Handle the first ("hello") message of a new agent connection.
    Returns the authenticated device_id, or None if authentication failed
    (in which case the socket has already been closed).
    """
    raw = await websocket.receive_text()
    try:
        data = json.loads(raw)
    except ValueError:
        data = {}

    if data.get('type') != 'hello':
        await websocket.send_json({'type': 'error', 'message': 'expected a hello message'})
        await websocket.close(code=4401)
        return None

    device_id = data.get('device_id')
    device_token = data.get('device_token')
    if device_id and device_token:
        with Session(engine) as session:
            device = session.exec(select(Device).where(Device.device_id == device_id)).first()
        if device is None or device.token_hash != hash_token(device_token):
            await websocket.send_json({'type': 'error', 'message': 'invalid device credentials'})
            await websocket.close(code=4401)
            return None
        await websocket.send_json({'type': 'ready'})
        return device_id

    enrollment_token = data.get('enrollment_token')
    if not ENROLLMENT_TOKEN or enrollment_token != ENROLLMENT_TOKEN:
        await websocket.send_json({'type': 'error', 'message': 'invalid enrollment token'})
        await websocket.close(code=4401)
        return None

    new_device_id = str(uuid.uuid4())
    new_token = generate_token()
    device = Device(
        device_id=new_device_id,
        token_hash=hash_token(new_token),
        name=data.get('name') or new_device_id,
    )
    with Session(engine) as session:
        session.add(device)
        session.commit()

    await websocket.send_json({'type': 'enrolled', 'device_id': new_device_id, 'device_token': new_token})
    return new_device_id


def _store_heartbeat(device_id: str, status: dict):
    with Session(engine) as session:
        device = session.exec(select(Device).where(Device.device_id == device_id)).first()
        if device is None:
            return
        device.hostname = status.get('hostname')
        device.ip_addresses = ','.join(status.get('ip_addresses') or [])
        device.agent_version = status.get('agent_version')
        device.uptime_seconds = status.get('uptime_seconds')
        device.disk_free_mb = status.get('disk_free_mb')
        device.playback_status = json.dumps(status.get('playback') or {})
        device.last_seen = datetime.utcnow()
        session.add(device)
        session.commit()


def _set_online(device_id: str, online: bool):
    with Session(engine) as session:
        device = session.exec(select(Device).where(Device.device_id == device_id)).first()
        if device is None:
            return
        device.is_online = online
        device.last_seen = datetime.utcnow()
        session.add(device)
        session.commit()


@router.websocket('/ws/agent')
async def agent_ws(websocket: WebSocket):
    await websocket.accept()
    device_id = None
    try:
        device_id = await _authenticate(websocket)
        if device_id is None:
            return

        manager.register(device_id, websocket)
        _set_online(device_id, True)

        while True:
            raw = await websocket.receive_text()
            try:
                data = json.loads(raw)
            except ValueError:
                continue

            msg_type = data.get('type')
            if msg_type == 'heartbeat':
                _store_heartbeat(device_id, data.get('status') or {})
            elif msg_type == 'command_result':
                manager.resolve_command(data.get('command_id'), bool(data.get('success')), data.get('result'))
    except WebSocketDisconnect:
        pass
    finally:
        if device_id:
            manager.unregister(device_id)
            _set_online(device_id, False)
