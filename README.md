# DragShift Studio

Convert and edit images, **videos**, **audio**, PDFs and documents on **Windows, Mac and Linux** from a liquid-glass radial menu. Start dragging any file, press **Shift**, and drop it on a slice.

DragShift Studio builds on [DragShift](https://github.com/llamaboi55/DragShift) by llamaboi55 and adds video tools, audio tools and page-range PDF splitting. See [Credits](#credits-and-license).

![DragShift radial menu and Add BG editor](docs/preview.png)

## Why DragShift Studio

Most people who need to compress a video, split a PDF or blur out an address end up on a free website: they upload the file, wait, and download the result. For anything sensitive (ID scans, contracts, bank statements, medical letters, private photos and videos) that means handing a copy to a stranger's server, with no real way to know how long it's kept or who sees it.

DragShift Studio is meant to be the safer habit: **everything happens on your own computer**.

- **Your files are never uploaded.** Every conversion and edit, video and audio included, runs locally; ffmpeg ships inside the app. There's no account, no cloud service and no analytics.
- **Originals are never changed.** Results are saved next to the original as new files, and Undo moves them to the Trash.
- **Privacy tools built in:** **Redact** removes the words or pixels themselves from PDFs and images (not a removable layer), **Metadata** shows and strips camera details and GPS location from photos and author details from PDFs, and **Protect** adds an AES-256 password to a PDF.
- **Open source:** all the code is in this repository, so anyone can check what it does.

The only time the app touches the internet is when you click a link yourself. For example, the **Metadata** tool's map button opens the photo's GPS location on OpenStreetMap in your browser, and that sends those coordinates to OpenStreetMap.

## Highlights

**Video** (MP4, MOV, MKV, WEBM, AVI, M4V, WMV, FLV, 3GP, MPG, MTS…):

- **Convert** to MP4, WEBM, MOV, GIF (the first 20 seconds) or just the sound as **MP3** or **M4A**. MP4 ↔ MOV is instant when the video's codecs allow it, because the video is rewrapped instead of re-encoded.
- **Compress**, two ways:
  - *Smaller file*: choose High, Balanced or Small quality.
  - *Fit a size limit*: 10 MB (Discord), 25 MB (most email), 50 MB, 100 MB (WhatsApp) or a custom size. The bitrate is worked out from the video's length, a sensible resolution is picked (for example 720p for a one-minute clip under 10 MB), and it tries again if the first result comes out over the limit. You're told up front if a size is too small to be watchable.
- **Trim**: a big preview over a thumbnail timeline with drag handles. Saving is instant by default (the cut starts on the nearest keyframe); tick *Exact frame* for a frame-accurate cut. **Cut out a section** removes parts from the middle, as many as you like, in one go.
- **GIF**: pick the part of the video, the frame rate (10–24 fps) and the width (320–800 px), with a palette built for each GIF so colours stay clean.
- **Resize** to 2160p, 1440p, 1080p, 720p, 540p, 480p or 360p (only sizes smaller than the original are offered).
- **Join** several videos into one: select them all, drag, and pick **Join**. Put the clips in any order (drag or use the arrows). Clips that already match are joined instantly with no quality loss. Otherwise they're converted to match the first clip, with black bars instead of stretching, and silence added where a clip has no sound.
- **Edit** with a live preview: rotate and flip, **remove black borders** (found automatically), crop to **16:9**, **9:16** (Reels, TikTok, Shorts), **1:1** or **4:5**, change the speed from 0.25× to 4× (the sound keeps its natural pitch), adjust brightness, contrast and saturation, add a fade in or out, or remove the sound.
- **Mute** removes the sound without re-encoding the picture. **Frame** saves any moment as a full-size PNG (← → step 0.1 s, Shift for 1 s).

Video jobs show a **percentage** and a **Cancel** button. Cancelling stops at once and leaves no half-written files. **Save videos faster** in Settings uses your computer's graphics hardware when it can; files come out bigger, so it's off by default.

**Audio** (MP3, M4A, AAC, WAV, FLAC, OGG, OPUS, WMA, AIFF…):

- **Convert** to MP3, M4A, WAV, FLAC or OGG.
- **Compress** with a quality preset (High 192 kbps, Balanced 128, Small 96, or **Voice**: 64 kbps mono for lectures and voice memos), or fit a size limit. MP3 stays MP3 and M4A stays M4A.
- **Trim** on a waveform timeline. The sound is copied as-is, so there's no quality loss.
- **Volume:** *Even out* brings the loudness to a standard level (like streaming apps do), or make it 3 or 6 dB louder or quieter. Louder never distorts, because peaks are held back.

**Edit the text in a PDF:** click any words and type. DragShift reuses the document's own font, so the change blends in, and leaves the rest of the page alone. If the font inside the PDF is missing a letter, it borrows it from another page or from the same font on your computer, and only then uses a similar one (and tells you). Change size, colour, bold and italic, drag text to move it, add or delete text, find and replace, and undo as much as you like. Long paragraphs re-wrap inside their own width. **Limits:** scanned pages are pictures, so there's no text to edit; text doesn't flow from one box or page to the next; sideways and right-to-left text can't be edited yet; and editing a digitally signed PDF makes its signature invalid (you're warned first).

**Redact PDFs for real:** search for a name, number or phrase, detect emails, phone numbers, card numbers and US Social Security numbers, or drag boxes over anything else. The words are deleted from the file, not just covered, and every saved copy is reopened and checked. Document details, attachments, comments under a box and hidden text are removed too. Detection can miss things, so look over each page before you share it. **Unlock** saves a copy of a password-protected PDF without its password, if you know it.

**PDF Split, your way:** look through the pages in a large preview, then tick the ones you want or type ranges like `1-3, 7, 10-` (`10-` means page 10 to the end). A label beside each page shows which new PDF it goes into. Save one PDF per range, or all the chosen pages in one PDF in the order you typed. You can also split every N pages, or into single pages.

**Plus everything from DragShift:** image compress, resize, crop, edit, annotate, redact, backgrounds and metadata; PDF compress, rotate, merge, password-protect and image extraction; conversions between image, PDF, Word and text formats. See [What it does](#what-it-does).

## Download

All downloads are on the [latest release](https://github.com/oluwanifemi01/DragShift-Studio/releases/latest) page, under **Assets**.

### Windows (10 and 11)

1. On the [latest release](https://github.com/oluwanifemi01/DragShift-Studio/releases/latest) page, click **DragShift-Setup.exe** under **Assets**.
2. Open the downloaded file. It installs for your user only, so no admin password is needed.
3. Windows SmartScreen will probably say *"Windows protected your PC"*, because the app isn't code-signed yet. Click **More info**, then **Run anyway**.
4. Follow the installer. You get a Start menu entry, an option to start DragShift with Windows, a right-click **DragShift…** entry and a **Send to → DragShift** entry.
5. DragShift sits in the system tray (bottom right, near the clock; it may be under the **^** arrow). Drag a file in File Explorer or on the desktop, press **Shift**, and drop it on a slice.

Or download and start the installer from PowerShell:

```powershell
Invoke-WebRequest https://github.com/oluwanifemi01/DragShift-Studio/releases/latest/download/DragShift-Setup.exe -OutFile "$env:TEMP\DragShift-Setup.exe"; Start-Process "$env:TEMP\DragShift-Setup.exe"
```

**No install:** download **DragShift.exe** instead and run it from anywhere, such as a USB stick (the same SmartScreen steps apply). You won't get the Start menu or right-click entries.

**To uninstall:** Settings → Apps → DragShift.

### Mac and Linux

**Mac (easiest, no security warning):** paste this into Terminal:

```bash
curl -fsSL https://raw.githubusercontent.com/oluwanifemi01/DragShift-Studio/main/install-mac.sh | bash
```

It picks the right build for your Mac, installs it to Applications and opens it ([see what it does](install-mac.sh)). Run the same line again to update.

Or download the .dmg yourself:
- **DragShift-mac-apple-silicon.dmg**: for Macs with M1, M2, M3 or M4 chips (macOS 11 or later).
- **DragShift-mac-intel.dmg**: for Intel Macs.

Open the .dmg and drag **DragShift** into Applications. DragShift lives in the menu bar and has no Dock icon. You can also right-click any file → **Open With → DragShift**.

**Linux (Debian, Ubuntu, Mint, MX… with XFCE, MATE, Cinnamon or any X11 desktop):** download **DragShift-linux-amd64.deb**, then run:

```bash
sudo apt install ./DragShift-linux-amd64.deb
```

Open **DragShift** from the app menu. It sits in the panel's notification area, and you can turn on *Start at login* in Settings. It works in Thunar, Nautilus, Nemo, Caja, Dolphin and on the desktop, and it also adds **Open With → DragShift** to file right-click menus. It works with or without a compositor: when compositing is off (common on XFCE), the menu and windows are cut to their exact shape, so you won't see black boxes. Builds target Debian 12 or newer (Ubuntu 23.04+).

> **Wayland:** Wayland doesn't let apps read the global Shift and mouse state, so the Shift + drag trigger only works in X11 sessions (XFCE is X11). On GNOME/KDE Wayland, use right-click → **Open With → DragShift**, or pick *"Ubuntu on Xorg"* / *"Plasma (X11)"* at the login screen.

> **First launch on Mac, if you used the .dmg instead of the Terminal line:** macOS says *"Apple could not verify 'DragShift' is free of malware."* This happens with any app that hasn't paid for Apple's notarization; DragShift's code is all public in this repo. To open it:
> 1. Open DragShift once and click **Done** on the warning.
> 2. Go to  → **System Settings → Privacy & Security**, scroll down to *"DragShift was blocked…"* and click **Open Anyway**. Enter your password and confirm.
> 3. That's it. macOS remembers the choice.
>
> Or, in Terminal: `xattr -dr com.apple.quarantine /Applications/DragShift.app`
> (On macOS 15 and later, the old right-click → Open shortcut no longer skips this warning.)
>
> **Mac, optional:** allow **Screen Recording** when DragShift asks, so the glass can refract the windows behind it. Without it, the glass shows your wallpaper. Nothing is ever saved or sent.

## How to use

1. Start dragging a file (an image, video, audio, PDF, Word or text file; desktop shortcuts to one work too) in File Explorer, Finder, your Linux file manager or on the desktop.
2. Press **Shift**. The menu opens under your cursor.
3. Drop the file on a slice. The result is saved **next to the original**, and the original is never changed.
4. To switch between **Convert** and **Tools**, tap **Shift** again.

Video jobs show a progress percentage and a **Cancel** button while they run.

Each action ends with a notification that shows what changed, for example *"2.4 MB → 610 KB · 75% smaller"* or *"2400×1600 → 1200×800"*, with **Open**, **Show in folder** and **Undo**. Undo moves the new file to the Recycle Bin (Trash on Mac and Linux).

You can also right-click a file → **DragShift…**, use **Send to → DragShift**, or double-click the tray icon to pick a file.

## What it does

| File | Convert to | Tools |
|---|---|---|
| Images (JPG, PNG, WEBP, HEIC, AVIF, TIFF, BMP, GIF, ICO) | Any of those, or PDF. Several images become one combined PDF | **Compress** (by quality or to a target size such as "under 500 KB", with a before/after preview, several files at once) · **Resize** · **Crop** (ratios, live pixel size, rotate) · **Edit** (Auto, light/colour, rotate, flip, B&W, hold to compare) · **Annotate** (arrows, boxes, numbered steps, text, marker) · **Redact** · **Add BG** · **Metadata** (camera, date, GPS location with a map link; remove location only or remove everything) |
| PDF | JPG or PNG (one per page), DOCX, TXT | **Edit text** (click and type, in the document's own font) · **Redact** (search, detect private details, or draw boxes; the text is really removed) · Compress · **Split** (preview the pages, tick them or type ranges like `1-3, 7, 10-`, saved as one PDF per range or all in one; or every N pages; or every page) · Rotate · Merge (drop several) · **Protect** (AES-256 password) / **Unlock** (with the password) · **Extract images** · Metadata |
| Word (.docx) | PDF (uses Microsoft Word if it's installed, otherwise a built-in renderer), TXT | — |
| Text (.txt, .md, .csv…) | PDF, DOCX | — |
| Video (MP4, MOV, MKV, WEBM, AVI, M4V…) | MP4, WEBM, MOV, **GIF** (first 20 s), **MP3** / **M4A** (just the sound). MP4 ↔ MOV is instant when the codecs allow | **Compress** (by quality, or to fit a size limit such as 10 MB for Discord or 25 MB for email; picks a sensible resolution) · **Trim** (thumbnail timeline with handles; instant, or exact-frame) · **Edit** (rotate, flip, crop to 16:9 / 9:16 / 1:1 / 4:5, speed, colour, fades, remove sound) · **Join** (drop several; reorder, then join into one) · **Resize** (1080p, 720p, 480p…) · **GIF** (pick the clip, frame rate and width) · **Mute** · **Frame** (save a still as PNG) |
| Audio (MP3, M4A, AAC, WAV, FLAC, OGG, OPUS, WMA, AIFF…) | MP3, M4A, WAV, FLAC, OGG | **Compress** (quality presets including mono Voice, or fit a size limit) · **Trim** (waveform timeline, no quality loss) · **Volume** (even out, or ±3 / ±6 dB without distortion) |

**Settings** (tray menu): trigger key (Shift, Ctrl or Alt), where results go (next to the original or a `DragShift` subfolder), JPG/WebP quality, PDF → image resolution, faster video saving, and start at login.

## The look

The menu and notifications use real **liquid-glass** rendering. DragShift captures the screen behind each surface and refracts it through the shape. A curved edge bends light, R, G and B bend by slightly different amounts (which gives the rainbow fringe), a highlight runs along the rim facing the light, and the tint adapts to what's behind it so text stays readable. The menu renders on a background thread while it pops in, so it still opens instantly. The tool windows are plain on purpose: they use your system's own title bar and follow its light or dark mode, so your file stays the focus.

## Tested on real desktops

Every push runs these jobs on GitHub's Windows, Mac and Linux machines:

- **Build:** unit tests, the portable exe and installer builds, a self-test of each build, and a silent install → run → uninstall check.
- **End-to-end:** a script moves the real mouse to drag files from File Explorer *and* the Desktop, presses Shift, drops on every conversion and tool, drives each tool window, and checks every output file (format, dimensions, page counts, encryption, metadata removed). The results table and a screen recording are saved to the `e2e-output` branch.
- **Mac end-to-end:** real Finder drags with Shift (Quartz mouse and keyboard events) through conversions, PDF tools, merging and the tool windows. Every output is checked, and the run is recorded to the `e2e-mac-output` branch.
- **Mac builds:** `DragShift.app` and the .dmg for Apple Silicon and Intel, each self-tested inside the app bundle.
- **Debian/XFCE:** builds the .deb on Debian 12, installs it, and runs the same kind of end-to-end test in Thunar under XFCE's window manager with the compositor **off**. Real XTest drags with Shift go through conversions, PDF tools, merging, the tool windows and Open With. The results and a recording are saved to the `e2e-linux-output` branch.
- **Demo video:** pushing to the `demo` branch records a showcase video.

## Credits and license

DragShift Studio is based on **[DragShift](https://github.com/llamaboi55/DragShift)**, created by **llamaboi55**. The radial menu, the liquid-glass rendering, the image, PDF and document tools, and the cross-platform build and test setup all come from that project. Thank you for making it open source.

What DragShift Studio adds: the video tools (including joining and light editing), the audio tools (with bundled [ffmpeg](https://ffmpeg.org) through [`imageio-ffmpeg`](https://github.com/imageio/imageio-ffmpeg)), progress and cancel for long jobs, and page-range PDF splitting.

DragShift Studio is free software under the [GNU AGPL-3.0](LICENSE): use it, share it and change it, and if you share a changed version, share its source code under the same license. The app bundles PyMuPDF (AGPL-3.0) and a GPL build of ffmpeg, which is why it isn't MIT as a whole. The original DragShift code is under the [MIT License](LICENSE-MIT), and that notice is kept. See [THIRD_PARTY.md](THIRD_PARTY.md) for everything that's bundled.

## Run from source

```bash
git clone https://github.com/oluwanifemi01/DragShift-Studio.git
cd DragShift-Studio
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m dragshift
```

On Windows, use `py -m venv .venv`, then `.venv\Scripts\pip` and `.venv\Scripts\python` in place of the `.venv/bin/…` commands.

If the installed DragShift is already running, quit it first: only one copy runs at a time, and a second one hands its files to the copy that's already open.

Video uses the ffmpeg that comes with the `imageio-ffmpeg` package (bundled into the app builds). To use your own build instead, set `DRAGSHIFT_FFMPEG=/path/to/ffmpeg`.

On Linux, PySide6 also needs the Qt XCB libraries: `sudo apt install libxcb-cursor0 libxkbcommon-x11-0`.

Tests: `python -m pytest -q`. Logs are written to `%LOCALAPPDATA%\DragShift\log.txt` on Windows, `~/Library/Logs/DragShift/log.txt` on Mac and `~/.local/share/DragShift/log.txt` on Linux.

