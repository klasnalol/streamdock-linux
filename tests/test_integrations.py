"""Local fake OBS server and side-effect-free action integration fixtures."""

import json
import os
import threading
import unittest
from unittest.mock import Mock, patch

from streamdock_linux.actions import ActionRunner
from streamdock_linux.model import KeyConfig
from streamdock_linux.obs import authentication, execute_obs


class AdditionalActionTests(unittest.TestCase):
    def setUp(self):
        self.input = Mock(spec=["mouse"])
        self.navigate = Mock()
        self.runner = ActionRunner(input_backend=self.input, navigate=self.navigate)

    def test_mouse_and_device_use_explicit_backends(self):
        self.assertTrue(self.runner.execute(KeyConfig(kind="mouse", value="left_click")))
        self.input.mouse.assert_called_once_with("left_click")
        self.assertTrue(self.runner.execute(KeyConfig(kind="device", value="sleep", target="stale-page")))
        self.navigate.assert_called_once_with("device", "sleep")

    def test_udp_sends_utf8_to_only_configured_destination(self):
        with patch("streamdock_linux.actions.socket.socket") as factory:
            result = self.runner.execute(KeyConfig(kind="udp", value=json.dumps({"host": "127.0.0.1", "port": 9000, "data": "Привет"})))
            self.assertTrue(result, result.message)
            factory.return_value.__enter__.return_value.sendto.assert_called_once_with("Привет".encode(), ("127.0.0.1", 9000))
        for options in ({"port": True}, {"port": 0}, {"port": 65536}, {"port": 1, "data": []}, []):
            with patch("streamdock_linux.actions.socket.socket") as factory:
                self.assertFalse(self.runner.execute(KeyConfig(kind="udp", value=json.dumps(options))))
                factory.assert_not_called()

    def test_microphone_action_uses_wpctl_without_a_shell(self):
        with patch("streamdock_linux.actions.shutil.which", return_value="/usr/bin/wpctl"), \
             patch("streamdock_linux.actions.subprocess.run", return_value=Mock(returncode=0)) as run:
            self.assertTrue(self.runner.execute(KeyConfig(kind="microphone", value="mute")))
            self.assertEqual(run.call_args.args[0], ["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"])
            self.assertFalse(run.call_args.kwargs["shell"])


class ObsTests(unittest.TestCase):
    def server(self, handler):
        try:
            from websockets.sync.server import serve
        except ImportError:
            self.skipTest("websockets sync server is unavailable")
        server = serve(handler, "127.0.0.1", 0)
        port = server.socket.getsockname()[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), thread.join(2)))
        return f"ws://127.0.0.1:{port}"

    def test_authenticated_request_ignores_unrelated_events_and_closes(self):
        received = []
        errors = []
        def handler(socket):
            try:
                socket.send(json.dumps({"op": 0, "d": {"rpcVersion": 1, "authentication": {"salt": "salt", "challenge": "challenge"}}}))
                identify = json.loads(socket.recv(timeout=2))
                received.append(identify)
                socket.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))
                request = json.loads(socket.recv(timeout=2))
                received.append(request)
                socket.send(json.dumps({"op": 5, "d": {"eventType": "unrelated"}}))
                socket.send(json.dumps({"op": 7, "d": {"requestId": request["d"]["requestId"], "requestStatus": {"result": True, "code": 100}, "responseData": {"ok": True}}}))
            except Exception as error:
                errors.append(error)
        url = self.server(handler)
        with patch.dict(os.environ, {"STREAMDOCK_OBS_PASSWORD": "test-password"}):
            response = execute_obs(KeyConfig(kind="obs", obs={"url": url, "requestType": "SetCurrentProgramScene", "requestData": {"sceneName": "Desktop"}}))
        self.assertEqual(response, {"ok": True})
        self.assertEqual(errors, [])
        self.assertEqual(received[0]["d"]["authentication"], authentication("test-password", "salt", "challenge"))
        self.assertEqual(received[1]["d"]["requestData"], {"sceneName": "Desktop"})

    def test_obs_error_is_returned_as_failed_action(self):
        def handler(socket):
            socket.send(json.dumps({"op": 0, "d": {"rpcVersion": 1}}))
            socket.recv(timeout=2)
            socket.send(json.dumps({"op": 2, "d": {}}))
            request = json.loads(socket.recv(timeout=2))
            socket.send(json.dumps({"op": 7, "d": {"requestId": request["d"]["requestId"], "requestStatus": {"result": False, "code": 600, "comment": "Scene missing"}}}))
        runner = ActionRunner(input_backend=Mock(), obs_handler=execute_obs)
        result = runner.execute(KeyConfig(kind="obs", obs={"url": self.server(handler), "requestType": "SetCurrentProgramScene"}))
        self.assertFalse(result)
        self.assertIn("Scene missing", result.message)


if __name__ == "__main__":
    unittest.main()
