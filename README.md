# Stay Online

A lightweight, open-source Windows desktop app that keeps your status **Online** by subtly moving your mouse cursor **diagonally**, **vertically**, or in **random** organic loops—with **zero mouse clicks**.

## Features

- **Click-Free Guarantee**: Uses Win32 `SendInput` (`MOUSEEVENTF_MOVE` only). Never clicks any mouse button.
- **Diagonal, Vertical, or Random Motion**: Multi-waypoint random loops or smooth straight sweeps that return to `(0, 0)`.
- **Adjustable Movement Area (`10–600 px`)**: Slider + presets (`Small 40px`, `Med 150px`, `Large 350px`, `Full 500px`).
- **Time Adjustment Lever**: Slider (`0–60` min) or custom minutes (`Continuous`, `2 min`, `10 min`, `30 min`, or any number).
- **12-Hour Schedule (From → To) & Auto-Stop Timer**: Daily 12-hour `AM`/`PM` schedule window and optional session timer (`1h`, `2h`, `4h`, or custom).
- **Floating Corner Stop Box**: Always-on-top corner widget for one-click Stop.
- **Mandatory Mouse-Movement Popup**: Automatically pauses and asks with a red **Stop** button when manual mouse movement is detected.
- **Prevent Screen Lock & Sleep**: Keeps Windows display and system awake while active (`SetThreadExecutionState`).
- **Dark & Light Themes**: Switch themes anytime from the header; resizable & maximizable window.
- **Zero External Dependencies**: Runs out-of-the-box with Python 3.8+ standard library (`tkinter` + `ctypes`).

## Quick Start (Run from Source)

```powershell
python main.py
```

## Steps to Publish as a Standalone Windows App (`.exe`)

1. **Install PyInstaller**:
   ```powershell
   pip install pyinstaller
   ```
2. **Build `StayOnline.exe` with the custom logo embedded**:
   ```powershell
   python -m PyInstaller --noconfirm --windowed --icon=assets/logo.ico --add-data "assets;assets" --name StayOnline main.py
   ```
   Your standalone app will be created at `dist\StayOnline\StayOnline.exe` (fast startup and avoids Windows Defender false-positive locks on `--onefile`).
   Zip `dist\StayOnline` into `StayOnline-Windows.zip` to attach to your GitHub Release.
3. **Publish on GitHub**:
   - Initialize git and push the repository to GitHub:
     ```powershell
     git init
     git add .
     git commit -m "Initial release of Stay Online"
     git branch -M main
     git remote add origin https://github.com/<your-username>/stay-online.git
     git push -u origin main
     ```
   - On GitHub, open **Releases → Draft a new release**, tag it (e.g., `v1.0.0`), attach `dist\StayOnline.exe`, and click **Publish release**. Anyone can now download and double-click `StayOnline.exe` without installing Python.

## Run Tests

```powershell
python -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
