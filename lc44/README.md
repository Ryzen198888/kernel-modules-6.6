# LC44 — first physically usable Lancelot Android build

User-confirmed on 2026-12-14: physically opened Android Settings and scrolled using FT8719P touch. Smooth Android, Wi-Fi connectivity and YouTube playback were also reported. This preserves the first physically usable milestone, not a daily-driver claim.

Working (user report plus previously bound runtime evidence): Android boot, display, backlight, brightness, touchscreen with intermittent missed contacts, Wi-Fi connectivity, YouTube playback, Power and Volume Up/Down, GPU/composition, authenticated ADB and encrypted userdata.

Broken: camera, charging detection/indicator, flashlight, Bluetooth, sound. A prior charging property does not establish correct charging detection or charging safety.

Open bugs: delayed touch availability after boot, intermittent missed touches, low-battery shutdown EL3 panic, recovery reboot reliability, offline charging behavior.

Untested: GPS, microphone, mobile data, calls, other hardware, long-term stability/deep sleep and physical thermal throttling. Do not infer these from boot, HAL registration or YouTube playback; playback does not establish sound.

## Source identity

`source-provenance.json` pins the unmodified ACK, connectivity and toolchain, exact candidate image identities and each copied source/configuration/recipe. Parent commits retain earlier Lancelot storage, memory, interrupt and driver corrections with their original history and licensing. The source was assembled from the actual mixed build, not just the old shared branch.

- Retained main worktree: later USB extcon and TEE failure guard.
- LC28 DRM worktree: final LC32 composition/legacy ABI sources.
- LC31 LED worktree: signed error/deferred-probe handling.
- LC39 battery, temperature and shared-light cooling worktrees: final battery/thermal/LM3697/LED191 sources.
- LC42 scratch panel: final J19 touch readiness and powerdown interlock plus header.
- LC43 FT worktree: final SPI transport, firmware/lifecycle and ROM diagnostics.
- LC44 packaging: final board overlay, all cumulative interrupt/pinctrl corrections, single CS0 FT binding and SPI0 GPIO32–35 function 1.

## Reproduction and limits

The frozen ACK is `9e7deb2ef4217411a0bad8d55e87e8df450eb370`; its Git origin is Android common, and no Lancelot ACK publishing remote was configured. No ACK code changes were present. `config/kernel.config` is the exact effective 6.6.144 configuration. `build-environment.json` records the baseline fragments and environment; `source-provenance.json` pins Clang r510928 and its archive/compiler. Later modules were external incremental builds against this frozen output and provider symbol CRCs. FT explicitly overrides `CONFIG_TOUCHSCREEN_FOCALTECH_FT8719P=m`; the frozen config alone does not select it.

`dt/lancelot-overlay.exact.dts` preserves the exact preprocessed deployed overlay input. The canonical `arch/arm64/boot/dts/mediatek/lancelot.dts` has only CPP line markers removed. Build with the pinned dtc, `-I dts -O dtb -b 0 -@`; both must yield overlay SHA256 `8e2472625f5c80b2e9aeaa57a8a4c91f0ffe83934bec5e7e81ab1dc303e3fe53`. Its inherited base DTB SHA256 is recorded separately. `dt/retained-worktree-lancelot.dts` is historical provenance, superseded by the final overlay.

`build-recipes/` preserves actual external Makefiles/DRM invocation. `integration/scripts/` and `patches/` preserve build, packaging and integration procedures. They document original workspace paths and retained inputs, rather than offering a validated clean-checkout full build. `android/` preserves final loader order and thermal configuration. `LC42_PANEL` must provide `include/linux/lancelot_j19_touch.h` for the unchanged FT Makefile; the header is also published at the canonical include path. Supply provider Module.symvers as specified in the recipes; do not suppress unresolved imports.

No kernel/module rebuild or phone test of the consolidated source tree has been performed. The running LC44 images remain immutable. Exact complete Android image reconstruction additionally requires locally retained authorized donor inputs and private signing material, neither distributed here. Donor graphics/HAL libraries, FT firmware, private keys, credentials, device identifiers, raw runtime logs, dumps, userdata and caches are excluded. Source changes and donor integration recipes do not confer redistribution rights for those binaries.
