# N3 protocol observations

Scope: installed StreamDock 3.10.205.0918, its `SDLibrary1.dll`, and the attached
USB `6603:1002`. These are original interoperability notes, not recovered code.
Inspection date: 2026-10-21. Static facts do not establish a successful transfer.

## Target and evidence

| Evidence | Identity / scope |
| --- | --- |
| USB-01 | `lsusb -v -d 6603:1002` and sysfs report descriptor: interface 0, interrupt IN `0x82` max 512, OUT `0x03` max 1024; vendor usage pages `0xffa0`/`0xffa1`; no numbered reports. Interface 1 is an ordinary boot keyboard. |
| IDA-SD-01 | `SDLibrary1.dll` SHA-256 `840e2109aa76c33c7b405f0b2e3762a6c0256fa0daa915aebac25c0f3be778ca`; PDB names matched by IDA. |
| IDA-MAIN-01 | `StreamDock.exe` SHA-256 `5ae2d5e34445f612556ccbd37bf8a49c1ef72110b38cdfd64274badcbaa94e05`; named native image/model functions. |
| SDK-01 | Primary public [N3 Python definition](https://github.com/MiraboxSpace/StreamDock-Device-SDK/blob/main/Python-SDK/src/StreamDock/Devices/StreamDockN3.py) and [N3V25 C++ definition](https://github.com/MiraboxSpace/StreamDock-Device-SDK/blob/main/CPP-SDK/src/HotspotDevice/StreamDockN3V25/streamdockN3V25.cpp), consulted as protocol/model corroboration. No SDK code or binary is vendored. |

IDA was accessed through the requested direct IDA MCP plugin. Full native
outputs remain in the private local research cache outside this repository.
REA artifact Evidence IDs are listed in [rea-findings.md](rea-findings.md).

## Wire records implemented

Linux `hidraw` writes contain **one leading zero report number followed by
1024 payload bytes**. This zero is a host API framing byte; it is not part of
the USB data below. Zero-pad the remaining payload. Reads have 512 payload
bytes and no report-number prefix for this descriptor.

| Operation | Payload fields | Native evidence |
| --- | --- | --- |
| Handshake | bytes 0–2 `HAN` | `SDDevice::sendHandshakePack` at `0x180025050` |
| Common command | bytes 0–2 `CRT`, bytes 3–4 zero, token starts at byte 5 | Named functions below |
| Heartbeat | token `CONNECT` | `sendHeartbeatPack` at `0x180025190` |
| Brightness | token `LIG`, byte 10 = percent 0–100 | `sendAdjustBrightnessPack` at `0x180023e80` |
| Screen off | token `HAN` after the `CRT` prefix | `sendScreenOffPack` at `0x1800263e0` |
| Wake | token `DIS` | `sendWakeUpScreenPack` at `0x180027960` |
| Version query | token `VER` | `sendGetHardwareFirmwareVersion` at `0x180024ea0` |
| Legacy icon header | token `BAT`, bytes 10–11 JPEG size big-endian 16-bit, byte 12 one-based image index | `sendPicSizeCommand` at `0x1800258d0` |
| Legacy icon body | Raw JPEG in 1024-byte chunks, final chunk zero-padded | `writeDataToHidDevice` at `0x1800289d0`, wired branch; output via `writeData` at `0x180028470` |
| Finish image batch | token `STP` | `getFinishCommand` at `0x18001db90` |
| Full-panel background | `LOG`, bytes 8–11 big-endian 32-bit JPEG size, byte 12 = 1; 1024-byte chunks, completion ACK, then `STP` | Original N3V25 logo/background branch and SDK transport; see [animation notes](animation-protocol.md) |

Six indexed LCD image slots are exposed. Generated images are 64×64 JPEG, rotated
90 degrees clockwise (`Pillow.rotate(-90)`). The public SDK's N3V25 definition
agrees on the size/angle; the Windows main encoder's `MBox-N3 ` branch selects
JPEG and +90 in Qt's coordinate system. [Qt rotation](https://doc.qt.io/qt-6/qtransform.html#rotate)
and [Pillow rotation](https://pillow.readthedocs.io/en/stable/reference/Image.html#PIL.Image.Image.rotate)
have opposite signs for image/display coordinates; a direct +90 Pillow port
was corrected after the first physical display check.
Its trailing-space UUID maps to the display label `MBox N3V25`. The separate
non-trailing UUID and V3 dual-device path need live validation. The USB product
ID alone does not resolve this distinction.

The native library also has a `DRA` rectangle header with 24-bit length and
16-bit dimensions/coordinates, background/video formats, settings packets,
ACK waits, wireless retries, and firmware update paths. These are **not**
implicitly treated as N3 display support. The project does not flash firmware
or send inferred update commands. The initial BAT transfer's 2 ms pacing is a
host implementation choice; it has not been measured as a hardware requirement.

The full 320×240 panel is a separate background layer. A clockwise-rotated
240×320 black JPEG uploaded via `LOG` location 1 received a completion ACK, and
the user confirmed that the previous wallpaper was gone around the icons.
The controller initializes that layer and waits for completion before restoring
the indexed icons; input received while waiting is deferred rather than lost.
It updates the stored backdrop on scene/idle changes, not on each key animation
frame. Firmware places the indexed icons; their exact panel coordinates remain
unestablished, so the host does not invent coordinates for them.

Live repeated animation transfers initially returned Linux `EPROTO`. Slower
pacing and alternative JPEG encodings did not resolve it. This is a USB transfer
failure, not a Python exception crash. The kernel documents possible bit-stuff,
response and hardware/cable causes; it does not identify a unique cause from
this code. See [Linux USB errors](https://docs.kernel.org/driver-api/usb/error-codes.html).
After the user changed the connection, the N3 appeared directly on another USB
controller (`usb-0000:0c:00.0-2/input0`). A 45-second run completed 308 display
batches / 1,549 JPEG tiles with no EPROTO or disconnections, including successful
full-panel background and screensaver acknowledgments. This supports a problem
with the previous connection; it does not isolate cable, power or host-controller
behavior. A GET_REPORT firmware query timed out on this connection, but normal
initialization and image uploads proceeded successfully.
The user confirmed visible animation, the idle screensaver, and restoration of
the key labels after turning a wheel. Test controls had no action assignments.
The original test fixture intentionally assigned a color-cycling animation to
Copy; this continued after waking as configured. That test-only assignment was
then removed. The user's saved Copy key has no animated artwork.

## Input records

`SDDevice::readDataFromHidDevice` at `0x180021c90` checks `ACK` at payload bytes
0–2 and `OK` at 5–6, then passes code byte 9 and state byte 10 to its event
handler. Firmware replies, upload acknowledgments with code 0, and unknown
codes must not execute user actions. A `HANDLER` reply requests another `HAN`.

| Physical input | Hardware codes | Local binding indices |
| --- | --- | --- |
| Six LCD keys, row-major | `01` through `06` | 0–5 |
| Three round buttons | `25`, `30`, `31` | 6–8 |
| Bottom-left, bottom-right, top knob press | `33`, `34`, `35` | 9–11 |
| Knob 1 left/right | `90`, `91` | 12–13 |
| Knob 2 left/right | `60`, `61` | 14–15 |
| Knob 3 left/right | `50`, `51` | 16–17 |

SDK-01 agrees on these codes. Its Python decoder uses state 1 for knob press;
the C++ dispatcher uses state 0. The independent decoder selects one explicit
convention via `--knob-press-state` and preserves raw state. It never treats
both edges as presses. LCD/round buttons use state 1 press, 0/2 release.
Rotation events are discrete detents. The target's observed knob sequence is
state 1 (press), followed by state 0 (release), so state 1 is now the default.

## Verification boundary

The local unit tests use independently constructed synthetic packet fixtures
and exercise report sizes, offsets, chunk boundaries, code mappings, and edge
selection. Device enumeration matches the real N3 descriptor read-only.
Neither synthetic fixtures nor IDA pseudocode alone prove live behavior.

## Live V25 N3 verification

After the user installed the udev rule and reconnected the device, a read-only
`HIDIOCGINPUT(513)` GET_REPORT returned firmware `V25.293N3.00.004`. This control
read includes a leading report number, unlike interrupt reads. The library's
VER interrupt command did not return a version reply during the bounded probe;
the firmware read therefore uses the control ioctl.

Six `BAT` JPEG transfers followed by `STP` updated the display. The user
confirmed upright labels in row-major order after the clockwise rotation fix:
Copy/Paste/Undo on top, Redo/Browser/Files below. A passive input capture then
observed all codes in the table: states 1 then 0 for all 12 pressable controls,
state 0 for each rotary detent. Raw captures remain outside the repository;
there was no action execution during capture. The tests preserve packet/state
facts as independent fixtures, without original app code or assets.
