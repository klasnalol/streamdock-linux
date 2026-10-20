# StreamDock packaged feature inventory

This is an original interoperability report based on read-only inspection of the
operator-supplied Windows installation and its existing Wine configuration.
No vendor source, images, fonts, libraries, executable files, or plugin packages
are included here. Interface identifiers and field names below describe data
needed for compatibility. This report is not a legal conclusion about a release.

## Scope and evidence

Observed on 2026-10-21. `APP` means the supplied installation directory,
`/home/klasnalol/Games/mirabox/drive_c/Program Files (x86)/StreamDock`.
`USER` means its existing Wine roaming directory,
`/home/klasnalol/Games/mirabox/drive_c/users/steamuser/AppData/Roaming/HotSpot/StreamDock`.
Absolute paths are provenance only and must not become application defaults.

| Evidence ID | Read-only source | What it supports |
| --- | --- | --- |
| FI-01 | `APP/Guidance/01english.gif`, `02english.gif` | Native editor appearance and arrangement, scene sidebar, action browser, property inspector |
| FI-02 | `APP/Guidance/用户指引.txt` | Drag-and-drop assignment, multiple selection, copy/paste between scenes and pages, scene ordering, application binding, marketplace and tutorials |
| FI-03 | The 28 `APP/plugins/*/manifest.json` files | Names, action UUIDs, controller restrictions and declared capabilities of native actions |
| FI-04 | The 24 `APP/defaultData/defaultPlugins/*/manifest.json` files | Bundled external plugin inventory, launch paths and supported OS declarations |
| FI-05 | Five `USER/profiles/*.sdProfile/manifest.json` files | Saved scene/page/action/state format and sample settings |
| FI-06 | `USER/defaultData/defaultProfiles/293S/en/*.streamDockProfile` | ZIP profile interchange container and its internal paths |
| FI-07 | `USER/config/DataCache.db` schema and `StreamDockConfig.ini` key inventory | Configuration boundaries and storage role; secret values were not inspected |
| FI-08 | `APP/keyboardWeb/page/index.html`, `version.json` | Separate embedded keyboard configuration frontend, single-file Vue build |
| FI-09 | `APP/defaultData/defaultPluginsCache.json` | Device-specific plugin recommendations and remote package references |
| FI-10 | Memo and audio-switch plugin static bridge helpers | Stream Deck-style WebSocket registration/event vocabulary |

This worker used filesystem and format-aware Python inspection. REA/IDA native
analysis is tracked separately by the main investigation. No running editor was
interacted with, no profile was executed, no website was requested, and no device
state was changed for these findings. A packaged tutorial is a screenshot of a
shipped workflow, not proof of the current live application's behavior.

Stable identities for selected evidence:

- FI-01 `01english.gif`: SHA-256 `637558c81a315917acbe68e1477442b1370587ec13068e65f24e6e560fc0f77a`.
- FI-01 `02english.gif`: SHA-256 `316c5e70ee3d26dbd5aa0e1be09057d43fd3bb8a43f4e7425a6ee316d41b1708`.
- FI-02 text: SHA-256 `00ac8da4926ce256445ab3e33bac48df361bf8a8a52fe03dd8067fea922b6be0`.
- FI-09 cache: SHA-256 `b59cca52a87cee213b6aee4543731120b72cdde6e9eba611871cc53732d3a656`.
- FI-08 version metadata: SHA-256 `57ed5bb3ea84b16992c7dae771c9d9efa9308963ac00fbc33d32135b61c4e837`.
- FI-05 Tutorial Guide manifest: SHA-256 `4871a97fcbe5cd50ddcd42ff7fa3292926a6f1018cf9b36817c6df3e7b69dde2`.

## Editor layout and interaction

FI-01 depicts a 1200 by 800 dark Qt-style editor. Approximate proportions are
useful for a familiar independent interface, without copying its art:

- Left sidebar: about 200 pixels wide. Small top toolbar; scene list; add,
  remove and scene-management controls; device selector and device silhouette
  preview below the list.
- Main editor: device control diagram above a centered numbered page strip and
  an add-page control. The selected key has a blue outline.
- Main lower panel: property inspector. It shows the action's group/name, an
  image preview, a title field, action-specific settings and a delete control.
  With no selection it asks the user to select a control.
- Right sidebar: about 260 pixels wide. Search field, key/knob tabs, expandable
  action categories, scrollable action rows and support links at the bottom.
- Extra top controls concern notifications, marketplace and account access.

The tutorial device drawing has ten keys, a secondary strip and four knobs.
That is evidence for a different model's editor, **not N3 geometry**. N3 control
count, button order and image dimensions must come from device/protocol evidence.
A Linux reconstruction can preserve the three-panel workflow while generating
its own device diagram, glyphs, icons and text styles.

FI-02 documents assigning an action by dragging it from the right sidebar to the
device, selecting/copying multiple controls, pasting between pages/scenes, scene
creation/deletion/reordering and binding scenes to applications for automatic
switching. The tutorial also describes a marketplace, community links and video
help. It does not establish edge cases such as drag conflict resolution,
unsaved-change handling or focus-switch precedence.

## Saved profile and import format

The five existing scenes are Tutorial Guide, Windows Controller, Favorite Web,
Info. Board and Music Console. All report `DeviceUUID = StreamDock[293S]` and
`DeviceModel = 20GBA9901`; none is an N3 profile. Their coordinate bounds are
`0,0` through `5,2`, meaning six columns and three rows. Do not silently use those
bounds as the N3 model definition.

A saved profile is a directory named `<identifier>.sdProfile` with a JSON
`manifest.json`. Top-level fields observed in FI-05:

| Field | Observed type / interpretation |
| --- | --- |
| `Name` | Scene label |
| `Version` | String, observed `1.0` |
| `DeviceUUID` | Application's device-family identifier |
| `DeviceModel` | Model identifier string |
| `DeviceSerialNumber` | String; samples were empty |
| `AppIdentifier` | Application binding string; empty and `*` observed |
| `AppIdentifier0`, `AppIdentifier1`, `AppIdentifier2` | Additional binding slots present in one manifest; meaning not independently verified |
| `Actions` | Object keyed by comma-separated coordinate `x,y` |
| `Pages` | Object with `Current` profile-directory name and `Pages` array of profile-directory names |

Every sampled `Pages.Pages` array has one entry, so multi-page serialization
and navigation beyond those declarations are not confirmed by these samples.
Nested `profiles/<id>.sdProfile/manifest.json` files also exist. The sampled
nested manifests were almost empty and do not demonstrate folder-navigation
settings or a populated nested page.

An action instance in `Actions` has:

| Field | Observed type / interpretation |
| --- | --- |
| `ActionID` | Per-instance identifier string |
| `UUID` | Action type identifier, independent from display name |
| `Name` | Action display name, sometimes localized |
| `Controller` | Empty string or `Keypad` in the samples; manifests also declare `Knob` and `SecondaryScreen` |
| `Settings` | Action-specific object |
| `SoftwareSettings` | Optional extra host/plugin data; present on weather/calendar instances |
| `State` | Numeric selected state index |
| `States` | Array of image/title appearance objects |

Observed state keys: `Image`, `Title`, `ShowTitle`, `TitleAlignment`,
`TitleColor`, `FontFamily`, `FontSize`, `FontStyle`, `FontUnderline`.
`FontSize` is sometimes numeric and sometimes a string. Alignment values
include `top`, `middle`, `bottom`. An image reference may be an opaque filename,
a relative path, or a vendor resource name with no extension. Multiple states
can be present even on a single logical media action; state count alone does
not imply a toggle action.

Profile assets occur at `Images/<name>.png` and
`<coordinate>/CustomImages/state0.png`. Relative resource references such as
`Images/btn_media_play_pause` also name built-in assets that are not present in
the exported profile. An independent renderer needs a fallback icon for those
references. Original vendor assets should not be redistributed.

FI-06 `.streamDockProfile` files are ordinary ZIP archives, with a root
`manifest.json`, optional `Images/`, optional per-coordinate `CustomImages/`,
and nested `profiles/<id>.sdProfile/manifest.json` members. They do not always
contain an enclosing top-level directory. A safe importer should support this
root layout, limit archive sizes/member counts, reject paths outside the import
directory and retain unsupported actions as visible placeholders. ZIP presence
does not make imported plugin executables safe to run automatically.

### Settings observed in existing profiles

| Action UUID suffix after `com.hotspot.streamdock.` | Settings observed |
| --- | --- |
| `system.website` | `path`, `openInBrowser`, optional `browser` |
| `system.open` | `path` |
| `system.hotkey` | `VKeyCode`, `QTKeyCode`, `NativeCode`, `KeyModifiers`; booleans `KeyCmd`, `KeyCtrl`, `KeyOption`, `KeyShift`, `RKeyCmd`, `RKeyCtrl`, `RKeyOption`, `RKeyShift`; optional `Hotkeys` array and `Coalesce` |
| `system.multimedia` | `actionIdx` |
| `device.brightness` | `actionIdx` |
| `profile.rotate` | `DeviceUUID`, `ProfileUUID` |
| `memo.action1`, `memo.action2` | Empty object in the samples |

Hotkeys are platform-dependent. `VKeyCode` follows Windows virtual-key values
in these samples; `NativeCode` and `QTKeyCode` may be `-1`. Linux import needs an
explicit conversion table and a report for unknown values. Importing the label
alone would silently lose the intended shortcut. Right/left modifiers also
need an explicit policy.

Media `actionIdx` candidates inferred from the ordered `States.Image` names:
0 previous track, 1 play/pause, 2 next track, 3 stop, 4 mute, 5 volume up,
6 volume down, 7/8 display brightness up/down, 9/10 contrast up/down,
11 eject, 12 video mirror, 13 fast forward, 14 rewind, 15/16 keyboard brightness
up/down, 17 keyboard backlight. This is static inference; the host's dispatch
was not executed to confirm the indices.

Extra plugin examples use their own namespaces: world clock settings include
`zone`, `title`, `theme` and `select`; timer/countdown settings include durations
and sound references; calendar has a theme selector and nested title parameters;
weather stores selected city, provider IDs, display options and localization.
Those schemas are plugin data, not core N3 protocol requirements.

## Native action inventory

FI-03 declares these families. Presence in a manifest establishes a declared
feature, not successful Linux execution.

| Family | Declared actions / constraints |
| --- | --- |
| Device | Brightness, display sleep; separate K1 Pro LED controls are model-specific |
| Scenes and folders | Scene shift; create folder; return to parent |
| Pages | Previous, next, go to, indicator; knob page change |
| System | Website, open app/file/folder, open applications, close application, hotkey, hotkey switch, super hotkey, text, password |
| Pointer | Mouse events on keys and knobs |
| Media and sound | Media controls, knob system volume, play audio, stop audio |
| Automation | Multi-action sequence, action carousel, action cycle, knob wheel/trigger groups and delay |
| Quick controls | Sleep, screen switching, speech recognition, desktop, mute/volume, microphone |
| Quick tools | Calculator, emoji, mail, music, homepage, notification, task manager, control panel, search |
| Browser | Back, forward, refresh, bookmark |
| OBS | Recording, streaming, virtual camera, scenes, source visibility, mixer, studio mode, screenshots, transitions |
| Network | UDP action |
| External integrations | vMix shortcuts; YouTube chat/viewer count |
| Other controllers | Knob action group; secondary-screen text; macOS touch-bar shortcuts |

Manifest `PrivateAPI: true` means the host implements many built-in actions;
copying only their manifests would not provide functionality. Delay declares
that it only belongs inside a multi-action. Several navigation/multi-action
controls explicitly disallow nesting inside another multi-action. Controller
restrictions should filter the action browser and assignment targets.

The newer bundled OBS plugin (FI-04) additionally declares pause-recording,
chapter markers, replay buffer/start/save, scene collections, OBS profiles,
media-source controls, filters and scene transitions. Its presence alongside
older native OBS manifests means both identifier families may appear in user
profiles; they must not be assumed identical.

## Bundled plugin and embedded-web boundaries

FI-04 includes clocks, calendar, timers, weather, notes/to-do, Spotify, OBS,
audio-device switching, music-spectrum/VU panels, clocks with themed media
panels, screensavers, emoji/emoticons, a small game, paint effects, ETS2 and
Premiere shortcuts. Some are HTML plugins; some launch Node.js; one audio
switching plugin launches a Windows `.exe`. Their manifests advertise macOS
and Windows support, with no Linux declaration. A host-compatible WebSocket
API would not make platform-specific subprocesses or native addons portable.

FI-10 exposes Stream Deck-style bridge names `connectElgatoStreamDeckSocket`
and `connectSocket`, registrations `registerPlugin` and
`registerPropertyInspector`, and commands such as `setTitle`, `setImage`,
`setState`, `setSettings`, `openUrl`, `sendToPlugin`,
`sendToPropertyInspector`, and `switchToProfile`. Compatibility with this
vocabulary is a future host feature. This inspection did not verify complete
event payloads, registration order, authentication, reconnect behavior,
knob/strip event formats or binary-plugin compatibility.

FI-08 is a separate single-file keyboard configurator, version `1.0.36`, build
metadata `2026-08-03T08:33:40.887Z`. Its embedded Vue and keyboard-specific
frontend should not be confused with the native StreamDock key editor or
copied as the reconstruction's UI.

FI-07 SQLite schema has a device/serial table, a per-device profile table and
an OBS connection table with host, port, password and availability fields.
Only schema was read. OBS passwords, browser cookies and cached credentials
must not enter the repository. The INI contains current-device/profile,
language, sleep-time, application-state and other model-specific settings.
An independent app should keep its own configuration under Linux XDG paths.

## Region and online-service boundary

FI-09 has device-specific plugin recommendations with remote package locations,
including a China-region object-storage hostname. The native manifests and
user-guide links also point at regional/vendor websites. These facts do not
prove a firmware region lock, account entitlement requirement or a local HID
protocol restriction.

A later focused native inspection, after the user's clarification, did confirm
a software language restriction: the connection path checks a Chinese-device
table containing `6603:1002` and requires a Chinese UI language for that branch.
This separate evidence is recorded in
[language-restriction.md](language-restriction.md). The Linux replacement omits
the gate and retains its English interface when the N3 connects.

The Linux host can use an offline, account-free model, detect the requested
`6603:1002` USB device locally, offer local profile editing and allow local
assets without requiring marketplace login or a vendor region check. Those are
independent design choices. Any actual firmware or protocol restriction must
be documented from separate native/device evidence. No marketplace account,
paid content entitlement or authentication mechanism was modified by this
inspection.

## Parity checklist and priorities

These are requirements derived from the observed app, not claims that the
current implementation has completed them.

| Priority | Requirement | Evidence / remaining check |
| --- | --- | --- |
| P0 | N3 discovery, model identification, reconnect and disconnect handling | Separate native/device protocol investigation |
| P0 | Correct N3 key geometry, images, brightness and input events | Separate native/device protocol investigation; tutorial geometry is another model |
| P0 | Three-panel editor with selectable controls and property editing | FI-01 |
| P0 | Working local command/app launch, URL, text, shortcuts, media controls | FI-03; verify each Linux backend and permission failure |
| P0 | Save/reload scenes and pages with atomic writes | FI-05; independent schema can be used internally |
| P0 | Offline operation without vendor account/region prerequisites | Independent design decision |
| P1 | Add/delete/reorder scenes, add/delete pages, folders and navigation | FI-02/FI-03; populated nested-folder schema still unknown |
| P1 | Original generated icons, custom local images, title styles | FI-01/FI-05; device output sizes from protocol |
| P1 | Searchable categorized action browser with drag assignment | FI-01/FI-02 |
| P1 | Copy/paste, multiple selection and undo | Copy/paste/multiple selection FI-02; undo is a design addition unless separately evidenced |
| P1 | Import `.sdProfile` directories/manifests and `.streamDockProfile` ZIPs | FI-05/FI-06; visible report for unsupported UUIDs and platform keys |
| P1 | Soundboard, multi-action sequences/cycles and delay | FI-03; exact legacy settings for multi-actions not observed |
| P1 | Application-bound scene switching | FI-02; Linux compositor-specific behavior requires testing |
| P1 | Local brightness/sleep settings and tray/background operation | Brightness/sleep FI-03/FI-07; tray interaction needs runtime evidence |
| P2 | OBS WebSocket actions with user-provided credentials | FI-03/FI-04; avoid vendor binaries |
| P2 | Plugin protocol and property inspector host | FI-10; schema/reachability currently partial |
| P2 | Local clock/calendar/notes and media status widgets | FI-04/FI-05 |
| P2 | Audio device switching and microphone control | FI-03/FI-04; Linux audio-server backend |
| P3 | Optional weather, Spotify and other service integrations | FI-04; user credentials and service-specific APIs required |
| P3 | Marketplace browsing, downloaded third-party plugins, cloud community/tutorial integrations | FI-01/FI-02/FI-09; not necessary for offline N3 operation |

A claim of near-total parity would require live comparison of editor behavior,
all supported action settings, plugin lifecycle, import/export round trips,
sleep/wake and long-running hardware operation. The shipped resources alone
do not establish those results.
