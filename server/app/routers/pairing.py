import uuid
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from ..config import PAIRING_CODE_TTL_SECONDS
from ..db import engine
from ..models import Device, PendingPairing
from ..security import generate_pairing_code, generate_pairing_id, generate_token, hash_token, verify_admin_key

router = APIRouter(prefix='/api/pairing')


class PairingRequestBody(BaseModel):
    name: Optional[str] = None


class ApprovePairingBody(BaseModel):
    name: Optional[str] = None


def _mark_if_expired(pairing: PendingPairing) -> PendingPairing:
    if pairing.status == 'pending' and datetime.utcnow() > pairing.expires_at:
        pairing.status = 'expired'
    return pairing


@router.post('/request')
def request_pairing(body: PairingRequestBody):
    """Called by an unenrolled agent (no credentials yet) to obtain a code
    the device shows to whoever is standing in front of it, which the admin
    then matches against the pending list in the dashboard and approves.
    """
    pairing_id = generate_pairing_id()
    code = generate_pairing_code()
    pairing = PendingPairing(
        pairing_id=pairing_id,
        code=code,
        name_hint=body.name,
        expires_at=datetime.utcnow() + timedelta(seconds=PAIRING_CODE_TTL_SECONDS),
    )
    with Session(engine) as session:
        session.add(pairing)
        session.commit()
    return {'pairing_id': pairing_id, 'code': code, 'expires_in': PAIRING_CODE_TTL_SECONDS}


@router.get('/{pairing_id}/status')
def pairing_status(pairing_id: str):
    """Polled by the agent while it waits for an admin to approve it."""
    with Session(engine) as session:
        pairing = session.exec(select(PendingPairing).where(PendingPairing.pairing_id == pairing_id)).first()
        if pairing is None:
            raise HTTPException(status_code=404, detail='unknown pairing request')
        pairing = _mark_if_expired(pairing)
        session.add(pairing)
        session.commit()

        if pairing.status == 'approved':
            return {'status': 'approved', 'device_id': pairing.device_id, 'device_token': pairing.device_token}
        return {'status': pairing.status}


@router.get('', dependencies=[Depends(verify_admin_key)])
def list_pairings():
    with Session(engine) as session:
        pairings = session.exec(
            select(PendingPairing).order_by(PendingPairing.created_at.desc())
        ).all()
        result = []
        for pairing in pairings:
            pairing = _mark_if_expired(pairing)
            session.add(pairing)
            if pairing.status == 'pending':
                result.append({
                    'pairing_id': pairing.pairing_id,
                    'code': pairing.code,
                    'name_hint': pairing.name_hint,
                    'created_at': pairing.created_at.isoformat(),
                    'expires_at': pairing.expires_at.isoformat(),
                })
        session.commit()
        return result


@router.post('/{pairing_id}/approve', dependencies=[Depends(verify_admin_key)])
def approve_pairing(pairing_id: str, body: ApprovePairingBody):
    with Session(engine) as session:
        pairing = session.exec(select(PendingPairing).where(PendingPairing.pairing_id == pairing_id)).first()
        if pairing is None:
            raise HTTPException(status_code=404, detail='unknown pairing request')
        pairing = _mark_if_expired(pairing)
        if pairing.status != 'pending':
            session.add(pairing)
            session.commit()
            raise HTTPException(status_code=409, detail=f'pairing request is {pairing.status}, not pending')

        device_id = str(uuid.uuid4())
        device_token = generate_token()
        session.add(Device(
            device_id=device_id,
            token_hash=hash_token(device_token),
            name=body.name or pairing.name_hint or device_id,
        ))

        pairing.status = 'approved'
        pairing.device_id = device_id
        pairing.device_token = device_token
        session.add(pairing)
        session.commit()

    return {'device_id': device_id}


@router.post('/{pairing_id}/deny', dependencies=[Depends(verify_admin_key)])
def deny_pairing(pairing_id: str):
    with Session(engine) as session:
        pairing = session.exec(select(PendingPairing).where(PendingPairing.pairing_id == pairing_id)).first()
        if pairing is None:
            raise HTTPException(status_code=404, detail='unknown pairing request')
        pairing.status = 'denied'
        session.add(pairing)
        session.commit()
    return {'denied': pairing_id}
