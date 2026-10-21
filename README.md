# StreamDock Linux

Independent native Linux editor and controller for the **Mirabox N3, USB
`6603:1002`**. The editor uses Qt 6 and a direct Linux `hidraw` transport. It does
not use Wine, the Windows application, or the vendor's native SDK libraries.

This is a working first implementation, **not complete 1:1 feature parity**.
The attached N3 reports `V25.293N3.00.004`; its six LCD labels have been
transferred and visually confirmed upright and in the correct order. All 18
input codes have been captured live. The editor, automated tests, and local
package builds work; see [the checklist](docs/parity.md). V3 dual-device display
behavior is outside the validated hardware scope.

## Run

Python 3.11+ is required. On the development machine, Qt and Pillow are already
installed; `install.sh` reuses system packages in a project virtual environment.

```sh
cd /home/klasnalol/repos/streamdock-linux
./install.sh
./run.sh --preview
```

The installer creates the local virtual environment, a launcher at
`~/.local/bin/streamdock-linux`, and a desktop menu entry. It does not change
system permissions or enable a background service automatically.

For device access, install the narrowly scoped rule and reconnect the N3:

```sh
./install.sh --udev
# Unplug and reconnect the N3, then:
./run.sh --diagnose
./run.sh
```

The rule grants the active desktop user access only to vendor interface `00`
of `6603:1002`; the normal keyboard interface stays with the kernel.
Root authentication is needed only to install that rule. Run the app as your
normal user. Do not run the GUI as root.

Keyboard/media injection uses Python `evdev` and `/dev/uinput` on Wayland or
X11. This machine already grants the current user access to `/dev/uinput`.
On other systems, configure that device's user access separately, or configure
`ydotoold` and install `ydotool`. Unicode text paste uses `wl-copy` on Wayland
(`wl-clipboard` on Fedora) or `xclip` on X11 and replaces the clipboard. Direct
typing without a clipboard tool assumes a US keyboard layout.

## Use

- Create, rename, duplicate, and delete profiles from the left sidebar.
- Edit six LCD keys, three round buttons, three knob presses, and six knob
  turns in the original N3 diagram. Click to edit, double-click to test.
- Drag actions from the right sidebar onto controls; drag controls to swap.
- Use pages and folders, including a Back action. Double-click a page name
  to rename it. **Apply to device** saves and queues the six display images.
- Configure hotkeys, text, application launches, URLs, media, mouse events,
  sound playback, microphone controls, UDP messages, display controls, delays,
  multi-actions, navigation, and OBS Studio actions.
- Choose local static images, GIFs, animated WebP or short videos in **Artwork**.
  Videos require `ffmpeg` and `ffprobe`. Titles render over the selected media.
- **Background / screensaver…** configures a full-panel backdrop, a shared
  animation over the six LCD key regions, and an idle clock, media or blank
  screensaver. **Preview screensaver** starts it immediately. The first dock
  interaction wakes it without running an action.
- All three wheels default to left = volume down, right = volume up, and
  press = mute. The diagram places the wheels on the right of the LCD keys.
  Old stock wheel bindings migrate once; custom bindings are preserved.

Changes save automatically to
`$XDG_CONFIG_HOME/streamdock-linux/config.json` (normally
`~/.config/streamdock-linux/config.json`). JSON export includes profiles and
local image paths; it does not embed image files. Imports add profiles without
running their actions. Legacy `.streamDockProfile` ZIP containers and
`manifest.json` are supported for a documented subset of actions. Foreign
rectangular layouts become multiple six-key pages. Unsupported actions stay
as named empty controls with import notes. Vendor images/plugins are not copied.

Multi-actions have a visual editor with drag-to-reorder steps. OBS actions have
a server/operation/scene/input form. OBS defaults to `ws://127.0.0.1:4455`;
set `STREAMDOCK_OBS_PASSWORD` in the app's environment if OBS authentication is
enabled. UDP actions have a destination/message form. Sound playback needs
`pw-play` or `ffplay`, and microphone controls need WirePlumber's `wpctl`.
Those tools are already available on the development machine.

Closing the editor keeps it in the tray when the desktop supports a tray;
**Ctrl+Q** or the tray's Quit action stops it. No tray means closing quits.
Minimizing also hides to the tray. Clicking the tray icon or launching the app
again restores the existing editor.

```sh
./install.sh --autostart    # Install and start in the tray on future logins
streamdock-linux --tray    # Start in the tray now
./install.sh --no-autostart # Remove login startup
```

The installer uses an absolute launcher path for the desktop menu and login
entry. A desktop without a system tray opens the editor even with `--tray`.
The optional headless service below is an alternative to tray startup.

Media files loop while the controller runs. Decoding is bounded to 600 frames,
60 seconds and 128 MiB per clip; video is sampled at 10 fps. Display updates
are capped at the configured 1–20 fps and may be slower on the device. The
320×240 surrounding backdrop uses the first frame; animated pixels are sent
to the six verified 64×64 key regions. Autonomous firmware animation and native
stored screensavers are not implemented. No vendor artwork is supplied.

## Background controller and diagnostics

```sh
./run.sh --daemon
./run.sh --monitor --seconds 20
./run.sh --knob-press-state 0  # only for firmware using the other press edge
```

Monitor mode reads reports without initialization, device writes, or action
execution. It is useful for checking raw code/state pairs. Public firmware
implementations disagree about the knob press edge. The default is state 1,
verified on this V25 N3; use `--knob-press-state 0` for firmware using state 0.
The normal controller initializes the N3, sets brightness, updates images,
and sends a heartbeat. Reconnection is automatic.

Only one local controller opens the device at a time. If the daemon is running,
the editor saves configuration and the daemon reloads it. Optional user service:

```sh
./install.sh --service
systemctl --user enable --now streamdock-linux
```

The service expects the standard local launcher installed by `install.sh`.
Stop it with `systemctl --user disable --now streamdock-linux`.

## Development and provenance

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v
QT_QPA_PLATFORM=offscreen ./run.sh --preview --seconds 2 \
  --screenshot /tmp/streamdock-linux.png
```

See [protocol observations](docs/protocol.md),
[the packaged feature inventory](docs/feature-inventory.md), and
[REA findings](docs/rea-findings.md). REA CLI supplied static artifact evidence;
IDA MCP supplied native function/decompilation evidence. Original binaries,
PDBs, decompiled listings, extracted JavaScript, fonts, firmware, trademarks,
translations, and vendor images are excluded from this repository. Raw local
research is kept outside it. No regional account, vendor store, activation,
telemetry, or Chinese service is required by this implementation. The original
app's [device-dependent language restriction](docs/language-restriction.md),
including its Chinese-device entry for `6603:1002`, was confirmed in IDA. The
Linux interface stays English and never changes language when a device is
connected. A multilingual UI selector is not yet implemented.

Original project code is MIT licensed. StreamDock and Mirabox identify the
hardware being supported; this is an unaffiliated project. Omitting binaries
alone is not a legal determination about reverse engineering or distribution.
