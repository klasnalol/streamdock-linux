# Animation and screensaver interoperability notes

Inspected 2026-10-21 using the supplied Windows application and the requested
direct IDA MCP plugin. These are original protocol observations, not recovered
implementation code. The original executables, decompilation listings, and
research assets remain outside the repository. No vendor program, firmware,
or device command was executed for this inspection.

The target is the attached USB `6603:1002`, previously observed as firmware
`V25.293N3.00.004`. Its confirmed image path is six independently addressed
64×64 JPEG images, rotated clockwise, using `BAT` and `STP`; see
[protocol.md](protocol.md). A generic library command does not establish support
on that firmware.

## Evidence

| Reference | Artifact and function | Scope |
| --- | --- | --- |
| ANIM-01 | `SDLibrary1.dll`, `SDDevice::sendLogoSizeCommand`, `0x1800254e0` | Generic `LOG` upload header. |
| ANIM-02 | Same library, `SDDevice::sendGIFToJPGInfo`, `0x180024a60` | Alternate `LOG` header with a frame identifier. |
| ANIM-03 | Same library, `SDDevice::writeDataToHidDevice`, `0x1800289d0`; `ImageStruct` constructor, `0x180015080` | Wired upload dispatch, padding, and ACK timeout defaults. |
| ANIM-04 | Same library, `DataFormatConversion::gifToBin`, `0x180003f30`; `imageToBin`, `0x1800042a0` | Raw frame conversion and concatenation. |
| ANIM-05 | `StreamDock.exe`, `SDGifDisplayUpdateWindow::startUpload`, `0x140270fa0`; `SDScreensaverUpdateWindow::startUpload`, `0x140364580` | Upload window model restrictions and format selection. |
| ANIM-06 | Same executable, `SDDeviceDisplayWidget::constructImageData_BackGround`, `0x14022d820`; `SendData2Dev_BackGround`, `0x1402239f0` | Generic background rectangle command and two-part transfer. |
| ANIM-07 | Same library, `SDDevice::getSecondaryScreenPicInfo`, `0x18001eb80` | Separate embedded `DRA`/video records. |
| ANIM-08 | Same executable, `SDActionCanvasLabel::tryToStartMotionGraphMovie`, `0x140167ae0` and `0x1401684b0`; `sendThisPixmap`, `0x14015c000` | Host QMovie/timer animation and ordinary image sending exist in the original app. |
| ANIM-09 | Same executable, `SDSetting::changedLogo`, `0x14037c6f0`, N3V25 JPEG branch `0x1403839bd` | The separate native full-display image path selects JPEG, quality 100, and 90° rotation for `MBox-N3 `, with location initially 1 and a finish command. |
| ANIM-10 | Same executable, `Utilities::getDeviceSize`, `0x140438120`; `SDActionCanvasLabel::getThisImageDataStruct`, `0x140133800`; `Utilities::getImageByteArrayData`, `0x14043bcb0` | N3V25 images are 64×64; animated key JPEGs have a 3000-byte encoding target and ordinary static keys a 9000-byte target. |
| SDK-NATIVE-01 | Public SDK `libtransport.so`, SHA-256 `94ebce805493f3f45aa9dd3f49c0606a8e639ee1aec825aa27214697435033a1` | Statically analyzed with IDA; SDK report framing and generic background transfer corroboration. Never loaded or executed. |

Artifact identities and previously retained REA Evidence IDs are in
[rea-findings.md](rea-findings.md) and [protocol.md](protocol.md). REA MCP was
unavailable; existing REA CLI artifact findings were reused. The direct IDA
MCP session was opened against each original input binary. Oversized outputs
were retrieved once from the tool's local retained-output URL and stored in
the private research cache.

SDK-NATIVE-01 came from the primary
[Mirabox SDK repository at pinned commit `7f0d47f`](https://github.com/MiraboxSpace/StreamDock-Device-SDK/blob/7f0d47fe91033b0883edf29b574a6c74ea9bed00/CPP-SDK/src/Transport/TransportDLL/libtransport.so).
Its binary and decompilation are retained only in the private cache. The
[N3V25 model](https://github.com/MiraboxSpace/StreamDock-Device-SDK/blob/7f0d47fe91033b0883edf29b574a6c74ea9bed00/CPP-SDK/src/HotspotDevice/StreamDockN3V25/streamdockN3V25.cpp)
declares a 320×240 background canvas and clockwise 90° image orientation.

## Native upload observations

Offsets below exclude the leading report number used by the host HID API.
`LOG` records are zero-padded to the device's output report size.

| Field | Generic LOG upload | GIF-to-JPEG upload variant |
| --- | --- | --- |
| 0–2 | ASCII `CRT` | ASCII `CRT` |
| 3 | Zero | `imageCount`, one byte |
| 4 | Zero | `ff` |
| 5–7 | ASCII `LOG` | ASCII `LOG` |
| 8–11 | Data length, big-endian 32-bit | Data length, big-endian 32-bit |
| 12 | Location argument, one byte | Zero |

In the wired library path, logo/screensaver/GIF uploads send the size header,
wait up to 3 seconds for a size acknowledgment, then write the raw body in
1024-byte chunks with final zero padding. Completion waits default to 20
seconds for a logo or screensaver and 300 seconds for `SDGif`. Timeout paths
can retry. A size-ACK timeout is logged and does not itself abort the vendor
body transfer. These are host-library behaviors, not measured requirements.

The GIF-to-JPEG variant sends a per-frame size record without the same initial
size-ACK wait. Its ordinary frame ACK timeout defaults to 3 seconds; its final
frame timeout defaults to 5 seconds. The `waitForACK` field selects the final
frame case. Exact reply matching and its supported device models remain
unestablished here; this variant must not be treated as a working N3 protocol.

There is stronger N3V25 evidence for a **static full-display JPEG** than for
native GIF playback: ANIM-09's distinct `changedLogo` branch explicitly
recognizes `MBox-N3 `, rotates the image 90° and encodes JPEG. This is separate
from the GIF/screensaver upload window model restrictions below. SDK-NATIVE-01
also uses `LOG`, location 1, for both `setBackgroundBitmap` at `0x1b420` and
`setBackgroundImgStream` at `0x1b900`. The method name “bitmap” does not itself
mean the wire body is uncompressed pixels: the SDK model's default background
encoder is JPEG, and `StreamDock::setBackgroundImgStream` chooses the transport
method using the dual-device feature flag.

The SDK sequence differs from the Windows library: it queues the `LOG`
header, raw chunks, and one reserved input read after the body, without a
separate header-ACK wait. `setBackgroundBitmap` defaults that final read to
3000 ms. The SDK regards any nonempty reserved read as success, without
validating an ACK token in that function; it must not serve as an exact ACK
matcher. Its `TransportSession::transact` at `0x1fa40` prepends the report
number and resizes each output to the configured 1025 bytes. `hid_write` at
`0x22f60` uses an ordinary Linux file-descriptor write, with no alternate
libusb chunk transport. `setKeyBitmap` at `0x1af80` queues indexed `BAT`
records and raw chunks without per-key ACK waits or inter-chunk sleeps.

The old full-display GIF uploader decodes a GIF on the host, limits it to 30
frames, rotates each image, converts it to Qt format 7 (16-bit RGB565), and
concatenates scanline pixel words without per-frame GIF metadata. It uploads
that data as `SDGif`, location 1, followed by the usual finish command. Pixel
words are appended in Windows host memory order. Original GIF frame durations
are not encoded by this conversion. This is not an upload of a GIF container.

The inspected full-display GIF and screensaver upload windows select other
named device models; their inspected model branches do not include the N3 or
N3V25 identifiers. This is evidence about those application paths, not proof
that all N3 firmware lacks an undocumented native facility. The current public
SDK's N3V25 model also disables background-GIF support, but its firmware-string
matching differs from the attached device's observed string, so that flag
alone is insufficient to identify this firmware's capabilities.

## Background records are a separate protocol

ANIM-06 constructs a 23-byte background rectangle header, then queues the
encoded image separately after a 50 ms delay. The second record requests an
ACK. This delay is an application behavior, not a measured device minimum.

| Payload offset | Meaning |
| --- | --- |
| 0–2 | ASCII `CRT` |
| 3–4 | Zero |
| 5–9 | ASCII `BGPIC` |
| 10–13 | Encoded image byte count, big-endian 32-bit |
| 14–15 | X, big-endian 16-bit |
| 16–17 | Y, big-endian 16-bit |
| 18–19 | Source image width, big-endian 16-bit |
| 20–21 | Source image height, big-endian 16-bit |
| 22 | Area selector: 1 for top; 2 for bottom |

The generic non-touchbar image encoder uses JPEG: 270° rotation and quality 60
for the L3/M3E/VSDM3 branch, otherwise 180° with quality 60, except D8 quality
40. This does not establish a background rotation for N3. The touchbar branch
uses PNG and appends an additional `ff` byte. `BGPIC` was not established as an
N3V25 command, and the original general background update paths did not yield
an N3-specific branch in this bounded inspection.

ANIM-07 is another format: a 32-byte embedded `CRT`/`DRA` prefix has its total
length at bytes 8–11, image index at 12, width at 13–14, height at 15–16,
X at 17–18, and Y at 19–20, all multi-byte fields big-endian. The corresponding
video path uses a 1024-byte `M_V` prefix. Neither format was verified for N3V25.
Their names and generic existence must not substitute for hardware evidence.

## Implementation recommendation and limits

Use the native full-display JPEG path to establish the panel background, then
overlay indexed key images with `BAT`. The observed original wallpaper around
64×64 icons cannot be cleared by changing only those six icon images. Treat
whole-panel transfer and indexed icon transfer as distinct operations. In the
current investigation the controller obtained a completion `ACK`/`OK` after
uploading an independently generated black 320×240 canvas, clockwise-rotated
to a 240×320 JPEG, via `LOG` location 1. This establishes that bounded transfer;
continuous playback and visible placement still require separate validation.

For host-rendered key animation, ANIM-10 requests a 3000-byte JPEG target and
the encoder lowers quality in steps of two to meet that target. Static images
request 9000 bytes. These are useful compatibility bounds; their presence in
host code does not prove that exceeding 3000 bytes causes a firmware failure.
The original fallback can still return an oversized image after logging if
its final conversion fails to fit. Do not truncate encoded JPEG bytes to
enforce a limit.

`BAT` carries an image index and byte length, with no X/Y rectangle. The host
does not provide its placement. `Utilities::getDeviceSize` specifically returns
64×64 for the trailing-space N3V25 identifier and 60×60 for the older
non-trailing N3 identifier. The original editor's 76×76 widgets with spacing
20 are UI geometry, not LCD pixel coordinates. Exact indexed-icon rectangles
within the full 320×240 canvas were not established from these host artifacts;
do not stretch a contiguous 192×128 key grid over it and claim exact hardware
alignment.

Host playback requires the controller process to remain running. A background
spanning the six keys does not establish control of pixels outside those six
regions unless sent using the separate whole-panel operation. Autonomous
firmware animation, native stored screensavers, maximum sustainable animation
rate, and exact native upload ACK semantics remain unverified on
`V25.293N3.00.004`.
