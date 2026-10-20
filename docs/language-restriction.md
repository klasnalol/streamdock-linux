# Device-dependent language restriction

The user clarified that the original application changed or required changing
its interface language when Chinese-market hardware was connected. A focused
IDA MCP inspection of the supplied `StreamDock.exe` confirms a host-side
device/language gate matching that behavior.

## Static evidence

Target SHA-256:
`5ae2d5e34445f612556ccbd37bf8a49c1ef72110b38cdfd64274badcbaa94e05`.
These are interoperability observations, not copied implementation code.

- `getChineseDeviceMap` at `0x1403d5810` constructs a VID/PID table. Its data
  at `0x14295b840` includes the pair `0x6603:0x1002`.
- `StreamDock::connectToDevice` at `0x1403d1f90` queries that table. Under the
  relevant software-brand condition, a Chinese-classified device with a UI
  language other than `zh_CN` or `zh_HK` enters a language-switch prompt rather
  than the normal connection continuation.
- That prompt offers switching to Chinese or exiting. Its Cancel button is
  hidden. The selected Chinese variant depends on the system's Han script.
- The prompt handler at `0x1403d8480` saves the selected language, marks the
  application for restart and quits; the Exit branch simply quits.
- `Utilities::getLanguage` at `0x14043ff90` loads the saved
  `StreamDockLanguage/language` setting. The normal locale/default-language
  logic does not override the connection gate above.

This identifies the original software's restriction and its inclusion of this
USB model. The exact prompt was not replayed in the Windows app during this
follow-up. The user's observed connection behavior is separate runtime evidence.
Raw IDA output remains outside this source repository in the research cache.

## Independent Linux behavior

The replacement currently has an English interface. Device discovery,
connection, firmware reads and input decoding never select or change a UI
language. No Chinese/Russian/other-market language tables are used. The same
`6603:1002` hardware has already connected, displayed English labels and
reported all 18 input codes through the independent Linux implementation.

The original Windows executable has not been patched. The replacement omits
this restriction entirely. A full interface language selector and translated
UI catalogs are not yet implemented; user-supplied Unicode text is supported
independently of UI localization.
