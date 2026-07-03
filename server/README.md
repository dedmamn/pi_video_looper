# pi_video_looper management server

A small FastAPI server for centrally managing a fleet of Raspberry Pis
running [pi_video_looper](../README.md). Each Pi runs the
`Adafruit_Video_Looper.remote_agent` process, which opens an outbound
WebSocket connection to this server (no port forwarding / inbound access to
the Pi required). Through that connection the server can:

- see whether a device is online, its hostname/IP, uptime, free disk space
  and currently playing file (heartbeat, sent every `heartbeat_interval`
  seconds, see the `[remote]` section of `video_looper.ini`)
- send playback control commands (skip/back/pause/stop, same action
  vocabulary as `gpio_pin_map`)
- send system commands (reboot, shutdown, restart the video_looper service)
- read and overwrite a device's `video_looper.ini`, optionally restarting
  the service afterwards

A minimal built-in dashboard (served at `/`) covers all of this; everything
it does is also available as a plain JSON API for scripting.

## Running it

```sh
cd server
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
cp .env.example .env
# edit .env: set ADMIN_API_KEY and ENROLLMENT_TOKEN to real secrets
./.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The SQLite database (device registry + command history) is created at the
path in `DATABASE_PATH` (default `server/data/looper.db`).

For a permanent deployment, run uvicorn behind a process supervisor
(systemd, supervisor, docker, ...) and put it behind a reverse proxy that
terminates TLS (`wss://` for the agent connection), since the enrollment
token, device tokens and admin key are otherwise sent in clear text.

## Configuring a Pi to connect

In `/boot/video_looper.ini` on the Pi, fill in the `[remote]` section (see
`assets/video_looper.ini`):

```ini
[remote]
enabled = true
server_url = ws://your-server:8000/ws/agent
enrollment_token = <same value as ENROLLMENT_TOKEN in server/.env>
device_name = front-window-pi
```

Then make sure the `video_looper_agent` supervisor program is running (it's
installed by `install.sh`, see `assets/video_looper_agent.conf`). On first
connection the Pi registers itself and receives its own device token, which
it caches in `state_file` (default `/etc/video_looper/agent_state.json`) —
`enrollment_token` is not needed again after that for this device, though
it's harmless to leave it in the ini.

## API

All `/api/devices/*` endpoints require an `X-Admin-Key` header matching
`ADMIN_API_KEY`.

| Method | Path | Description |
| --- | --- | --- |
| GET | `/api/devices` | List all known devices with online status and last heartbeat |
| GET | `/api/devices/{device_id}` | Get one device |
| DELETE | `/api/devices/{device_id}` | Forget a device |
| GET | `/api/devices/{device_id}/commands` | Recent command history |
| POST | `/api/devices/{device_id}/commands` | Send a command, wait for the result (see below) |
| GET | `/api/devices/{device_id}/config` | Fetch the device's current `video_looper.ini` |
| PUT | `/api/devices/{device_id}/config` | Overwrite `video_looper.ini`, body `{"content": "...", "restart": true}` |

`POST /api/devices/{device_id}/commands` body:

```json
{"action": "control", "payload": {"action": "K_k"}}
```

Supported `action`/`payload` combinations:

- `control` / `{"action": "<value>"}` — any value accepted by
  `gpio_pin_map` in `video_looper.ini`: a keyboard command
  (`K_ESCAPE`, `K_k`, `K_s`, `K_SPACE`, `K_p`, `K_b`, `K_o`, `K_i`), a movie
  filename/title, an absolute index, a relative jump (`+2`/`-1`), or an
  `.m3u` playlist path.
- `system` / `{"action": "reboot" | "shutdown" | "restart_service"}`
- `config_get` (no payload) / `config_set` / `{"content": "...", "restart": true}`
  — same as the dedicated `/config` endpoints above.

The endpoint blocks until the device replies or `COMMAND_TIMEOUT_SECONDS`
elapses (`504`), and returns `409` if the device isn't currently connected.

## Limitations / not included yet

- No multi-user auth, roles, or audit log beyond the command history —
  it's a single shared admin key.
- No remote video file upload/sync; that's a separate, larger feature.
- The command queue is not persisted — commands sent while a device is
  offline are not retried once it reconnects.
