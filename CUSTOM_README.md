# Simply Love (ITGmania) — Custom Rotation & Live Search Fork

This repository is a fork of [Simply-Love/Simply-Love-SM5](https://github.com/Simply-Love/Simply-Love-SM5) designed for [ITGmania](https://github.com/itgmania/itgmania) (**v1.3.0+**). All original Simply Love theme code, assets, and ITGmania engine credits belong to their respective upstream authors under **GPL-3.0-or-later** (see [LICENSE](./LICENSE) and [README.md](./README.md)).

## Custom Additions in This Fork

### Theme Enhancements (isolated to 2 new overlays + 5 minimal hook edits)
- **Live Top Search Bar (`BGAnimations/ScreenSelectMusic overlay/TopSearchBar.lua`)**: Always-visible search bar docked above the MusicWheel (`[S]`, `[Tab]`, or mouse click) with instant filtering by title, artist, pack, and `[difficulty]`.
- **In-Game Daily Rotation & Favorites Hub (`BGAnimations/ScreenSelectMusic overlay/RotationManagerOverlay.lua`)**: In-game UI (`[R]`, header pill, or SortMenu → *Daily Rotation*) supporting Category Mix quotas, Targeted Artist/Tag fetches, live progress tracking, and automatic safe song-wheel reloads.
- **Cross-Pack Quick Favorite (`[F]` / `Select`)**: Instant favorite/unfavorite hotkey on `ScreenSelectMusic` with cross-pack unfavoriting in `Scripts/SL-FavoritesHandler.lua` so pressing `F` inside `Spotify Verified - Favorites` cleanly removes the favorite everywhere.

### Companion Tools (`companion/`)
- `companion/Data/itgmania_rotation_launcher.py`: Online daily rotation engine (Zenius-I-vanisher multi-difficulty simfile validator & sanitizer), real-time favorites sync daemon, and IPC bridge for `RotationManagerOverlay.lua`.
- `companion/Data/fork_self_updater.py`: Built-in pre-launch self-updater that checks this fork's `itgmania-release` branch via GitHub ETag caching (~0.2s when up to date, skips cleanly when offline) and atomically applies new theme + companion updates before `ITGmania.exe` opens.
- `companion/Data/rotation_gui.py` / `rotation_gui.pyw`: Desktop Tkinter GUI for configuring rotation quotas and triggering fetches.
- `companion/Launch_ITGmania_Rotation.{bat,vbs}` & `companion/Launch_Rotation_Manager.{bat,vbs}`: Windows launchers.

## Local Setup

ITGmania itself is installed locally and **not** stored in this repository.

1. **Install official ITGmania (v1.3.0 or newer)** from [itgmania/itgmania/releases](https://github.com/itgmania/itgmania/releases) (default path: `C:\Games\ITGmania`).
2. **Initial one-time deploy**:
   ```powershell
   git clone https://github.com/VictorBaezM/Simply-Love-SM5.git
   cd Simply-Love-SM5
   .\install.ps1
   ```
   *(Pass `-ItgRoot "D:\Path\To\ITGmania"` if installed somewhere other than `C:\Games\ITGmania`.)*

`install.ps1` cleanly replaces `Themes\Simply Love` (per upstream upgrade rules) and updates the companion scripts in `Data\` and the root folder without touching `Songs/`, `Save/`, or `Data\daily_rotation_state.json`.

## Fully Automatic Updates (Upstream → Fork → Local PC)

1. **GitHub Actions (Upstream → Fork):** [`.github/workflows/sync-upstream.yml`](./.github/workflows/sync-upstream.yml) checks `Simply-Love/Simply-Love-SM5` (`itgmania-release`) every Monday (and on manual trigger). Clean merges push automatically; conflicts abort safely and open a GitHub Issue.
2. **Built-In Launcher Self-Updater (Fork → Local PC):** Every time you launch via `Launch_ITGmania_Rotation.vbs` / `.bat`, `fork_self_updater.py` automatically downloads and applies any new commits from this fork before `ITGmania.exe` opens—no manual `git pull` or `install.ps1` needed. It also checks `itgmania/itgmania` once per day and displays a notice in the in-game Rotation Hub if a newer official ITGmania release is available.
3. **Pausing Auto-Updates (for local dev):** Pass `--no-update` to the launcher or set `"auto_update": false` inside `C:\Games\ITGmania\Data\fork_update_state.json`.
