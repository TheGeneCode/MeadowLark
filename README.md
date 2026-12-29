# MeadowLark

[![Latest release](https://img.shields.io/github/v/release/TheGeneCode/MeadowLark)](https://github.com/TheGeneCode/MeadowLark/releases)
[![CI](https://github.com/TheGeneCode/MeadowLark/actions/workflows/ci.yml/badge.svg)](https://github.com/TheGeneCode/MeadowLark/actions/workflows/ci.yml)
[![License: GPL v3](https://img.shields.io/github/license/TheGeneCode/MeadowLark)](LICENSE)

A simple desktop app for downloading videos, playlists, and podcasts from YouTube and other sites. Built on top of [yt-dlp](https://github.com/yt-dlp/yt-dlp).

![MeadowLark main window](docs/screenshot.png)

> MeadowLark is meant for personal use — content you own the rights to, or that's public domain, Creative Commons, or otherwise fair to save for yourself. Respect copyright and the terms of the sites you download from. Not affiliated with YouTube, Google, or the yt-dlp project.

💛 [Sponsor this project](https://github.com/sponsors/TheGeneCode) — and consider tipping the yt-dlp [maintainers](https://github.com/yt-dlp/yt-dlp/blob/master/Maintainers.md#maintainers) that do the work that this is built on, too.

---

## Table of Contents

- [What MeadowLark Does](#what-meadowlark-does)
- [Features at a Glance](#features-at-a-glance)
- [Installation](#installation)
  - [macOS (experimental, unsigned)](#macos-experimental-unsigned)
- [First Launch](#first-launch)
- [How to Use](#how-to-use)
  - [Downloading a Single Video or Audio File](#downloading-a-single-video-or-audio-file)
  - [Downloading a Playlist](#downloading-a-playlist)
  - [Downloading Podcasts](#downloading-podcasts)
  - [Naming Folders and Categories](#naming-folders-and-categories)
  - [Live Videos](#live-videos)
- [Settings Reference](#settings-reference)
  - [Resolutions Tab](#resolutions-tab)
  - [Downloads Tab](#downloads-tab)
  - [Playlists Tab](#playlists-tab)
  - [Interface Tab](#interface-tab)
  - [Automation Tab](#automation-tab)
- [cookies.txt — What It Is and How to Get One](#cookiestxt--what-it-is-and-how-to-get-one)
- [Download History](#download-history)
- [Failed Downloads](#failed-downloads)
- [Pending Downloads](#pending-downloads)
- [Updates](#updates)
- [Troubleshooting and Development](#troubleshooting-and-development)
- [Environment Variable Reference](#environment-variable-reference)
- [Credits](#credits)
- [License](#license)

---

## What MeadowLark Does

MeadowLark lets you save videos and audio from YouTube (and hundreds of other sites) directly to your computer. You drag a URL onto the app and the file lands in your chosen folder. That's it.

It also handles:
- Bulk playlist downloads at a scheduled interval
- Podcast feeds saved as audio files
- Age-restricted videos (when you supply a cookies.txt from your browser)
- Automatically skipping videos you've already downloaded

---

## Features at a Glance

| Feature | What it does |
|---|---|
| **Drag-and-drop downloads** | Drop a URL onto any enabled resolution zone (2160 / 1440 / 1080 / 720 / 480 / 360) or the Audio zone to start downloading immediately |
| **Playlist downloader** | Point the app at a text file of playlist URLs; it downloads new entries on a schedule |
| **Podcast mode** | Downloads audio-only (m4a/mp3) and skips anything shorter than 3 minutes |
| **Archive / skip already-downloaded** | Keeps a log so videos are never downloaded twice |
| **SponsorBlock integration** | Skips sponsor segments when downloading podcasts |
| **Mark as watched** | Optionally tells YouTube a video is watched after you download it |
| **Live video queue** | Queues live streams and retries them automatically until they're available |
| **Pending download list** | Surfaces premieres/live-streams not yet available on a ⏳ button; force-download now or remove |
| **Failed download list** | Surfaces failures on a ⚠ button; review why each one failed and retry or dismiss it |

---

## Installation

> **Windows 10/11 is the supported build.** An experimental, unsigned Apple Silicon build is described [below](#macos-experimental-unsigned).

1. Go to the [Releases page](https://github.com/TheGeneCode/MeadowLark/releases) and download `MeadowLark-Setup-{version}.exe`.
2. Double-click the installer and follow the wizard. You can optionally create a desktop shortcut during setup.
3. Launch MeadowLark from the Start Menu or your desktop shortcut.

> **Seeing a blue "Windows protected your PC" screen?** That's Microsoft SmartScreen — it flags any new installer without an expensive code-signing certificate, not a sign of a problem. Click **More info**, then **Run anyway** to continue.

> **Want to check the installer is genuine?** Each release lists the installer's SHA256. In PowerShell,
> run `Get-FileHash .\MeadowLark-Setup-{version}.exe` and compare the **Hash** with the release page.
> With the [GitHub CLI](https://cli.github.com/) you can also confirm it was built by this repo's
> release workflow: `gh attestation verify MeadowLark-Setup-{version}.exe --repo TheGeneCode/MeadowLark`.

### macOS (experimental, unsigned)

- Apple Silicon (M1 or later) only. Built and smoke-tested on GitHub's macOS runners, but not yet tried on a real Mac. Report problems in an issue.
- Download `MeadowLark-macOS-{version}.zip` from the Releases page, double-click to unzip, and move `MeadowLark.app` to Applications.
- FFmpeg is included (a static Apple Silicon build from [ffmpeg.martin-riedl.de](https://ffmpeg.martin-riedl.de)); no Homebrew needed.
- **First launch on macOS 15 (Sequoia) or later:** the app is not notarized, so the first open is blocked. Open **System Settings → Privacy & Security**, scroll to the message about MeadowLark, click **Open Anyway**, and confirm. Right-click → Open no longer bypasses this on macOS 15. The Terminal alternative is `xattr -dr com.apple.quarantine /Applications/MeadowLark.app`.
- Settings, logs and lists live in `~/Library/Application Support/MeadowLark` (`.env`, `error_log.txt`, `history_log.txt`, `resources/`). Default download folders are `~/Movies` and `~/Music/Podcasts`.
- Verify: `shasum -a 256 MeadowLark-macOS-{version}.zip` against the release notes, and `gh attestation verify MeadowLark-macOS-{version}.zip --repo TheGeneCode/MeadowLark`.

---

## First Launch

The first time you open MeadowLark, a short setup wizard appears and asks two questions:

1. **Where should videos be saved?** — defaults to your `Videos` folder.
2. **Where should podcast episodes be saved?** — defaults to `Music\Podcasts`.

Pick your folders and click **OK**. The app remembers these choices in `AppData\Roaming\MeadowLark` (macOS: `~/Library/Application Support/MeadowLark`) and you won't be asked again. You can change them any time in **Settings → Downloads**.

---

## How to Use

### Downloading a Single Video or Audio File

1. Drag the URL from your browser's address bar and drop it onto one of the drop zones in the app window: one per enabled resolution (2160/1440/1080/720/480/360), plus **audio** which extracts audio only (m4a by default; change it under **Settings → Downloads**). Each zone downloads the best available quality **at or below** its number, so a video that only exists at a lower resolution still downloads rather than being skipped — and if a resolution is blocked, the download automatically retries at the next lower enabled preset.
2. The status bar at the bottom shows download progress. When it says **[ Ready ]** again, the file is in your folder.

### Queuing
MeadowLark queues tasks automatically — keep dragging/dropping without waiting. Videos and playlists download in order. Audio (podcasts/playlists) downloads concurrently while videos process, so you won't block on podcast queues.

### Downloading a Playlist

MeadowLark can batch-download entire YouTube playlists. It tracks which videos it has already downloaded and skips them on future runs.

**Set up a playlist file:**

1. Open Notepad and add one YouTube playlist per line — a full playlist URL or just the playlist ID (the part after `list=`). A line starting with `#` is a **name** for the playlists below it — see [Naming Folders and Categories](#naming-folders-and-categories).

   ```
   # My tech videos
   https://www.youtube.com/playlist?list=PLxxxxxxxxxxxxxxxx

   # Gaming channel
   https://www.youtube.com/playlist?list=PLyyyyyyyyyyyyyyyy
   ```

2. Save the file as `playlists.txt` (or any name you like).

3. In MeadowLark, open **Settings → Playlists** and use the **Browse…** button next to the relevant playlist file:
   - **Playlists file (1080p)** — full quality video
   - **Playlists file (720p)** — medium quality video
   - **Playlists file (audio)** — audio only

4. Click **Apply** and then use the matching button in the main window (**Playlists**, **720 Playlists**, or **YT Podcasts**) to run a download.

### Downloading Podcasts

Podcast mode works just like the playlist downloader but saves audio files and filters out anything shorter than 3 minutes (so shorts and trailers are skipped automatically).

1. Add YouTube channel or podcast playlist URLs to your audio playlist file (see above; see [Naming Folders and Categories](#naming-folders-and-categories) to group shows into folders).
2. Enable **Automation → Auto-check podcasts** if you want the app to check for new episodes on a schedule without you clicking anything.
3. New episodes land in your **Audio directory** (default: `Music\Podcasts`).

### Naming Folders and Categories

In any playlist file, a line that starts with `#` is a **name**. It applies to **every playlist below it, up to the next `#` line**.

In the **audio (podcast) playlist file**, that name is the folder the episodes are saved in (`<Audio directory>\<name>\`). So you can organise your podcasts two ways — and mix them in one file:

**One folder per show** — put a `#name` above every link:

```
#Pod Save America
https://www.youtube.com/playlist?list=PLaaaaaaaaaaaaaaaa
#Freakonomics
https://www.youtube.com/playlist?list=PLbbbbbbbbbbbbbbbb
```

Result: `Podcasts\Pod Save America\…` and `Podcasts\Freakonomics\…`

**Categories** — put several links under one `#name` and they share a folder:

```
#Tech News
https://www.youtube.com/playlist?list=PLcccccccccccccccc
https://www.youtube.com/playlist?list=PLdddddddddddddddd
#Politics
https://www.youtube.com/playlist?list=PLeeeeeeeeeeeeeeee
PLffffffffffffffff
```

Result: both tech shows' episodes in `Podcasts\Tech News\`, both politics shows' in `Podcasts\Politics\`.

| You write | What happens |
|---|---|
| A link with no `#name` above it | Saved in a folder named after the playlist's YouTube title. |
| A line with just `#` | Ends the current category — links below it go back to their YouTube title. |
| `#` in front of a link (`#https://…` or `#PLxxxx…`) | Pauses that playlist. It is skipped but does **not** end the category, so links below it stay in the same folder. |
| Blank lines | Ignored — they do not end a category. |
| Two `#name` lines in a row | The lower one wins. |

> **Tip:** if you pause a show that had its own `#name`, that name still applies to any un-named link further down. Give the next link its own `#name`, or add a lone `#` line.

**Video playlist files** (`playlists.txt`, `720playlists.txt`, …) read names the same way, but videos are always saved under the playlist's YouTube title (`<Video directory>\<YouTube playlist title>\`). The `#name` is only used as a fallback folder name when YouTube doesn't report the playlist's title.

### Live Videos

If a video is currently live (not yet archived), MeadowLark adds it to an internal queue and retries it every 30 minutes (configurable, see below) until the stream has ended and a recording is available. No action is required from you — just drop the URL and forget it.

---

## Settings Reference

Open Settings from the menu or toolbar. Click **Apply** to save any change.

### Resolutions Tab

| Setting | What it does |
|---|---|
| **2160 / 1440 / 1080 / 720 / 480 / 360** | One checkbox per resolution rung. Checked rungs are the ones offered elsewhere in the app; at least one must stay checked, or Apply refuses the change and warns instead. |

Each preset downloads the best available quality at or below its height — a video that only exists at a lower resolution still downloads, it is not skipped. If a resolution is blocked by YouTube, the app automatically retries at the next lower *enabled* preset. Disabling a rung here doesn't erase its playlist file or labels; it only hides its row (marked `(hidden)`) on the Playlists and Interface tabs so you can configure it before turning it on.

### Downloads Tab

| Setting | What it does |
|---|---|
| **Video directory** | Folder where downloaded videos are saved |
| **Audio directory** | Folder where podcast/audio files are saved |
| **Video format** | Container for video files: `mp4` (widest compatibility), `mkv`, or `webm` |
| **Audio format** | Format for audio files: `m4a` (recommended), `mp3`, `opus`, `flac`, or `wav` |
| **Mark watched on YouTube** | After a video downloads, automatically marks it as watched in your YouTube account. Requires a [cookies.txt](#cookiestxt--what-it-is-and-how-to-get-one) file with an active login. |

### Playlists Tab

| Setting | What it does |
|---|---|
| **Playlists file (2160p / 1440p / 1080p / 720p / 480p / 360p)** | Text file containing YouTube playlist URLs to download at that resolution. All six rungs are listed regardless of whether they're enabled on the Resolutions tab — a disabled rung's row is marked `(hidden)` but still configurable. |
| **Playlists file (audio)** | Same, but downloads audio only (podcast mode) |
| **Cookies.txt** | Path to your browser cookies export. Used for age-restricted or account gated (premium) videos and the "Mark watched" feature. See [below](#cookiestxt--what-it-is-and-how-to-get-one). |

> The playlist files are copied into AppData automatically when you browse and apply, so the originals can be moved or deleted.

### Interface Tab

| Setting | What it does |
|---|---|
| **Drop label — 2160/1440/1080/720/480/360/audio** | The text shown on each drop zone. Cosmetic only; doesn't change behavior. All six resolution rungs are listed regardless of whether they're enabled on the Resolutions tab; a disabled rung's row is marked `(hidden)`. |
| **Ready text** | Status bar text shown when the app is idle |
| **Button labels** | Rename any of the playlist/podcast buttons, one per resolution rung plus podcasts |
| **Always on top** | Keeps the MeadowLark window above all other windows |
| **Auto-check for app updates** | Checks GitHub for a new release once a week at startup and asks if you'd like any available update. Uncheck to opt out. |

### Automation Tab

| Setting | What it does |
|---|---|
| **Auto-check podcasts** | When on, the app automatically checks your podcast playlist file for new episodes |
| **Check interval** | How often to check, in minutes (5–1440). Default is 60 minutes. |
| **Hold dropped videos for SponsorBlock** | Off by default. A freshly published YouTube video dropped on a Drop Target waits until SponsorBlock has segments for it, then downloads. Held videos survive restarts and are rechecked hourly and at startup; progress shows in the log. Playlists, Skip Download and already-archived videos are not held, and neither are `/shorts/` and `/live/` links |
| **Max wait for SponsorBlock** | Longest hold, in hours after publish (1–168). Default is 24. The video then downloads without segments |

---

## cookies.txt — What It Is and How to Get One

Some videos on YouTube, or other sites, are age-restricted or require a login. MeadowLark can use a **cookies.txt** file — an export of your browser's YouTube session — to download these as if you were logged in.

The same file is needed if you enable **Mark watched on YouTube**.

### What is a cookies.txt file?

It's a plain text file containing the login tokens from your browser's session. Think of it like a temporary pass that tells websites "this is me." It does not contain your password.

### How to export one

**Option A — Browser extension (easiest)**

1. Install the **Get cookies.txt LOCALLY** extension:
   - [Chrome / Edge](https://chrome.google.com/webstore/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc)
   - [Firefox](https://addons.mozilla.org/en-US/firefox/addon/cookies-txt/)
2. Make sure you are logged into the sites you need an account for in that browser.
3. With the sites all open, click the extension icon, and click **Export**.
4. Save the file somewhere easy to find, e.g. `C:\Users\YourName\cookies.txt`.

**Option B — yt-dlp CLI (for advanced users)**

```powershell
yt-dlp --cookies-from-browser chrome --cookies cookies.txt --skip-download https://www.youtube.com
```

Replace `chrome` with `firefox`, `edge`, or `brave` as appropriate.

### Pointing MeadowLark at the file

1. Open **Settings → Playlists**.
2. Next to **Cookies.txt**, click **Browse…** and select the file you exported.
3. Click **Apply**.

> **Important:** MeadowLark reads the file in-place and does not copy it. If your browser extension keeps the file updated automatically (some do), MeadowLark will always use the latest version.

### Cookies expire

Browser cookies expire eventually (usually after a few weeks to a few months). If you start getting login errors or age-restriction errors, re-export a fresh cookies.txt and update the path in Settings.

---

## Download History

MeadowLark keeps two logs in its AppData folder:

- **history_log.txt** — a record of every successful download (title, URL, timestamp)
- **error_log.txt** — errors and failures (capped: at 1 MB it rolls over to `error_log.txt.1`, so only recent errors are kept)

You can browse past downloads inside the app in the **Download History** window. The archive file (`archive.txt`) is what yt-dlp uses internally to skip already-downloaded videos; you normally don't need to touch it. There is an **Ignore Archive?** checkbox that will download a video you have previously downloaded, if you need. Be careful to uncheck it when you no longer need it, or you could accidentally download whole playlists you've already seen.

---

## Failed Downloads

When a download fails, MeadowLark records it instead of letting it scroll past in the log. A red **⚠ N** button appears in the top-right corner showing how many failures are waiting; it is hidden entirely when there are none.

Click it to open the **Failed Downloads** window, a list of every failed item with the time it failed, the site, the download type (the resolution preset, audio, or playlist), the reason (Members only, Private, Removed, …), and the title. Hover any row to see the full error message that caused the failure. Private and removed videos show `[Title unavailable] <id>` because YouTube hides their titles from everyone but the owner; members-only videos from a playlist show their real title. An item also leaves the list by itself as soon as that video downloads successfully (from a retry, a playlist scan, or dropping it again).

While a video is listed as Private, Removed, or Members only, playlist runs and podcast checks skip it for as long as YouTube still shows it that way. It is tried again once YouTube lists it normally, and at least every 30 days. **Retry** tries it right away.

Select one or more rows (Ctrl-click, Shift-click, or Ctrl+A for all) and use — each action applies to every selected row, skipping any it can't handle:

- **Retry** — re-queues the download exactly as if you had dropped the URL again. Already-completed entries of a playlist are skipped via the archive, so only the failed parts download. If it fails a second time, it reappears in the list with a fresh timestamp.
- **Mark as Downloaded** — adds a YouTube video to the download archive so playlist scans stop retrying it (e.g. a private or deleted video), and removes it from the list.
- **Delete** — removes the item from the list without downloading it.
- **Right-click → Open in Browser** — opens each selected item's original URL so you can check whether the video still exists.

Retry is disabled for any record whose download type can no longer be recognised (for example, a record written by an older version); Delete still works on those.

The list lives in `failed_downloads.json` next to the app's other resources and survives restarts — if failures are pending when you close the app, the ⚠ button is there again at next launch.

---

## Pending Downloads

A **⏳ N** button appears in the top-right corner showing how many downloads are parked waiting to become available; it is hidden when there are none.

Click it to open the **Pending Downloads** window, a list of every parked item with its expected availability time, kind (`live` or `premiere`), download type, and title. Hover any row to see the error or reason why nothing has downloaded yet, or the URL.

Select a row and use:

- **Download Now** — force the item through the normal download pipeline immediately, ignoring its release time. If it's genuinely not available yet, it will simply re-park itself with a fresh release time.
- **Remove** — drop it from the list without downloading it.
- **Right-click → Open in Browser** — opens the original URL so you can check the video page.

The list lives in `pending_queue.json` next to the app's other resources and survives restarts — if pending downloads are waiting when you close the app, the ⏳ button is there again at next launch.

The app polls automatically every `VID_DL_LIVE_QUEUE_CHECK_INTERVAL_MINUTES` minutes (documented in the [Environment Variable Reference](#environment-variable-reference)).

---

## Updates

MeadowLark checks GitHub for new releases once a week at startup. When an update is found, a dialog appears with a download link. On Windows it offers the installer; on macOS it offers the `MeadowLark-macOS-*.zip`.

To check manually: **Settings → About → Check for Updates**.

To turn off automatic checks: **Settings → Interface → Auto-check for app updates** (uncheck).

---

## Troubleshooting and Development

- **Downloads failing with HTTP 403?** Restart the app first, then see [YouTube downloads and the PO-token provider](docs/DEVELOPING.md#youtube-1080p-downloads--the-po-token-provider).
- **Running from source or contributing?** See [Developing and Debugging](docs/DEVELOPING.md) and [CONTRIBUTING.md](CONTRIBUTING.md).

## Environment Variable Reference

Advanced users can override defaults by editing the `.env` file in `AppData\Roaming\MeadowLark\.env` (`~/.config/MeadowLark/.env` on Linux, `~/Library/Application Support/MeadowLark/.env` on macOS). Most settings are easier to change through the Settings dialog.

| Variable | Default | Description |
|---|---|---|
| `VID_DL_VIDEO_STORAGE_DIR` | `~/Videos` | Video output directory |
| `VID_DL_ARCHIVE_PATH` | `resources/archive.txt` | yt-dlp download archive |
| `VID_DL_PODCAST_MISC_OUTPUT_DIR` | `~/Music/Podcasts` | Misc podcast output directory |
| `VID_DL_ERROR_LOG` | `error_log.txt` | Error log file path |
| `VID_DL_HISTORY_LOG` | `history_log.txt` | Download history log path |
| `VID_DL_RESOURCES_DIR` | `resources` | Resources directory |
| `VID_DL_VENV_SCRIPTS` | `.venv/Scripts` (Windows), `.venv/bin` (Linux/macOS) | Virtual environment Scripts directory |
| `VID_DL_HTTP_TIMEOUT` | `120` | yt-dlp HTTP timeout (seconds) |
| `VID_DL_SOCKET_TIMEOUT` | `120` | yt-dlp socket timeout (seconds) |
| `VID_DL_HTTP_REQUEST_TIMEOUT` | `5` | External API request timeout (seconds) |
| `VID_DL_MAX_FRAGMENT_RETRIES` | `10` | Max fragment retry attempts |
| `VID_DL_PODCAST_MIN_DURATION_SECONDS` | `180` | Minimum duration to count as a podcast |
| `VID_DL_SPONSORBLOCK_CACHE_TTL_HOURS` | `6` | SponsorBlock cache TTL |
| `VID_DL_LIVE_QUEUE_CHECK_INTERVAL_MINUTES` | `30` | Live queue polling interval |
| `VID_DL_PODCAST_LOOKAHEAD_MAX_ATTEMPTS` | `5` | Max lookahead attempts for podcast fetching |
| `VID_DL_MERGE_OUTPUT_FORMAT` | `mp4` | Merge output container format |
| `VID_DL_VIDEO_FORMAT` | `mp4` | Video container: `mp4`, `mkv` or `webm` |
| `VID_DL_AUDIO_FORMAT` | `m4a` | Audio format: `m4a`, `mp3`, `opus`, `flac` or `wav` |
| `VID_DL_COOKIES_FILE` | `resources/cookies.txt` | Path to your cookies.txt export |
| `VID_DL_PODCAST_AUTO_CHECK` | `true` | Check podcast feeds on a schedule |
| `VID_DL_PODCAST_CHECK_INTERVAL_MINUTES` | `60` | Minutes between scheduled podcast checks, 5–1440 |
| `VID_DL_ALWAYS_ON_TOP` | `true` | Keep the window above others |
| `VID_DL_LABEL_READY_TEXT` | `[ Ready ]` | Status bar text when idle |
| `VID_DL_DROP_SPONSORBLOCK_HOLD` | `false` | Hold dropped YouTube videos until SponsorBlock has segments |
| `VID_DL_DROP_SPONSORBLOCK_WAIT_HOURS` | `24` | Hours after publish before downloading without segments, 1–168 |
| `VID_DL_APP_UPDATE_AUTO_CHECK` | `true` | Check for a new app release once per week at startup (set to `false` to opt out) |
| `VID_DL_APP_UPDATE_LAST_CHECKED` | _(empty)_ | ISO date of the last automatic update check; written by the app, not normally set by hand |
| `VID_DL_MARK_WATCHED` | `false` | Auto-mark downloaded YouTube videos as watched via cookies session (requires valid `cookies.txt`) |
| `VID_DL_ENABLED_RESOLUTIONS` | `1080,720` | Comma-separated resolution rungs offered by the app. Registered rungs: `2160,1440,1080,720,480,360`. Unknown/malformed entries are dropped; an empty result falls back to the default pair. Editable from **Settings → Resolutions**. |
| `VID_DL_PLAYLISTS_<HEIGHT>_FILE` | see `.env.example` | Per-rung playlist file, e.g. `VID_DL_PLAYLISTS_2160_FILE`. 1080p and 720p keep their legacy names (`VID_DL_PLAYLISTS_FILE`, `VID_DL_PLAYLISTS_720_FILE`) for backward compatibility. |
| `VID_DL_LABEL_DROP_<HEIGHT>` | rung height, e.g. `2160` | Per-rung drop-zone label |
| `VID_DL_LABEL_BTN_<HEIGHT>` | see `.env.example` | Per-rung playlist button label. 1080p and 720p keep their legacy names (`VID_DL_LABEL_BTN_PLAYLISTS`, `VID_DL_LABEL_BTN_720`). |
| `VID_DL_POT_SERVER_HOME` | `vendor/bgutil-pot-provider/server` (dev) / bundled `bgutil-server` (frozen) | PO-token provider server home (bgutil script-deno mode); must contain `src/generate_once.ts` and `node_modules` (run `scripts/setup_pot_provider.py`). See [YouTube 1080p Downloads](docs/DEVELOPING.md#youtube-1080p-downloads--the-po-token-provider). |
| `VID_DL_YT_PLAYER_CLIENT` | `tv_samsung,web_embedded` | YouTube player clients, comma-separated in priority order. See [Which player client](docs/DEVELOPING.md#which-player-client) before changing this; most other clients 403 mid-download or expose no usable formats. |
| `VID_DL_YTDLP_VERBOSE` | `false` | Capture yt-dlp's verbose output for diagnosing 403s. Contains PO tokens and signed URLs — leave off unless debugging. |
| `VID_DL_YTDLP_DEBUG_LOG` | `resources/ytdlp_debug.log` | Where that capture is written (rotating, 5 MB × 2 backups) |

## Credits

The MeadowLark icon and artwork are by **[Sidney Goulet](https://danedear.com)**. Want art for your own project? See more of her work at [danedear.com](https://danedear.com).

## License

MeadowLark's code is released under the GPL-3.0 license (see [LICENSE](LICENSE)). Bundled third-party components and their licenses: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

The icon artwork (`resources/icons/meadowlark.png`, `meadowlark.ico`, `downFrog.png`, and the images derived from them in `docs/`) is © Sidney Goulet, used with permission. It is **not** covered by the GPL. If you fork or redistribute MeadowLark under your own name, replace the icons.
