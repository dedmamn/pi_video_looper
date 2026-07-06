import asyncio
import json
import uuid
from datetime import datetime
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from ..config import COMMAND_TIMEOUT_SECONDS
from ..db import engine
from ..models import CommandLog, Device
from ..schemas import CommandRequest, ConfigSetRequest
from ..security import verify_admin_key
from ..ws_manager import manager


class MediaAssignmentRequest(BaseModel):
    media_ids: List[int]
    mode: str = 'replace'

router = APIRouter(prefix='/api/devices', dependencies=[Depends(verify_admin_key)])


def _device_out(device: Device) -> Dict[str, Any]:
    return {
        'device_id': device.device_id,
        'name': device.name,
        'hostname': device.hostname,
        'ip_addresses': device.ip_addresses.split(',') if device.ip_addresses else [],
        'agent_version': device.agent_version,
        'uptime_seconds': device.uptime_seconds,
        'disk_free_mb': device.disk_free_mb,
        'playback_status': json.loads(device.playback_status) if device.playback_status else None,
        'is_online': manager.is_online(device.device_id),
        'last_seen': device.last_seen.isoformat() if device.last_seen else None,
        'created_at': device.created_at.isoformat(),
        'media_ids': json.loads(device.media_ids) if device.media_ids else [],
        'media_sync_mode': device.media_sync_mode or 'replace',
    }


@router.get('')
def list_devices():
    with Session(engine) as session:
        devices = session.exec(select(Device)).all()
        return [_device_out(d) for d in devices]


@router.get('/{device_id}')
def get_device(device_id: str):
    with Session(engine) as session:
        device = session.exec(select(Device).where(Device.device_id == device_id)).first()
        if device is None:
            raise HTTPException(status_code=404, detail='device not found')
        return _device_out(device)


@router.delete('/{device_id}')
def delete_device(device_id: str):
    with Session(engine) as session:
        device = session.exec(select(Device).where(Device.device_id == device_id)).first()
        if device is None:
            raise HTTPException(status_code=404, detail='device not found')
        session.delete(device)
        session.commit()
    manager.unregister(device_id)
    return {'deleted': device_id}


@router.get('/{device_id}/commands')
def list_commands(device_id: str, limit: int = 50):
    with Session(engine) as session:
        commands = session.exec(
            select(CommandLog)
            .where(CommandLog.device_id == device_id)
            .order_by(CommandLog.created_at.desc())
            .limit(limit)
        ).all()
        return [
            {
                'command_id': c.command_id,
                'action': c.action,
                'payload': json.loads(c.payload) if c.payload else None,
                'success': c.success,
                'result': c.result,
                'created_at': c.created_at.isoformat(),
                'completed_at': c.completed_at.isoformat() if c.completed_at else None,
            }
            for c in commands
        ]


@router.post('/{device_id}/commands')
async def send_command(device_id: str, request: CommandRequest):
    with Session(engine) as session:
        device = session.exec(select(Device).where(Device.device_id == device_id)).first()
        if device is None:
            raise HTTPException(status_code=404, detail='device not found')

    command_id = str(uuid.uuid4())
    with Session(engine) as session:
        session.add(CommandLog(
            command_id=command_id,
            device_id=device_id,
            action=request.action,
            payload=json.dumps(request.payload) if request.payload else None,
        ))
        session.commit()

    try:
        outcome = await manager.send_command(
            device_id, command_id, request.action, request.payload,
            timeout=request.timeout or COMMAND_TIMEOUT_SECONDS,
        )
    except ConnectionError:
        raise HTTPException(status_code=409, detail='device is not connected')
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail='device did not respond in time')

    with Session(engine) as session:
        log = session.exec(select(CommandLog).where(CommandLog.command_id == command_id)).first()
        log.success = outcome['success']
        log.result = str(outcome['result'])
        log.completed_at = datetime.utcnow()
        session.add(log)
        session.commit()

    return {'command_id': command_id, 'success': outcome['success'], 'result': outcome['result']}


@router.put('/{device_id}/media')
def set_device_media(device_id: str, request: MediaAssignmentRequest):
    if request.mode not in ('replace', 'add'):
        raise HTTPException(status_code=422, detail='mode must be "replace" or "add"')
    with Session(engine) as session:
        device = session.exec(select(Device).where(Device.device_id == device_id)).first()
        if device is None:
            raise HTTPException(status_code=404, detail='device not found')
        device.media_ids = json.dumps(request.media_ids)
        device.media_sync_mode = request.mode
        session.add(device)
        session.commit()
    return {'media_ids': request.media_ids, 'mode': request.mode}


@router.get('/{device_id}/config')
async def get_config(device_id: str):
    return await send_command(device_id, CommandRequest(action='config_get'))


@router.put('/{device_id}/config')
async def set_config(device_id: str, request: ConfigSetRequest):
    return await send_command(device_id, CommandRequest(
        action='config_set',
        payload={'content': request.content, 'restart': request.restart},
    ))
