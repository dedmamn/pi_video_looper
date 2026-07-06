import os

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .db import init_db
from .routers import agent_ws, devices, media, pairing

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')

app = FastAPI(title='pi_video_looper management server')

app.include_router(agent_ws.router)
app.include_router(devices.router)
app.include_router(media.router)
app.include_router(pairing.router)


@app.on_event('startup')
def on_startup():
    init_db()


# Mounted last so the API routes above take precedence over the catch-all
# static file serving (the admin dashboard).
app.mount('/', StaticFiles(directory=STATIC_DIR, html=True), name='static')
