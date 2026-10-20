# REA inspection of the installed application

Inspection date: 2026-10-21. Scope: the user-selected Windows installation of
StreamDock, with Mirabox N3 hardware identified by the user as USB `6603:1002`.
This document contains original observations and an implementation checklist.
It contains no recovered vendor code, binaries, images, firmware, or translations.

## Evidence and provenance

Complete REA Evidence and any extracted research material remain outside this
repository in `/home/klasnalol/.cache/streamdock-research/`. The cache is local
research material and must not be included in source distributions.

| Evidence | What it establishes | Boundary |
| --- | --- | --- |
| `ev_452918e9f460698502347b6632f4da8c7c950df4e9e53420f47586c532bf1f4c` | REA portable PE resource inspection identifies `StreamDock.exe` as x86-64 PE32+, 45,259,792 bytes, SHA-256 `5ae2d5e34445f612556ccbd37bf8a49c1ef72110b38cdfd64274badcbaa94e05`. | Resource inventory, hashes and file ranges only; opaque payloads do not establish program behavior. |
| `ev_b73f07753258d6f44e6952d92f6c6e3069bf50279d2c8ea2d22c4e08c23e3e2d` | REA inventories `keyboardWeb/page` and finds one inline module script in `index.html`. | This analysis explicitly does not parse that inline JavaScript. Its missing endpoints cannot establish absence. |
| `ev_8dd332673beefb1b749ce8ad98f03c8b350efad7db721f6f0acaeb85f1177921` | REA analyzes two extracted JavaScript sources as inert text: 275,533 visited AST nodes, zero parse failures. | This is a derived artifact, not an unmodified installed tree. One extraction manifest is outside selected source scope; dynamic relationships and incomplete graph coverage remain unknown. No application code was executed. |

The derived JavaScript comes from HTML SHA-256
`21493ea1f65ef794be3fcb0cb0bd5845b01e82a25d151794fe2d30f093dcc740`.
`keyboardWeb-extracted/extraction-manifest.json` in the cache records its source
positions and SHA-256 values. It contains the inline script and a decoded
base64 JavaScript preload link. Extraction used Python's HTML parser, followed
by the supported REA static application analyzer.

## Relevant observations

Ordinary filesystem and JSON inspection, separately from REA Evidence, found
28 bundled plugin manifests declaring 99 actions. All 28 declare a private
host API, and the `plugins` directory contains no JavaScript implementation.
These manifests expose action names and identifiers, not execution semantics.
The cache's `plugin-manifest-inventory.json` records each manifest path and hash.

The action surface includes keyboard shortcuts, shortcut toggles, text insertion,
application and file launching, website opening, sound playback, media and
volume controls, microphone controls, pages, profiles, folders, delays,
multi-actions, brightness and sleep, mouse events, UDP messages, OBS Studio,
and several Windows/macOS-specific integrations. Keypad and knob controllers
are explicitly declared for some actions. This is a parity inventory; the
presence of a declaration does not prove support on a particular N3 revision.

The installation contains Qt 5 Widgets/Core/Gui/Network libraries and a CEF
view library beside its native main executable. Their presence is a packaging
observation. Runtime ownership of individual windows is not established by it.

The updater's device inventory includes multiple N3-related identifiers:
`HSV293N3`, `ZH_HSV293N3`, `MBox-N3V25`, `MBox-N3V25E`, and `MBox-N3V3`.
These identifiers are not a mapping of USB `6603:1002` to a revision. Match the
actual descriptor/protocol before selecting a device layout.

## Important excluded inference

`keyboardWeb` is a separate K1 keyboard configuration surface. Its static model
table lists vendor 26115 (`0x6603`) and products 4117, 4121, 4129, and 4128;
it does not identify N3 product 4098 (`0x1002`). Ordinary source reading shows
a localhost WebSocket bridge on port 18618, but that bridge must not be treated
as the N3 USB protocol. Routes such as `/auth` in this keyboard UI also do not
establish a region restriction in the N3 application.

The initial REA artifact/JavaScript inspection did not establish a language
restriction. After the user clarified the behavior, focused direct IDA MCP
analysis confirmed a Chinese-device language gate in the native connection
path, with `6603:1002` in its device table. See
[device-dependent language restriction](language-restriction.md) for the
specific functions and limits. The independent Linux implementation omits
that gate and operates without vendor accounts, regional services or binaries.

## Tool recovery and limits

REA MCP tools were absent in this session. The installed skill's recovery
procedure was followed without changing client configuration or installing
analysis engines. The version-pinned package's public launcher worked with
Node 22.23.1; npm's executable shim could not resolve either advertised command.
`doctor --client codex --json` reported aligned Codex registration but could
not establish an active MCP connection. The direct CLI therefore supplied
the actual REA Evidence above.

REA's doctor reported its own IDA provider registration unavailable. This is
separate from the direct IDA MCP plugin used elsewhere in the investigation.
No native REA decompilation, application execution, live USB capture, firmware
update, or recovered-code reuse occurred in this inspection.

## Outstanding evidence needed for near-complete parity

- Corroborate each N3 packet field, image transfer chunk, input event and
  controller index against the target revision and a live device.
- Validate live brightness, sleep, redraw and reconnect behavior.
- Compare the native action editor and profile behavior with the independent
  UI, including knobs, touch controls and any device-specific paging.
- Treat store, cloud integrations and third-party plugin compatibility as
  separate features with their own implementation and licensing decisions.

This inspection is complete within the stated static scope. It does not
establish full application parity or hardware validation.
