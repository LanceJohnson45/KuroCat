<p align="center">

> **Official Website**: [`https://kurocat.cc`](https://kurocat.cc/) · **Workshop & Plugins**: [`https://workshop.kurocat.cc`](https://workshop.kurocat.cc/) — Pure-native Swift / Win32 C++17 / GTK3 desktop cat pet by `chanke17` (zero Electron/Tauri).

  <img src="assets/readme/hero.svg" width="100%" alt="KuroCat — a tiny native black cat that types, mouses and games right along with you. macOS, Windows, Linux / UOS.">
</p>

<p align="center">
  <a href="https://github.com/chanke17/KuroCat/releases/latest"><img src="https://img.shields.io/github/v/release/chanke17/KuroCat?style=flat-square&color=16161A&label=Release" alt="Latest Release"/></a>
  <a href="https://github.com/chanke17/KuroCat/releases"><img src="https://img.shields.io/github/downloads/chanke17/KuroCat/total?style=flat-square&color=16161A&label=Downloads" alt="Total Downloads"/></a>
  <a href="https://github.com/chanke17/KuroCat/stargazers"><img src="https://img.shields.io/github/stars/chanke17/KuroCat?style=flat-square&color=16161A&label=Stars" alt="GitHub Stars"/></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/chanke17/KuroCat?style=flat-square&color=16161A" alt="MIT License"/></a>
  <a href="https://signpath.io/"><img src="https://img.shields.io/badge/Code%20Signing-SignPath.io-16161A?style=flat-square" alt="Code Signing by SignPath.io"/></a>
</p>

<p align="center">
  <b>English</b> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.ru.md">Русский</a>
  <br/>
  <a href="https://github.com/chanke17/KuroCat/releases/latest"><b>Download</b></a> ·
  <a href="https://kurocat.cc/en/download/">Official Download Center</a> ·
  <a href="https://kurocat.cc/en/">Live demo</a> ·
  <a href="https://workshop.kurocat.cc/">Skin Workshop</a> ·
  <a href="https://workshop.kurocat.cc/#plugins">Plugin Market</a> ·
  <a href="https://kurocat.cc/obs-guide/">OBS guide</a>
</p>

<br/>

<p align="center">
  <img src="assets/demo_typing.gif" width="32%" alt="The cat types along as you press keys; pressed keys pop up as keycaps"/>
  <img src="assets/demo_hunting.gif" width="32%" alt="Shake the mouse fast and the cat enters hunting mode with big round eyes"/>
  <img src="assets/demo_combo.gif" width="32%" alt="Typing while dragging the mouse; a third key is pressed with the hind paw"/>
</p>
<p align="center"><sub><b>Typing</b> — every key you press, it presses &nbsp;·&nbsp; <b>Hunting</b> — shake the mouse for boba eyes &nbsp;·&nbsp; <b>Combo</b> — 3 keys? it uses a hind paw</sub></p>

---

> 📈 **This repository is the macOS “THS indicators & stocks” fork**: the cat menu gains a **Stocks 📈** submenu —
> watchlist quotes, Tonghuashun-formula indicators, rule-based signals, paper trading and optional AI analysis,
> with signal bubbles, expressions and system notifications. The engine and web panel come from
> [`purocat_ths_signal`](https://github.com/LanceJohnson45/purocat_ths_signal); see **[STOCKS.md](STOCKS.md)** for the integration.

---

KuroCat is a black cat that sits on your desktop in front of a tiny keyboard and mouse. It mirrors **what your hands are doing in real time**: keys, combos, mouse movement, even inside full-screen games. It is a native app on every platform, so it stays small, light, and private. Streamers use it as a transparent OBS overlay; everyone else just likes the company.

## Why KuroCat

| | KuroCat | Electron / web-based pets |
| :--- | :--- | :--- |
| **Size** | **~1.7 MB** single dependency-free Windows `.exe` | 80 MB – 150 MB+ (bundled Chromium) |
| **Resources** | Native Swift / C++17, adaptive 30/20/10 fps idle throttling | Heavy background renderer process |
| **In-game input** | **True NKRO hardware capture**, works in DirectX / Vulkan games | Often blocked by IME, game focus, or UAC |
| **Animation** | Live2D-style spherical head tracking, hunting boba eyes, long-cat drag | Static sprite swaps |
| **Skins & AI** | Online [2.5D Skin Workshop](https://workshop.kurocat.cc/) + [AI MCP Server](mcp/README.md) | Manual image / asset editing |
| **Privacy** | **100% local in-memory processing**, zero keystroke logging | Closed-source or telemetry-heavy |

## How it works

<p align="center">
  <img src="assets/readme/how-it-works.svg" width="100%" alt="On each platform KuroCat reads hardware input (IOHIDManager + CGEventTap on macOS, Raw Input on Windows, XInput2 + evdev on Linux) and draws it with a native renderer (CoreGraphics, GDI+, GTK3/Cairo) into a transparent overlay. Everything stays in local memory.">
</p>

- **macOS** — dual-layer `IOHIDManager` (kernel HID) + `CGEventTap`, unaffected by IME switching. Handles held `WASD`, combos, standalone modifiers (`⌘ ⇧ ⌥ ⌃ Fn`), arrow keys and `F1–F12`.
- **Windows** — `Raw Input API (RIDEV_INPUTSINK)` hardware scan codes, so keystrokes and mouse micro-movements still register inside DirectX / Vulkan games.
- **Linux & UOS / Kylin** — dual-layer `XInput2` + kernel `evdev`. **Works without `sudo` on UOS / Deepin / Ubuntu X11**; on Wayland, `.deb` automatically installs a session-scoped `udev` `uaccess` rule (or run `bash install.sh --with-input-access`).

## What it does

- **2.5D head tracking** — head, ears, eyes and whiskers turn toward your cursor with spherical perspective. Keyboard and mouse face the cat, matching a left-hand-keyboard / right-hand-mouse posture.
- **Hunting mode** — shake the mouse fast: pupils dilate into big round boba eyes, the cat crouches and its tail wags faster.
- **Hind paw & tail** — hold 3 keys and it lifts a hind paw to press the extra one; hold 4 and the tail joins in.
- **Keyboard marquee** — a comet-like RGB chase light sweeps across the keyboard, faster and longer with more keys held (toggleable).
- **Mechanical keyboard** — 3D keycaps whose tops sink when pressed, plus optional switch sounds (Linear / Tactile / Clicky / Mahjong, off by default) with a volume control in **Settings → Interaction**.
- **Purr** — enabled by default while petting or sleeping (`PetOrSleep`), at 55% volume. Ambient mode is optional.
- **Petting & sleep** — stroke its head for happy closed eyes `— —` and shimmer particles; leave it idle and it dozes off with floating `z`s.
- **Click-through** — transparent areas pass clicks through; **Full Click-Through** for competitive gaming, plus Launch at Login.
- **Skins, outline & stats** — built-in Classic Black, Siamese, American Shorthair, Orange & White and Brown Mackerel Tabby, plus community `.kurocat` skins, `.kurokb` keyboards, customizable outer outline color (5 presets + native color picker), and smooth rounded keyboards across all three platforms. 3 keyboard themes, 6+ eye colors, 5 sizes, a daily keystroke counter and live KPM.
- **Plugin Market (`.kuroplugin` v1)** — keep the desktop core light and add optional plugins on demand (Pomodoro timer, privacy paw cover, hover fade, combo FX, Caps Lock indicator, etc.) from the right-click/tray **Plugins** menu or [workshop.kurocat.cc/#plugins](https://workshop.kurocat.cc/#plugins), with zero overhead when none are installed.
- **Three UI languages** — 简体中文 / English / Русский, in **Settings → Language** on every platform.
- **Verified updates** — the in-app updater installs a release only when its SHA-256 matches the digest GitHub publishes for it (the China mirror is just a faster download source).

<details>
<summary><b>Built-in skins — 6-state previews</b></summary>
<br/>

| Classic Black Cat | Siamese Cat |
| :---: | :---: |
| <img src="assets/preview_black.jpg" width="420" alt="Classic Black Cat preview"/> | <img src="assets/preview_siamese.jpg" width="420" alt="Siamese Cat preview"/> |

| American Shorthair | Orange & White Cat |
| :---: | :---: |
| <img src="assets/preview_shorthair.jpg" width="420" alt="American Shorthair preview"/> | <img src="assets/preview_orangeWhite.jpg" width="420" alt="Orange & White Cat preview"/> |

<p align="center">
  <img src="assets/preview_tabby_windows.png" width="520" alt="Classic Black and Brown Mackerel Tabby sitting and typing"/>
</p>

</details>

---

## Download & Run

Grab the latest pre-built binaries from **[GitHub Releases](https://github.com/chanke17/KuroCat/releases/latest)** or the self-hosted **[Official Download Center](https://kurocat.cc/en/download/)** ([中文高速下载页](https://kurocat.cc/download/)):

### macOS (Universal: Apple Silicon & Intel · macOS 11+)
1. Download `KuroCat-macOS-universal.zip`, unzip, and drag `KuroCat.app` into **Applications** (menu bar app, no Dock icon).
2. Click the bottom prompt pill to enable `KuroCat` in **System Settings → Privacy & Security → Input Monitoring**, then click **Restart KuroCat** from the menu bar.
3. While **Full Click-Through** is active, use the menu bar icon or **hold `⌥ Option` to right-click / drag**.

<details>
<summary>🛠️ Build from source on macOS</summary>

```bash
chmod +x build.sh
./build.sh
open KuroCat.app
```

</details>

### Windows (Windows 7 SP1 / 8 / 10 / 11 x64)
1. Download the single-file `KuroCat-Windows-x64.exe` (~**1.7 MB**, zero external runtime dependencies). Double-click to run; lives in the system tray.
2. While **Full Click-Through** is active, exit or open the menu anytime via:
   - Global hotkey: **`Ctrl + Alt + Shift + P`**;
   - Temporary unlock: hold **`Alt`** and right-click / drag the cat;
   - System tray icon, or **double-click `KuroCat.exe` again** to reset click-through and open the menu.

<details>
<summary>❓ Windows FAQ & Build from Source</summary>

- **Follows mouse but not keyboard in a game?** Games running as Administrator isolate keystrokes from normal apps. Right-click the cat → **Restart as administrator** (or enable **Run as Admin on Manual Launch**).
- **Cat disappears in-game?** Switch the game from *Exclusive Fullscreen* to *Borderless / Windowed Fullscreen*.
- **Still prompted to update after downloading?** An older process was still running; newer builds auto-close older instances on launch.

**Build from source (MSVC / MinGW / CMake):**
```bat
cd windows
build.bat
:: Or via CMake
cmake -B build && cmake --build build --config Release
```

</details>

### Linux & UOS / Kylin (x86_64 & ARM64)
Supports **Ubuntu 20.04+ / Debian 11+ / Deepin / UOS / Kylin / Arch / Fedora**:

1. **No-password install (recommended on UOS / Kylin)**: extract `KuroCat-Linux-x86_64.tar.gz` or `KuroCat-Linux-arm64.tar.gz` and run `bash install.sh` (installs to `~/.local` without `sudo`; `bash uninstall.sh` removes it).
2. **`.deb` package**:
   ```bash
   sudo apt install ./KuroCat-Linux-amd64.deb
   ```

<details>
<summary>❓ Linux / Wayland Input Permissions / Build from Source</summary>

- **Wayland input permissions (`evdev` + `udev` `uaccess`)**:
  - Under Wayland (e.g. UOS `kwin_wayland`), `XInput2` only sees XWayland apps (browsers/Electron); global tracking on the desktop, file manager, and native Wayland windows requires kernel `evdev` (`/dev/input/event*`) access.
  - **`.deb` package (recommended on Wayland)**: Automatically installs `/usr/lib/udev/rules.d/99-kurocat-input-uaccess.rules` (`TAG+="uaccess"`, scoped to the active `systemd-logind` session, no `0666` / `chown` / `setuid`) and reloads `udev`. Log out and log back in to apply; removing the `.deb` cleans up the rule and reloads `udev`.
  - **`install.sh` (passwordless by default)**: Installs to `~/.local` without `sudo`. Pass `bash install.sh --with-input-access` to also install `/etc/udev/rules.d/99-kurocat-input-uaccess.rules` when passwordless `sudo` is available (if unavailable, installation still succeeds and prints manual instructions; `bash uninstall.sh` cleans up `/etc/udev/rules.d/99-kurocat-input-uaccess.rules` if permitted).
  - **Systems without `systemd-logind`**: As a manual fallback, run `sudo usermod -aG input $USER` and re-login (note: `input` group membership is permanent until revoked).
- **Kylin blocks `.deb` install?** Set *Security Center → App Protection / Execution Control* to Warn or Off, or use `install.sh`.
- **Build from source (including LoongArch)**:
  ```bash
  sudo apt install g++ pkg-config libgtk-3-dev libcairo2-dev libx11-dev libxi-dev
  cd linux && chmod +x build.sh build_deb.sh
  ./build.sh        # Compile binary
  ./build_deb.sh    # Package .deb installer
  ```

</details>

---

## Ecosystem & Tools

| Resource | Link | Description |
| :--- | :--- | :--- |
| **Official Website** | [kurocat.cc/en/](https://kurocat.cc/en/) · [中文](https://kurocat.cc/) | Interactive 2.5D web pet demo, [self-hosted downloads](https://kurocat.cc/en/download/) with SHA-256 checksums & FAQ |
| **Plugin Market** | [workshop.kurocat.cc/#plugins](https://workshop.kurocat.cc/#plugins) | Keep the desktop core light; add Pomodoro timer, password eye-cover, hover fade, combo effects, Caps Lock indicator & more on demand (with live drag-and-try in the browser) |
| **Skin Workshop & Plaza** | [workshop.kurocat.cc](https://workshop.kurocat.cc/) | Browser-based 2.5D skin editor + free `.kurocat` skins & `.kurokb` keyboards |
| **OBS Streaming Guide** | [kurocat.cc/obs-guide](https://kurocat.cc/obs-guide/) | Transparent window capture, `#00FF00` green screen & gaming click-through setup |
| **KuroCat MCP Server** | [mcp/README.md](mcp/README.md) | Zero-dependency Node.js MCP server for Claude, Cursor & Antigravity to generate and install skins |
| **Skin Format Spec** | [English](docs/skin-format.en.md) · [中文](docs/skin-format.md) · [Русский](docs/skin-format.ru.md) | `.kurocat` v1 schema reference & coordinate diagram |
| **HarmonyOS PC Port** (community) | [544138272/kurocatforharmonyos](https://github.com/544138272/kurocatforharmonyos) | Community-maintained port by @544138272 with Skin Plaza drag-and-drop import. Not on the official store due to required permissions; install via DevEco Studio. The Dock icon cannot be hidden due to system limits |

---

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/). See the [Code signing policy](docs/CODE_SIGNING_POLICY.md) for what is signed, team roles and the privacy policy.

---

## Contributing

- **Submit Skins & Keyboards**: Open a PR on [KuroCat-Workshop](https://github.com/chanke17/KuroCat-Workshop) to publish your `.kurocat` or `.kurokb` creations to the Community Plaza.
- **Code & Bug Reports**: Contributions are welcome via [Issues](https://github.com/chanke17/KuroCat/issues) and Pull Requests!

<details>
<summary><b>📁 Project Structure</b></summary>

```text
KuroCat/
├── Sources/                    # macOS native Swift source (Universal)
├── Resources/                  # macOS Info.plist & AppIcon.icns
├── build.sh                    # macOS universal build script
├── windows/                    # Windows native C++17 (Win32 + GDI+ + Raw Input)
├── linux/                      # Linux & UOS native C++17 (GTK3 + Cairo + XInput2 + evdev)
├── shared/                     # Shared code: skin format, update verification, UI language
├── mcp/                        # Zero-dependency Node.js MCP Server
├── docs/                       # Skin format specification & screenshots
└── .github/workflows/build.yml # Multi-platform automated release workflow
```

</details>

---

## Privacy & Code Signing

- **Privacy**: All keyboard and mouse signals are processed **strictly in local memory in real time**—no keystrokes are ever logged or saved. Aside from checking for updates, KuroCat makes zero network requests.
- **Code Signing Policy**: Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).
  - **Committers & Reviewers**: Project maintainers of `chanke17/KuroCat` (reproducibly built via GitHub Actions).
  - **Approvers**: Repository owner (`chanke17`).

## Support KuroCat

If KuroCat brightens your day, you can support its continued development via WeChat. Thank you!

<img src="homepage/assets/kurocat_reward.png" alt="WeChat appreciation code" width="260" />

## Star History

<a href="https://star-history.com/#chanke17/KuroCat&Date">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=chanke17/KuroCat&type=Date&theme=dark" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=chanke17/KuroCat&type=Date" />
   <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=chanke17/KuroCat&type=Date" width="600" />
 </picture>
</a>

## License

Released under the [MIT License](LICENSE).
