# Simply Love (ITGmania) — Custom Fork & Dedicated Launcher

This repository is a fork of [Simply-Love/Simply-Love-SM5](https://github.com/Simply-Love/Simply-Love-SM5) designed for [ITGmania](https://github.com/itgmania/itgmania) (**v1.3.0+**). All original Simply Love theme code, assets, and ITGmania engine credits belong to their respective upstream authors under **GPL-3.0-or-later** (see [LICENSE](./LICENSE) and [README.md](./README.md)).

## Quick Install (1 Download — Recommended)

Anyone can get started with just one file—no Git, PowerShell, or .NET runtime required:

1. Download **`ITGmaniaLauncher.exe`** from the [**Latest Release**](https://github.com/VictorBaezM/Simply-Love-SM5/releases/latest).
2. Run `ITGmaniaLauncher.exe` and click **Install ITGmania & Fork**:
   - Downloads and launches the official ITGmania installer (`itgmania/itgmania`) if ITGmania isn't installed yet.
   - Automatically downloads and applies this Simply Love custom fork + companion scripts on top.
3. Click **Play ITGmania** — the launcher starts ITGmania (with the session companion attached) and closes itself immediately.

*(Optional: Install Python 3 if you want the online Zenius-I-vanisher Daily Rotation & real-time Favorites Sync bridge; without Python, ITGmania and the live Top Search Bar still launch and work normally.)*

## Custom Additions in This Fork

### 1. Dedicated Native Launcher (`launcher/` → `ITGmaniaLauncher.exe`)
A standalone `.NET 10` WPF launcher that keeps stock `Program\ITGmania.exe` completely untouched and leaves **zero background processes** when you aren't playing:
- Displays installed vs. latest versions for both **ITGmania Engine** (`itgmania/itgmania`) and **Simply Love Fork** (`VictorBaezM/Simply-Love-SM5`).
- Automatically checks GitHub on startup (and anytime via **Check Updates**).
- Shows a conditional **Install / Update** button **only when an install or update is needed** — seamlessly handling first-time setup, official ITGmania upgrades, and atomic Simply Love theme + companion updates.
- Closes itself automatically the moment you click **Play ITGmania**.

### 2. Theme Enhancements (2 new overlays + 5 minimal hook edits)
- **Live Top Search Bar (`BGAnimations/ScreenSelectMusic overlay/TopSearchBar.lua`)**: Always-visible search bar docked above the MusicWheel (`[S]`, `[Tab]`, or click) with instant filtering by title, artist, pack, and `[difficulty]`.
- **In-Game Daily Rotation & Favorites Hub (`BGAnimations/ScreenSelectMusic overlay/RotationManagerOverlay.lua`)**: In-game UI (`[R]`, header pill, or SortMenu → *Daily Rotation*) supporting Category Mix quotas, Targeted Artist/Tag fetches, live progress tracking, and automatic safe song-wheel reloads.
- **Cross-Pack Quick Favorite (`[F]` / `Select`)**: Instant favorite/unfavorite hotkey on `ScreenSelectMusic` with cross-pack unfavoriting in `Scripts/SL-FavoritesHandler.lua` so pressing `F` inside `Spotify Verified - Favorites` cleanly removes the favorite everywhere.

### 3. Session Companion Engine (`companion/Data/`)
- `itgmania_rotation_launcher.py`: Online daily rotation engine (Zenius-I-vanisher multi-difficulty simfile validator & sanitizer), real-time favorites sync, and IPC bridge for `RotationManagerOverlay.lua`.
- `fork_self_updater.py`: Reusable Python updater module.
- `rotation_gui.py` / `rotation_gui.pyw`: Optional standalone Tkinter rotation form.

## Developer / Local Build Setup

If you want to build and deploy from a local clone:
```powershell
git clone https://github.com/VictorBaezM/Simply-Love-SM5.git
cd Simply-Love-SM5
.\install.ps1
```
*(Pass `-ItgRoot "D:\Path\To\ITGmania"` if installed somewhere other than `C:\Games\ITGmania`.)*

## Automatic Upstream Sync & Releases

- **Upstream Sync (`.github/workflows/sync-upstream.yml`):** Checks `Simply-Love/Simply-Love-SM5` (`itgmania-release`) every Monday (and on manual trigger). Clean merges push automatically; conflicts abort safely and open a GitHub Issue.
- **Launcher Releases (`.github/workflows/release-launcher.yml`):** Pushing a `launcher-v*` tag (or running manually in **Actions**) automatically builds and attaches the standalone self-contained `ITGmaniaLauncher.exe` to GitHub Releases.
