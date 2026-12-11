<div align="center">

# Velocity

**A CS2 movement companion for Windows.**

[Releases](../../releases) · [Build from source](BUILD.md) · [Report an issue](../../issues)

</div>

---

## Features

| Feature | What it does |
| --- | --- |
| **Bunny hop** | Times repeated jumps while you hold your jump key. |
| **Edge jump** | Helps time a jump as you leave a ledge. Map collision data can take a moment to load when you enter a map for the first time. |
| **Speed HUD** | Shows your speed in real time. The number turns green as you gain speed and red as you slow down. |
| **HUD editor** | Lets you drag HUD elements into place. |
| **Toggle popups** | Shows a short notification when you turn a feature on or off. |

## Getting started

1. Open [Releases](../../releases) and download the Windows build.
2. Extract the full archive and follow the setup notes included with it.
3. Launch Velocity and configure your controls.

Source2Viewer CLI is required for map collision export. Check the release notes for setup instructions.

## Source

This repository tracks **Nyah Build 14201(aka yuck.exe)**. The app uses Python 3.13 and Tkinter, with a native helper for map collision. The entry point is [`engine/original_entry.py`](engine/original_entry.py). See [BUILD.md](BUILD.md) for the Windows build commands.

## Reporting a bug

[Open an issue](../../issues/new) and include your Velocity build, the map name, and the steps to reproduce it. A screenshot or a short clip helps with HUD and movement issues.

---

[MIT License](LICENSE)
