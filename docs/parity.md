# Implementation and verification checklist

Status is explicit because a source reconstruction and a verified replacement
are different milestones. Original request: a near-1:1 Linux replacement for
the supplied Windows app, targeting Mirabox N3 USB `6603:1002`, with no original
binaries in the repository and no regional account dependency.

| Area | Implementation | Verification / remaining work |
| --- | --- | --- |
| Local source repository | Created; original Python/Qt source, MIT license, no vendor code/assets/binaries | Editable install, wheel and source builds pass; both archives scanned, with no native/vendor binaries or image/font assets |
| REA and IDA | REA CLI artifact evidence; direct IDA MCP native inspection | REA MCP tools absent; no client configuration changed |
| N3 identification | Exact VID/PID and vendor report descriptor match | Detected attached device; read-only sysfs/USB inspection |
| Familiar native editor | Three panels, N3 diagram with wheels on the right, drag assignment/swap, selection, inspector, search, tray | Offscreen launch and screenshot verified; physical control IDs unchanged |
| Profiles/pages/folders | Create/rename/duplicate/delete, Back, persistence, import/export | Model/UI tests include folder Back, selected-page persistence, duplicate and external-controller reload |
| All 18 N3 bindings | Six LCD, three buttons, three pushes, six knob turns | All 18 codes observed live on V25.293N3.00.004; knob press1/release0 confirmed |
| Wheel defaults | All three: turn left lowers volume, right raises volume, press toggles mute | Version-1 stock bindings migrate once; custom bindings are preserved; regression tests cover both |
| Key images/brightness | Original tiles/custom images, JPEG rendering; BAT/STP transport; brightness command | Six labels visually confirmed upright/in order after clockwise rotation correction; brightness packets transmitted; V3 path remains unverified |
| Keyboard/text/media/launch/URL | Native uinput, clipboard paste, argument-array launches | Virtual keyboard successfully created as the normal desktop user; dispatch tests pass. Clipboard/layout still affect text in target applications. |
| Multi actions/delays | Visual sequence editor, ordered bounded steps, cancellation, navigation | Model/dispatcher/editor tests pass |
| OBS | Native WebSocket v5 identify/auth/request client; form for common operations | Authenticated local fake-server roundtrip and failure handling pass; real OBS not configured |
| Reconnect/background controller | Dedicated I/O thread, device lock, user service, file reload | Live desktop controller launch/exit tested with N3 accessible; config reload tested; no service enabled by default. Unplug-during-upload recovery still needs a dedicated test. |
| Legacy profile imports | Manifest/directory/ZIP; selected known UUIDs; unsupported entries visible | Synthetic fixtures pass; supplied real profiles checked read-only, no action execution |
| Device-dependent language restriction | Original Chinese-device language gate confirmed in IDA, including `6603:1002`; omitted from the replacement | Linux interface stays English when connected. See [language restriction](language-restriction.md). Full UI localization is not implemented. |
| Vendor account/region services | Local actions have no vendor login, activation or store dependency | Core operation uses the device directly |
| Vendor plugins/marketplace/cloud | Not implemented | Windows binary plugins cannot be reused as native Linux plugins |
| Animated key icons and shared key backgrounds | GIF, animated WebP and video; host timing, bounded decoding, changed-key updates, native JPEG frame budget | Decoder/compositor/worker tests pass. After changing the USB connection, a live run completed 308 display batches / 1,549 JPEG tiles without EPROTO or disconnections. User confirmed visible animation and wheel wake restoring labels. Animation runs in the six indexed regions while the controller remains running. |
| Full-panel background | Native 320×240 JPEG via LOG location 1, separate from the 64×64 indexed icons | Completion ACK received live; user confirmed the old wallpaper is gone around the buttons. Animated media uses its first frame for the surrounding backdrop; continuous full-panel playback is unverified. |
| Idle screensaver | Moving clock, selected media or blank display; immediate preview; first dock event wakes without executing its action | Idle timing, animation, input consumption and page restoration tests pass. User confirmed live animated screensaver and wheel wake restoring labels. Host-controlled; no native stored screensaver. |
| Tray installation and login startup | --tray, retained menu, close/minimize to tray, restore existing editor, local autostart installer | KDE Wayland tray detected; tray lifecycle, real secondary launch and desktop entry tests pass. --tray opens the editor if a tray is unavailable. |
| Mouse, sound playback, microphone, UDP | Native uinput pointer, pw-play/ffplay, wpctl, UDP sender | Dispatch tests cover destination, arguments and backends; live audio/input not executed during tests. Per-application audio routing remains absent. |
| Application-driven auto profile switching | Not implemented | Wayland compositor integration requires an explicit backend |
| Firmware updating/device modes | Not implemented | Outside the initial desktop controller implementation |
| Full 1:1 parity | **Incomplete** | The unresolved items above must not be presented as completed |

Root access is needed only for the narrowly scoped udev rule. The user installed
it and reconnected the N3; normal-user HID access is now verified. No password
was requested, recorded, or embedded by the application.

The live capture recorded all 18 distinct control codes, including press/release
pairs and detents in both directions. Capturing did not execute actions. Display
orientation and row order were confirmed by the user after a test update.

Qt 6.12 exposed a process-exit ownership bug: Python signal handlers retained
the application while Qt wrappers were finalized. The launcher now restores
signal handlers, parents its polling timer, and disposes widgets before Python
finalization. Real subprocess launch/screenshot/fast-exit regression tests cover
this path, in addition to the in-process editor tests.
