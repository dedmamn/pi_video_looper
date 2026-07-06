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
- maintain a media library and assign a set of video files to each device,
  which the agent then downloads/removes to match ("media sync")
- enroll new devices either with a shared enrollment token, or through a
  one-time pairing code the device shows and an admin approves (see below)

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

### Pairing instead of a shared enrollment token

Instead of `enrollment_token`, set `pairing_mode = true` in `[remote]` (leave
`enrollment_token` empty or set - it's ignored when pairing_mode is on). On
first start the agent asks the server for a one-time numeric code, logs it,
and (if video_looper is running with remote management enabled) shows it on
screen. The code appears under "Pending pairing requests" in the dashboard;
click Approve (optionally giving the device a real name) to finish
enrollment. The agent polls for approval and picks up its device token
automatically - no restart needed. Codes expire after `PAIRING_CODE_TTL_SECONDS`
(default 600s) if never approved.

### Media sync

Upload video files to the library (dashboard "Media library" section, or
`POST /api/media`), then assign a subset of them to a device (device detail
panel, or `PUT /api/devices/{id}/media`) with a `replace` (mirror exactly,
deleting anything else in the folder) or `add` (only add, never delete)
mode. The agent checks for changes every `media_sync_interval` seconds and
downloads/removes files under `[remote] media_dir` accordingly; a `sync_media`
command (dashboard "Sync now" button) triggers it immediately. Point
`media_dir` at the same path as `[directory] path` with `file_reader =
directory` and video_looper's directory-change detection picks up the result
automatically, no restart needed.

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
| PUT | `/api/devices/{device_id}/media` | Assign media, body `{"media_ids": [1, 2], "mode": "replace"}` |
| GET | `/api/media` | List the media library |
| POST | `/api/media` | Upload a file (multipart, field name `file`) |
| DELETE | `/api/media/{media_id}` | Remove a file from the library |
| GET | `/api/pairing` | List pending pairing requests |
| POST | `/api/pairing/{pairing_id}/approve` | Approve a pairing request, body `{"name": "..."}` (optional) |
| POST | `/api/pairing/{pairing_id}/deny` | Deny a pairing request |

`POST /api/pairing/request` and `GET /api/pairing/{pairing_id}/status` are
unauthenticated on purpose (called by not-yet-enrolled agents) and are
documented in "Pairing instead of a shared enrollment token" above.
`GET /api/media/manifest` and `GET /api/media/{media_id}/download` are
authenticated with `device_id`/`device_token` query parameters instead of the
admin key - they're called by the agent, not the dashboard.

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
- `sync_media` (no payload) — trigger an immediate media sync instead of
  waiting for `media_sync_interval`.

The endpoint blocks until the device replies or `COMMAND_TIMEOUT_SECONDS`
elapses (`504`), and returns `409` if the device isn't currently connected.

## Limitations / not included yet

- No multi-user auth, roles, or audit log beyond the command history —
  it's a single shared admin key.
- The command queue is not persisted — commands sent while a device is
  offline are not retried once it reconnects.
- The media library is stored as plain files under `MEDIA_DIR`
  (default `server/data/media`) with no size limits or virus scanning -
  it's meant for a trusted admin uploading their own content.
