import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from streamdock_linux.actions import ActionRunner
from streamdock_linux.input_linux import LinuxInput, parse_hotkey
from streamdock_linux.model import (
    AppConfig, ConfigError, ConfigStore, KEY_COUNT, KeyConfig, MAX_MULTI_DEPTH,
    MAX_MULTI_STEPS, Page, Profile, default_config,
)


class ModelTests(unittest.TestCase):
    def test_default_has_all_n3_bindings_and_roundtrips(self):
        config = default_config()
        self.assertEqual(len(config.profiles[0].pages[0].keys), 18)
        self.assertEqual(KEY_COUNT, 18)
        self.assertEqual(AppConfig.from_dict(config.to_dict()), config)

    def test_key_collections_are_not_shared_between_pages(self):
        a, b = Page(), Page()
        a.keys[0].title = "Changed"
        self.assertEqual(b.keys[0].title, "")

    def test_invalid_version_brightness_and_selected_profile_are_rejected(self):
        for field, value in (("version", 3), ("version", True), ("brightness", -1),
                             ("brightness", 101), ("brightness", True),
                             ("selected_profile", "missing")):
            with self.subTest(field=field, value=value):
                data = default_config().to_dict()
                data[field] = value
                with self.assertRaises(ConfigError):
                    AppConfig.from_dict(data)

    def test_page_shape_and_unique_identifiers_are_enforced(self):
        data = default_config().to_dict()
        data["profiles"][0]["pages"][0]["keys"].pop()
        with self.assertRaises(ConfigError):
            AppConfig.from_dict(data)
        data = default_config().to_dict()
        data["profiles"].append(copy.deepcopy(data["profiles"][0]))
        with self.assertRaises(ConfigError):
            AppConfig.from_dict(data)
        data = default_config().to_dict()
        pages = data["profiles"][0]["pages"]
        pages.append(copy.deepcopy(pages[0]))
        with self.assertRaises(ConfigError):
            AppConfig.from_dict(data)

    def test_unknown_fields_and_invalid_key_types_are_rejected(self):
        for key in ({"kind": "executable"}, {"color": "red"}, {"value": 4},
                    {"value": "bad\x00value"}, {"title": "\ud800"},
                    {"execute_on_import": True}, {"obs": {"bad": float("nan")}}):
            with self.subTest(key=key):
                with self.assertRaises(ConfigError):
                    KeyConfig.from_dict(key)

    def test_multi_actions_have_depth_and_total_step_limits(self):
        action = {"kind": "none"}
        for _ in range(MAX_MULTI_DEPTH + 1):
            action = {"kind": "multi", "steps": [action]}
        with self.assertRaises(ConfigError):
            KeyConfig.from_dict(action)
        action = {"kind": "multi", "steps": [
            {"kind": "multi", "steps": [{"kind": "none"}] * MAX_MULTI_STEPS},
        ]}
        with self.assertRaises(ConfigError):
            KeyConfig.from_dict(action)

    def test_atomic_save_import_export_do_not_execute_actions(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ConfigStore(Path(directory) / "settings" / "config.json")
            config = default_config()
            config.profiles[0].pages[0].keys[0] = KeyConfig("Untrusted", "command", "unexpected-program")
            with patch("subprocess.Popen") as launch:
                store.save(config)
                self.assertEqual(store.load(), config)
                exported = Path(directory) / "exchange.json"
                store.export_file(config, exported)
                self.assertEqual(store.import_file(exported), config)
                launch.assert_not_called()
            self.assertEqual(store.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(list(store.path.parent.glob(".config.json.*")), [])

    def test_failed_save_preserves_existing_config(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ConfigStore(Path(directory) / "config.json")
            config = default_config()
            store.save(config)
            original = store.path.read_bytes()
            config.brightness = 999
            with self.assertRaises(ConfigError):
                store.save(config)
            self.assertEqual(store.path.read_bytes(), original)

    def test_invalid_and_nonfinite_json_fail_without_replacing_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ConfigStore(Path(directory) / "config.json")
            for content in ('{"version": NaN}', '{', '{"version": 1e999}'):
                store.path.write_text(content)
                with self.assertRaises(ConfigError):
                    store.load()

    def test_xdg_config_location(self):
        with patch.dict("os.environ", {"XDG_CONFIG_HOME": "/tmp/example-xdg"}):
            self.assertEqual(ConfigStore().path, Path("/tmp/example-xdg/streamdock-linux/config.json"))


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.input = Mock(spec=["hotkey", "text", "media", "mouse"])
        self.navigate = Mock()
        self.runner = ActionRunner(input_backend=self.input, navigate=self.navigate)

    def test_command_uses_argument_array_without_shell_interpretation(self):
        with patch("streamdock_linux.actions.subprocess.Popen") as launch:
            result = self.runner.execute(KeyConfig(kind="command", value='example "two words" ";" "$(touch /tmp/no)"'))
        self.assertTrue(result, result.message)
        argv = launch.call_args.args[0]
        self.assertEqual(argv, ["example", "two words", ";", "$(touch /tmp/no)"])
        self.assertIs(launch.call_args.kwargs["shell"], False)

    def test_empty_command_and_disallowed_url_do_not_launch(self):
        with patch("streamdock_linux.actions.subprocess.Popen") as launch:
            for kind, value in (("command", " "), ("command", "'broken"),
                                ("url", "file:///etc/passwd"),
                                ("url", "javascript:alert(1)"), ("url", "https:///"),
                                ("url", "https://example.com\nother")):
                with self.subTest(kind=kind, value=value):
                    self.assertFalse(self.runner.execute(KeyConfig(kind=kind, value=value)))
            launch.assert_not_called()

    def test_allowed_urls_launch_xdg_open(self):
        with patch("streamdock_linux.actions.subprocess.Popen") as launch:
            for value in ("https://example.com", "http://example.com", "mailto:me@example.com"):
                self.assertTrue(self.runner.execute(KeyConfig(kind="url", value=value)))
                self.assertEqual(launch.call_args.args[0], ["xdg-open", value])

    def test_input_and_navigation_dispatch(self):
        for kind, value in (("hotkey", "Ctrl+C"), ("text", "Привет"), ("media", "play_pause")):
            self.assertTrue(self.runner.execute(KeyConfig(kind=kind, value=value)))
            getattr(self.input, kind).assert_called_once_with(value)
        for kind in ("profile", "page", "folder", "back"):
            self.assertTrue(self.runner.execute(KeyConfig(kind=kind, target="destination")))
            self.navigate.assert_called_with(kind, "destination")

    def test_override_navigation_callback(self):
        override = Mock()
        self.assertTrue(self.runner.execute(KeyConfig(kind="page", value="p2"), override))
        override.assert_called_once_with("page", "p2")
        self.navigate.assert_not_called()

    def test_multi_actions_preserve_order_and_stop_after_error(self):
        action = KeyConfig(kind="multi", steps=[
            {"kind": "text", "value": "one"},
            {"kind": "delay", "value": "0"},
            {"kind": "hotkey", "value": "Ctrl+C"},
            {"kind": "delay", "value": "invalid"},
            {"kind": "text", "value": "never"},
        ])
        result = self.runner.execute(action)
        self.assertFalse(result)
        self.assertEqual(self.input.method_calls, [("text", ("one",), {}), ("hotkey", ("Ctrl+C",), {})])

    def test_nonfinite_and_excessive_delays_fail(self):
        for value in ("nan", "inf", "-1", "61", "1e999"):
            with self.subTest(value=value):
                self.assertFalse(self.runner.execute(KeyConfig(kind="delay", value=value)))

    def test_cancel_interrupts_delay_and_prevents_remaining_steps(self):
        started = threading.Event()
        def started_text(value):
            started.set()
        self.input.text.side_effect = started_text
        action = KeyConfig(kind="multi", steps=[
            {"kind": "text", "value": "start"},
            {"kind": "delay", "value": "30"},
            {"kind": "text", "value": "never"},
        ])
        results = []
        thread = threading.Thread(target=lambda: results.append(self.runner.execute(action)))
        thread.start()
        self.assertTrue(started.wait(2))
        self.assertFalse(self.runner.execute(KeyConfig()).success)
        self.runner.cancel()
        thread.join(timeout=2)
        self.assertFalse(thread.is_alive())
        self.assertTrue(results[0].cancelled)
        self.input.text.assert_called_once_with("start")
        # Cancellation affects the active sequence; a new press can run again.
        self.assertTrue(self.runner.execute(KeyConfig()))

    def test_obs_callback_and_failures_are_reported(self):
        obs = Mock()
        self.runner.obs_handler = obs
        key = KeyConfig(kind="obs", obs={"request_type": "ToggleRecord"})
        self.assertTrue(self.runner.execute(key))
        self.assertEqual(obs.call_args.args[0], key)
        obs.side_effect = RuntimeError("OBS unavailable")
        self.assertEqual(self.runner.execute(key).message, "OBS unavailable")


class InputParsingTests(unittest.TestCase):
    def test_hotkey_aliases_and_punctuation(self):
        self.assertEqual(parse_hotkey("Control+Shift+C"), [29, 42, 46])
        self.assertEqual(parse_hotkey("Super+KEY_LEFT"), [125, 105])
        self.assertEqual(parse_hotkey("Ctrl+Plus"), [29, 42, 13])
        self.assertEqual(parse_hotkey("Alt+F4"), [56, 62])

    def test_invalid_hotkeys_fail_before_any_backend_is_created(self):
        backend = LinuxInput()
        with patch.object(backend, "_ensure_backend") as create:
            for value in ("", "Ctrl++", "Ctrl+Unknown", "Ctrl+"):
                with self.assertRaises(ValueError):
                    backend.hotkey(value)
            create.assert_not_called()

    def test_shifted_ascii_mapping(self):
        self.assertEqual(LinuxInput._character_codes("A"), [42, 30])
        self.assertEqual(LinuxInput._character_codes("!"), [42, 2])
        self.assertEqual(LinuxInput._character_codes("?"), [42, 53])
        self.assertEqual(LinuxInput._character_codes("\n"), [28])


if __name__ == "__main__":
    unittest.main()
