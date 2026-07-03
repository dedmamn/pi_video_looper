# Author: pi_video_looper contributors
# License: GNU GPLv2, see LICENSE.txt
"""Remote management agent for video_looper.

Runs as its own supervisor program (separate from video_looper itself) and
connects to a pi_video_looper management server (see server/) over a
WebSocket connection that it initiates. It reports periodic heartbeats
(current playback status, uptime, disk space, ...) and executes commands
sent by the server: playback control (reusing the same action vocabulary as
gpio_pin_map, forwarded to video_looper over a local Unix socket), system
actions (reboot/shutdown/service restart), and remote video_looper.ini
management.

Usage: python3 -u -m Adafruit_Video_Looper.remote_agent [config_path]
(config_path defaults to /boot/video_looper.ini, same as video_looper.py)
"""
import asyncio
import configparser
import json
import os
import shutil
import socket
import subprocess
import sys
import time

import websockets

AGENT_VERSION = '1.0.0'
DEFAULT_CONFIG_PATH = '/boot/video_looper.ini'


def _local_ip_addresses():
    """Best-effort list of non-loopback IPv4 addresses for this host."""
    addresses = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            addr = info[4][0]
            if ':' not in addr and not addr.startswith('127.'):
                addresses.add(addr)
    except socket.gaierror:
        pass
    return sorted(addresses)


class RemoteAgent:

    def __init__(self, config_path):
        self._config_path = config_path
        self._reload_config()

    def _print(self, message):
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}", flush=True)

    def _reload_config(self):
        """(Re)load the [remote] section of video_looper.ini. Called on
        startup, after a config_set command, and whenever the connection is
        retried so config changes take effect without restarting the agent.
        """
        config = configparser.ConfigParser()
        if len(config.read(self._config_path)) == 0:
            raise RuntimeError(f"Failed to find configuration file at {self._config_path}")
        self._enabled = config.getboolean('remote', 'enabled', fallback=False)
        self._server_url = config.get('remote', 'server_url', fallback='').rstrip('/')
        self._enrollment_token = config.get('remote', 'enrollment_token', fallback='')
        self._device_name = config.get('remote', 'device_name', fallback='') or socket.gethostname()
        self._heartbeat_interval = config.getint('remote', 'heartbeat_interval', fallback=15)
        self._control_socket_path = config.get('remote', 'control_socket_path', fallback='/run/video_looper/control.sock')
        self._status_file = config.get('remote', 'status_file', fallback='/run/video_looper/status.json')
        self._state_file = config.get('remote', 'state_file', fallback='/etc/video_looper/agent_state.json')

    # -- local state (device_id/device_token issued by the server) --------

    def _load_state(self):
        if os.path.exists(self._state_file):
            try:
                with open(self._state_file) as f:
                    return json.load(f)
            except (OSError, ValueError):
                return {}
        return {}

    def _save_state(self, state):
        state_dir = os.path.dirname(self._state_file)
        if state_dir:
            os.makedirs(state_dir, exist_ok=True)
        tmp_path = f"{self._state_file}.tmp"
        with open(tmp_path, 'w') as f:
            json.dump(state, f)
        os.replace(tmp_path, self._state_file)

    # -- heartbeat ----------------------------------------------------------

    def _read_playback_status(self):
        if os.path.exists(self._status_file):
            try:
                with open(self._status_file) as f:
                    return json.load(f)
            except (OSError, ValueError):
                return {}
        return {}

    def _build_heartbeat(self):
        try:
            disk_free_mb = shutil.disk_usage('/').free // (1024 * 1024)
        except OSError:
            disk_free_mb = None
        try:
            with open('/proc/uptime') as f:
                uptime_seconds = float(f.readline().split()[0])
        except (OSError, ValueError):
            uptime_seconds = None
        return {
            'hostname': socket.gethostname(),
            'ip_addresses': _local_ip_addresses(),
            'agent_version': AGENT_VERSION,
            'uptime_seconds': uptime_seconds,
            'disk_free_mb': disk_free_mb,
            'playback': self._read_playback_status(),
        }

    # -- command execution ----------------------------------------------

    def _send_control_action(self, action):
        """Forward a control action to video_looper.py over its local Unix
        control socket (see video_looper.py's _handle_remote_control_socket).
        """
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(3)
            sock.connect(self._control_socket_path)
            sock.sendall(action.encode('utf-8'))
            return sock.recv(4096).decode('utf-8', errors='replace').strip()

    def _execute_command(self, action, payload):
        """Run one command. Called from a worker thread so blocking I/O
        (socket, subprocess, file access) doesn't stall the event loop.
        Returns (success, result_message).
        """
        payload = payload or {}
        try:
            if action == 'control':
                value = payload.get('action', '')
                response = self._send_control_action(value)
                return response.startswith('OK'), response

            if action == 'system':
                sub_action = payload.get('action')
                if sub_action == 'reboot':
                    subprocess.Popen(['sudo', 'reboot'])
                    return True, 'rebooting'
                if sub_action == 'shutdown':
                    subprocess.Popen(['sudo', 'shutdown', 'now'])
                    return True, 'shutting down'
                if sub_action == 'restart_service':
                    subprocess.Popen(['sudo', 'supervisorctl', 'restart', 'video_looper'])
                    return True, 'restarting video_looper service'
                return False, f'unknown system action: {sub_action}'

            if action == 'config_get':
                with open(self._config_path) as f:
                    return True, f.read()

            if action == 'config_set':
                content = payload.get('content')
                if content is None:
                    return False, 'missing content'
                shutil.copyfile(self._config_path, f"{self._config_path}.bak")
                tmp_path = f"{self._config_path}.tmp"
                with open(tmp_path, 'w') as f:
                    f.write(content)
                os.replace(tmp_path, self._config_path)
                self._reload_config()
                result = 'config updated'
                if payload.get('restart'):
                    subprocess.Popen(['sudo', 'supervisorctl', 'restart', 'video_looper'])
                    result += ' and service restarted'
                return True, result

            return False, f'unknown action: {action}'
        except Exception as e:
            return False, str(e)

    # -- connection handling ----------------------------------------------

    async def _authenticate(self, ws):
        state = self._load_state()
        device_id = state.get('device_id')
        device_token = state.get('device_token')
        if device_id and device_token:
            await ws.send(json.dumps({'type': 'hello', 'device_id': device_id, 'device_token': device_token}))
        else:
            if not self._enrollment_token:
                raise RuntimeError('device is not enrolled yet and no enrollment_token is configured')
            await ws.send(json.dumps({
                'type': 'hello',
                'enrollment_token': self._enrollment_token,
                'name': self._device_name,
            }))

        reply = json.loads(await ws.recv())
        reply_type = reply.get('type')
        if reply_type == 'enrolled':
            self._save_state({'device_id': reply['device_id'], 'device_token': reply['device_token']})
            self._print(f"enrolled with the management server, device_id={reply['device_id']}")
        elif reply_type == 'ready':
            self._print('authenticated with the management server')
        else:
            raise RuntimeError(f"authentication failed: {reply.get('message', reply)}")

    async def _heartbeat_loop(self, ws):
        while True:
            await ws.send(json.dumps({'type': 'heartbeat', 'status': self._build_heartbeat()}))
            await asyncio.sleep(self._heartbeat_interval)

    async def _command_loop(self, ws):
        loop = asyncio.get_event_loop()
        async for message in ws:
            try:
                data = json.loads(message)
            except ValueError:
                continue
            if data.get('type') != 'command':
                continue
            command_id = data.get('command_id')
            action = data.get('action')
            payload = data.get('payload')
            self._print(f"executing command {action!r} ({command_id})")
            success, result = await loop.run_in_executor(None, self._execute_command, action, payload)
            await ws.send(json.dumps({
                'type': 'command_result',
                'command_id': command_id,
                'success': success,
                'result': result,
            }))

    async def _connect_and_serve(self):
        if not self._server_url:
            self._print('no [remote] server_url configured, cannot connect')
            await asyncio.sleep(30)
            return
        self._print(f"connecting to {self._server_url}")
        async with websockets.connect(self._server_url, ping_interval=20, ping_timeout=20) as ws:
            await self._authenticate(ws)
            heartbeat_task = asyncio.ensure_future(self._heartbeat_loop(ws))
            try:
                await self._command_loop(ws)
            finally:
                heartbeat_task.cancel()

    async def run(self):
        while True:
            self._reload_config()
            if not self._enabled:
                self._print('remote management is disabled ([remote] enabled = false), idling...')
                await asyncio.sleep(30)
                continue
            try:
                await self._connect_and_serve()
            except Exception as e:
                self._print(f"connection error: {e}, retrying in 10s")
                await asyncio.sleep(10)


def main():
    config_path = sys.argv[1] if len(sys.argv) == 2 else DEFAULT_CONFIG_PATH
    agent = RemoteAgent(config_path)
    asyncio.run(agent.run())


if __name__ == '__main__':
    main()
