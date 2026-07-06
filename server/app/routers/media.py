import hashlib
import json
import os

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlmodel import Session, select

from ..config import MEDIA_DIR
from ..db import engine
from ..models import Device, MediaFile
from ..security import hash_token, verify_admin_key

os.makedirs(MEDIA_DIR, exist_ok=True)

router = APIRouter(prefix='/api/media')


def _media_out(media: MediaFile):
    return {
        'id': media.id,
        'filename': media.filename,
        'size': media.size,
        'sha256': media.sha256,
        'uploaded_at': media.uploaded_at.isoformat(),
    }


def _authenticate_device(device_id: str, device_token: str) -> Device:
    with Session(engine) as session:
        device = session.exec(select(Device).where(Device.device_id == device_id)).first()
    if device is None or device.token_hash != hash_token(device_token):
        raise HTTPException(status_code=401, detail='invalid device credentials')
    return device


@router.get('', dependencies=[Depends(verify_admin_key)])
def list_media():
    with Session(engine) as session:
        items = session.exec(select(MediaFile)).all()
        return [_media_out(m) for m in items]


@router.post('', dependencies=[Depends(verify_admin_key)])
async def upload_media(file: UploadFile = File(...)):
    contents = await file.read()
    sha256 = hashlib.sha256(contents).hexdigest()

    with Session(engine) as session:
        existing = session.exec(select(MediaFile).where(MediaFile.sha256 == sha256)).first()
        if existing:
            return _media_out(existing)

        storage_path = os.path.join(MEDIA_DIR, f"{sha256}_{file.filename}")
        with open(storage_path, 'wb') as f:
            f.write(contents)

        media = MediaFile(filename=file.filename, sha256=sha256, size=len(contents), storage_path=storage_path)
        session.add(media)
        session.commit()
        session.refresh(media)
        return _media_out(media)


@router.get('/manifest')
def media_manifest(device_id: str, device_token: str):
    """Called by remote_agent.py (not the admin dashboard) to find out which
    files it should have locally. Authenticated with the device's own token
    rather than the admin key.
    """
    device = _authenticate_device(device_id, device_token)
    media_ids = json.loads(device.media_ids) if device.media_ids else []

    files = []
    with Session(engine) as session:
        for media_id in media_ids:
            media = session.get(MediaFile, media_id)
            if media is not None:
                files.append(media)

    return {
        'mode': device.media_sync_mode or 'replace',
        'files': [
            {
                'id': m.id,
                'filename': m.filename,
                'sha256': m.sha256,
                'size': m.size,
                'download_url': f"/api/media/{m.id}/download?device_id={device_id}&device_token={device_token}",
            }
            for m in files
        ],
    }


@router.get('/{media_id}/download')
def download_media(media_id: int, device_id: str, device_token: str):
    _authenticate_device(device_id, device_token)
    with Session(engine) as session:
        media = session.get(MediaFile, media_id)
    if media is None or not os.path.exists(media.storage_path):
        raise HTTPException(status_code=404, detail='media not found')
    return FileResponse(media.storage_path, filename=media.filename)


@router.delete('/{media_id}', dependencies=[Depends(verify_admin_key)])
def delete_media(media_id: int):
    with Session(engine) as session:
        media = session.get(MediaFile, media_id)
        if media is None:
            raise HTTPException(status_code=404, detail='media not found')
        if os.path.exists(media.storage_path):
            os.remove(media.storage_path)
        session.delete(media)
        session.commit()
    return {'deleted': media_id}
