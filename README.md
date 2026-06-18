# Caffeine

A tiny Linux tray app that keeps your session awake so chat apps (Microsoft
Teams, Slack, …) stay **green** instead of going **Away**. When active, it
periodically injects an invisible no-op key event (`F15`) through a virtual
input device. That resets your desktop's idle timer, so the session never goes
idle and never locks.

- Works on **Wayland and X11** (KDE, GNOME, etc.) — input is injected at the
  kernel `uinput` layer, so it's display-server agnostic. (`xdotool`-style tools
  only work on X11; this doesn't rely on them.)
- **Minimal GUI:** no window. Just a coffee-mug tray icon:
  - ☕ **steaming brown mug = active**
  - 🩶 **cold grey mug, no steam = paused**

  Left-click to toggle, right-click for the menu.
- Invisible: `F15` types nothing, doesn't move your cursor, and isn't bound to
  anything by default.

## Requirements

- **Python ≥ 3.8**
- **PySide6** (the Qt tray/GUI)
- **python-evdev** (injects input via `uinput`)
- Linux kernel with the **`uinput`** module (standard everywhere) and write
  access to `/dev/uinput` (handled by `install.sh`)
- A system tray / *StatusNotifierItem* host — built in on KDE; GNOME needs the
  *AppIndicator* extension

### Install the dependencies

Pick whichever matches your distro:

```sh
# Arch / CachyOS / EndeavourOS / Manjaro
sudo pacman -S --needed pyside6 python-evdev

# Debian / Ubuntu / Mint
sudo apt install python3-pyside6.qtwidgets python3-evdev

# Fedora
sudo dnf install python3-pyside6 python3-evdev
```

Or, distro-independently, with pip:

```sh
pip install -r requirements.txt
```

> ⚠️ Installing `evdev` from PyPI compiles a C extension — you'll need `gcc`
> and your distro's kernel input headers. The system packages above avoid this
> and are recommended.

## Install

```
./install.sh
```

> The installer is currently **Arch-only** (it uses `pacman`). On other distros,
> install the dependencies as shown above, then run the app directly (see below).
> The udev/group setup it performs is generic — see "How it works" if you want
> to replicate it manually.

This installs dependencies, sets up a udev rule + adds you to the `input` group
(so `/dev/uinput` works without root and survives reboots), installs the
`caffeine` launcher to `~/.local/bin`, and adds a login autostart entry.

If the installer added you to the `input` group, **log out and back in** (or
reboot) once before first use.

## Run

`caffeine` runs in the **background** and returns your shell immediately:

```sh
caffeine          # start in the background (alias: caffeine start)
caffeine status   # is it running?
caffeine stop     # shut it down
```

Without installing, use the script directly the same way:

```sh
python3 caffeine.py start
python3 caffeine.py stop
```

To run it attached to the terminal instead (Ctrl+C to quit), use
`caffeine --foreground`.

It starts **active** by default (steaming mug). Use the tray menu to
pause/resume, change the nudge interval, or quit. Logs go to
`~/.cache/caffeine/caffeine.log`.

## How it works

Chat apps report **Away** when the OS reports the session as idle/locked. Idle
is tracked by the compositor/screensaver and reset by real input events. This
app creates a virtual input device via the kernel's `uinput` subsystem and taps
`F15` every ~2 minutes (configurable in the tray menu), which keeps the idle
timer pinned at zero.

## Uninstall

```
rm -rf ~/.local/share/caffeine
rm -f  ~/.local/bin/caffeine
rm -f  ~/.local/share/applications/caffeine.desktop
rm -f  ~/.config/autostart/caffeine.desktop
sudo rm -f /etc/udev/rules.d/99-caffeine-uinput.rules /etc/modules-load.d/uinput.conf
# optional: sudo gpasswd -d "$USER" input
```

## Troubleshooting

- **Tray menu says "unavailable" / permission error:** you don't have write
  access to `/dev/uinput`. Run `./install.sh` and re-login. Verify with
  `test -w /dev/uinput && echo ok`.
- **No tray icon:** make sure your panel has a system tray / status-notifier
  widget enabled.

## License

[MIT](LICENSE) © Zvinarija
