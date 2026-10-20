"""Small OBS WebSocket v5 client for explicitly configured OBS actions."""

import base64
import hashlib
import json
import os
import time
import uuid
from urllib.parse import urlsplit


def authentication(password: str, salt: str, challenge: str) -> str:
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


def execute_obs(key):
    from websockets.sync.client import connect

    options = key.obs or json.loads(key.value or "{}")
    if not isinstance(options, dict):
        raise ValueError("OBS settings must be a JSON object")
    address = options.get("url", "ws://127.0.0.1:4455")
    if not isinstance(address, str):
        raise ValueError("OBS URL must be text")
    if urlsplit(address).scheme not in ("ws", "wss"):
        raise ValueError("OBS URL must use ws:// or wss://")
    request_type = options.get("requestType", "")
    if not isinstance(request_type, str) or not request_type:
        raise ValueError("OBS action needs requestType")
    request_data = options.get("requestData", {})
    if not isinstance(request_data, dict):
        raise ValueError("OBS request data must be an object")
    password_env = options.get("passwordEnv", "STREAMDOCK_OBS_PASSWORD")
    if not isinstance(password_env, str):
        raise ValueError("OBS password variable must be text")
    password = os.environ.get(password_env, "")
    with connect(address, proxy=None, open_timeout=4, close_timeout=1, max_size=1048576) as socket:
        hello = json.loads(socket.recv(timeout=4))
        if hello.get("op") != 0:
            raise RuntimeError("OBS did not send a v5 Hello")
        identify = {"rpcVersion": 1, "eventSubscriptions": 0}
        auth = hello.get("d", {}).get("authentication")
        if auth:
            if not password:
                raise ValueError("Set the OBS password in the STREAMDOCK_OBS_PASSWORD environment variable")
            identify["authentication"] = authentication(password, auth["salt"], auth["challenge"])
        socket.send(json.dumps({"op": 1, "d": identify}))
        reply = json.loads(socket.recv(timeout=4))
        if reply.get("op") != 2:
            raise RuntimeError("OBS authentication failed")
        request_id = uuid.uuid4().hex
        socket.send(json.dumps({"op": 6, "d": {"requestType": request_type,
            "requestId": request_id, "requestData": request_data}}))
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            reply = json.loads(socket.recv(timeout=max(0.01, deadline - time.monotonic())))
            data = reply.get("d", {})
            if reply.get("op") == 7 and data.get("requestId") == request_id:
                status = data.get("requestStatus", {})
                if not status.get("result"):
                    raise RuntimeError(status.get("comment", f"OBS request failed ({status.get('code')})"))
                return data.get("responseData", {})
        raise TimeoutError("OBS request timed out")
