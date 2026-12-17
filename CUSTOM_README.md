# Simply Love (ITGmania) — Custom Fork & Dedicated Launcher

This repository is a fork of [Simply-Love/Simply-Love-SM5](https://github.com/Simply-Love/Simply-Love-SM5) designed for [ITGmania](https://github.com/itgmania/itgmania) (**v1.3.0+**). All original Simply Love theme code, assets, and ITGmania engine credits belong to their respective upstream authors under **GPL-3.0-or-later** (see [LICENSE](./LICENSE) and [README.md](./README.md)).

## Custom Additions in This Fork

### 1. Dedicated Native Launcher (`launcher/` → `ITGmaniaLauncher.exe`)
A standalone `.NET 10` WPF launcher that keeps stock `Program\ITGmania.exe` completely untouched and leaves **zero background processes** when you aren't playing:
- Displays installed vs. latest versions for both **ITGmania Engine** (`itgmania/itgmania`) and **Simply Love Fork** (`VictorBaezM/Simply-Love-SM5`).
- Automatically checks GitHub for updates on startup (and via **Check Updates**).
- Shows a conditional **Install Update** button **only when an update is actually found** — handling both official ITGmania engine upgrades and atomic Simply Love theme + companion updates seamlessly.
- Launches stock `Program\ITGmania.exe` with the in-game Rotation Hub & real-time Favorites Bridge attached for the duration of your play session, then exits cleanly when ITGmania closes.

### 2. Theme Enhancements (2 new overlays + 5 minimal hook edits)
- **Live Top Search Bar (`BGAnimations/ScreenSelectMusic overlay/TopSearchBar.lua`)**: Always-visible search bar docked above the MusicWheel (`[S]`, `[Tab]`, or click) with instant filtering by title, artist, pack, and `[difficulty]`.
- **In-Game Daily Rotation & Favorites Hub (`BGAnimations/ScreenSelectMusic overlay/RotationManagerOverlay.lua`)**: In-game UI (`[R]`, header pill, or SortMenu → *Daily Rotation*) supporting Category Mix quotas, Targeted Artist/Tag fetches, live progress tracking, and automatic safe song-wheel reloads.
- **Cross-Pack Quick Favorite (`[F]` / `Select`)**: Instant favorite/unfavorite hotkey on `ScreenSelectMusic` with cross-pack unfavoriting in `Scripts/SL-FavoritesHandler.lua` so pressing `F` inside `Spotify Verified - Favorites` cleanly removes the favorite everywhere.

### 3. Session Companion Engine (`companion/Data/`)
- `itgmania_rotation_launcher.py`: Online daily rotation engine (Zenius-I-vanisher multi-difficulty simfile validator & sanitizer), real-time favorites sync, and IPC bridge for `RotationManagerOverlay.lua`.
- `fork_self_updater.py`: Reusable Python updater module.
- `rotation_gui.py` / `rotation_gui.pyw`: Optional standalone Tkinter rotation form.

## Initial Setup

ITGmania itself is installed locally and **not** stored in this repository.

1. **Install official ITGmania (v1.3.0 or newer)** from [itgmania/itgmania/releases](https://github.com/itgmania/itgmania/releases) (default path: `C:\Games\ITGmania`).
2. **Clone this fork and run `install.ps1`**:
   ```powershell
   git clone https://github.com/VictorBaezM/Simply-Love-SM5.git
   cd Simply-Love-SM5
   .\install.ps1
   ```
   *(Requires .NET 10 SDK to build `ITGmaniaLauncher.exe`; pass `-ItgRoot "D:\Path\To\ITGmania"` if installed elsewhere.)*

`install.ps1` cleanly replaces `Themes\Simply Love`, updates `Data\` companion scripts, compiles `ITGmaniaLauncher.exe` into `C:\Games\ITGmania\`, and creates an **ITGmania Launcher** Desktop shortcut (pinnable to Taskbar & Start Menu) without touching `Songs/`, `Save/`, `Program\ITGmania.exe`, or `Data\daily_rotation_state.json`.

## Automatic Upstream Sync

[`.github/workflows/sync-upstream.yml`](./.github/workflows/sync-upstream.yml) checks `Simply-Love/Simply-Love-SM5` (`itgmania-release`) every Monday (and on manual trigger):
- Clean upstream merges push automatically to this fork; the next time you open **ITGmania Launcher**, the **Install Update** button appears automatically so you can apply it in one click.
- If an upstream refactor conflicts with one of the 5 hooked files, the workflow aborts safely and opens a GitHub Issue with exact resolution steps.
