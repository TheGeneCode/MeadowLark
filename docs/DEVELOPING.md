# Developing and Debugging MeadowLark

Extra information for running from source, contributing, and diagnosing download failures. For everyday use, see the [README](../README.md).

---

## Developer Setup

```sh
git clone https://github.com/TheGeneCode/MeadowLark
cd MeadowLark
uv sync
uv run python scripts/setup_pot_provider.py   # installs the vendored PO-token provider deps (needed for 1080p)
cp .env.example .env
git config core.hooksPath .githooks           # optional — see CONTRIBUTING.md "Git Hooks"
uv run python meadowlark.pyw
```

> Skipping `setup_pot_provider.py` means 1080p downloads fail with HTTP 403 and the app shows a "PO Token Providers: none" warning at startup. See [YouTube 1080p Downloads](#youtube-1080p-downloads--the-po-token-provider).

### Prerequisites

- **Python ≥ 3.11** and **[uv](https://docs.astral.sh/uv/getting-started/installation/)**
- **FFmpeg** — required for audio/podcast downloads. Install via [ffmpeg.org](https://ffmpeg.org/download.html) or a package manager, and make sure it's on `PATH`.
- **Deno** — auto-installed into `.venv/Scripts` (`.venv/bin/deno` on Linux/macOS) when you run `uv sync`.

### Linux and macOS (experimental, from source)

- On a Mac and don't want a source setup? Use the prebuilt app: [macOS (experimental, unsigned)](../README.md#macos-experimental-unsigned).
- Run with `uv run python meadowlark.pyw`.
- FFmpeg from the package manager: `apt install ffmpeg` / `brew install ffmpeg`.
- On Linux, Qt needs `libegl1 libxkbcommon0 libxcb-cursor0 libgl1 libdbus-1-3`.
- Deno lands in `.venv/bin/deno`; then run `uv run python scripts/setup_pot_provider.py`.
- Settings live in `~/.config/MeadowLark/.env` (Linux, honours `$XDG_CONFIG_HOME`) or `~/Library/Application Support/MeadowLark/.env` (macOS).
- Keep-awake falls back to a warning when no session bus/`caffeinate` is available.

---

## YouTube 1080p Downloads & the PO-Token Provider

YouTube gates 1080p (and higher) video streams behind a per-video **GVS PO token** (yt-dlp [#12482](https://github.com/yt-dlp/yt-dlp/issues/12482)). Without that token, the app can still fetch the metadata and *lower* resolutions, but every 1080p download fails at the media stage with:

```
unable to download video data: HTTP Error 403: Forbidden
```

MeadowLark mints the token with the **[bgutil-ytdlp-pot-provider](https://github.com/Brainicism/bgutil-ytdlp-pot-provider)** plugin running in **script (Deno) mode**. The plugin is a pinned dependency (installed by `uv sync`), and the Deno runtime is auto-installed into `.venv/Scripts` (`.venv/bin/deno` on Linux/macOS). The provider's generate script is **vendored** into the repo under `vendor/bgutil-pot-provider/server` (pinned to the same version as the plugin); its Node dependencies (`node_modules`) are generated once by `scripts/setup_pot_provider.py`.

### Which player client

A valid token is not always enough: some YouTube clients get cut off with a 403 partway through a download, or expose only formats yt-dlp cannot fetch. MeadowLark defaults to `tv_samsung,web_embedded` (`VID_DL_YT_PLAYER_CLIENT`): `tv_samsung` serves complete files up to 2160p with no token, and `web_embedded` is the fallback (HLS, up to 1080p). Don't add `mweb`; it brings the mid-download 403s back. If downloads start failing again, see the diagnosis steps below, and compare clients with `scripts/probe_player_clients.py`.

### What the app checks at startup

On launch MeadowLark probes the provider and, if anything is missing, shows a **"PO Token Providers: none"** warning naming the missing pieces. It looks for:

| Component | Where |
|---|---|
| Provider plugin | importable `yt_dlp_plugins.extractor.getpot_bgutil_script` (from `uv sync`) |
| Deno runtime ≥ 2.4.3 | `deno.exe` in `.venv/Scripts` (`.venv/bin/deno` on Linux/macOS; from `uv sync`) |
| Generate script | `{server_home}/src/generate_once.ts` |
| Script dependencies | `{server_home}/node_modules` |

`server_home` defaults to the vendored `vendor/bgutil-pot-provider/server` (dev) or the bundled `bgutil-server` dir (frozen build), and is overridable with the `VID_DL_POT_SERVER_HOME` environment variable.

### Setting up the provider server

> **Installer users don't need this.** The packaged build (from `installer\setup.iss`) bundles the Deno runtime, the provider plugin, and the generate script **with its `node_modules` already built** into the app's `bgutil-server` folder, so 1080p works out of the box. The steps below are only for running MeadowLark **from source**.

The generate script is already vendored in the repo, so setup is a single command:

```sh
uv run python scripts/setup_pot_provider.py
```

This runs `deno install --node-modules-linker hoisted` in `vendor/bgutil-pot-provider/server`, creating `node_modules` next to the vendored `src/generate_once.ts`, then **warms Deno's module cache** (see below). Run it once after `uv sync` — the `deno install` half is a no-op if `node_modules` already exists (unless you pass `--force`), while the warm-up runs every time and costs ~2s once warm. Then restart MeadowLark — the warning dialog should no longer appear, and 1080p downloads will succeed.

The server is installed **hoisted** (real directories, no junctions/symlinks) so the packaged build can copy it intact. A checkout installed with Deno's older linked layout is detected and migrated automatically on the next run; `--force` reinstalls from scratch.

| Flag | Default | What it does |
|---|---|---|
| `--force` | off | Re-run `deno install` even when `node_modules` already exists |
| `--skip-warm` | off | Skip the Deno module-cache warm-up. Used by CI, where the runner's cache is thrown away at the end of the job |

The script exits `0` when the dependencies are in place, `2` when Deno or the vendored server dir cannot be found, and otherwise forwards `deno install`'s exit code. A failed warm-up is a **warning, not a failure** — it prints to stderr and still exits `0`.

> If you keep the provider somewhere else, point `VID_DL_POT_SERVER_HOME` at that `server` directory (the folder containing `src/generate_once.ts` and `node_modules`).

### The Deno module cache (`DENO_DIR`)

`node_modules` alone is not enough. Deno keeps a **second** cache — the npm registry payload and the transpiled TypeScript — under `DENO_DIR` (default `%LOCALAPPDATA%\deno`, ~63 MB once filled). It is not part of the repo and not shipped in the installer.

This matters because the plugin gives its script-version probe a hard **15-second budget**. Against a cold `DENO_DIR` that probe takes ~26s and blows straight through it, so the plugin reports itself unavailable, no PO token is minted, and the download 403s — with no error naming Deno at all. Once the cache is warm the same probe takes ~1.5s.

MeadowLark fills the cache for you, so there is normally nothing to do:

- **From source:** `scripts/setup_pot_provider.py` warms it at the end of the run.
- **Installer users:** the app warms it in a background thread at startup (the first launch pulls the ~63 MB; the UI stays responsive throughout, and later launches are a no-op).

A download queued before that warm-up finishes would race the plugin's 15-second probe and lose, so the download worker waits for the warm-up to complete before starting its first item — the log shows `Preparing downloader (warming Deno cache)...` while it does. On a first launch that wait can last as long as the download of the npm payload; every later launch passes straight through.

### Diagnosing a 403 that survives all of the above

Set `VID_DL_YTDLP_VERBOSE=true` to capture yt-dlp's own diagnostic stream to `resources/ytdlp_debug.log` (rotating, 5 MB). Without it the error log holds only the final exception, which cannot distinguish "no token was minted" from "a token was minted but the served format did not carry it". Four lines in the capture settle that:

| Line | Meaning |
| --- | --- |
| `[pot:bgutil:script-deno] Generating a gvs PO Token …` | the provider ran |
| `Retrieved a gvs PO Token for <client>` | which client obtained a token |
| `Downloading N format(s): <ids>` | which formats were selected |
| `Invoking http downloader` — is `pot=` in the URL? | **decisive**: no `pot=` means the format came from a client that does not consume the token, and it will 403 on any gated video |

> The capture contains PO tokens, visitor data and signed media URLs. It is gitignored; do not paste it into issues without redacting. Leave the setting off for normal use.
