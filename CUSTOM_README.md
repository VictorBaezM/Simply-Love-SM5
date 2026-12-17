# Simply Love (ITGmania) — Custom Rotation & Live Search Fork

This repository is a fork of [Simply-Love/Simply-Love-SM5](https://github.com/Simply-Love/Simply-Love-SM5) designed for [ITGmania](https://github.com/itgmania/itgmania) (**v1.3.0+**). All original Simply Love theme code, assets, and ITGmania engine credits belong to their respective upstream authors under **GPL-3.0-or-later** (see [LICENSE](./LICENSE) and [README.md](./README.md)).

## Custom Additions in This Fork

### Theme Enhancements (isolated to 2 new overlays + 5 minimal hook edits)
- **Live Top Search Bar (`BGAnimations/ScreenSelectMusic overlay/TopSearchBar.lua`)**: Always-visible search bar docked above the MusicWheel (`[S]`, `[Tab]`, or mouse click) with instant filtering by title, artist, pack, and `[difficulty]`.
- **In-Game Daily Rotation & Favorites Hub (`BGAnimations/ScreenSelectMusic overlay/RotationManagerOverlay.lua`)**: In-game UI (`[R]`, header pill, or SortMenu → *Daily Rotation*) supporting Category Mix quotas, Targeted Artist/Tag fetches, live progress tracking, and automatic safe song-wheel reloads.
- **Cross-Pack Quick Favorite (`[F]` / `Select`)**: Instant favorite/unfavorite hotkey on `ScreenSelectMusic` with cross-pack unfavoriting in `Scripts/SL-FavoritesHandler.lua` so pressing `F` inside `Spotify Verified - Favorites` cleanly removes the favorite everywhere.

### Companion Tools (`companion/`)
- `companion/Data/itgmania_rotation_launcher.py`: Online daily rotation engine (Zenius-I-vanisher multi-difficulty simfile validator & sanitizer), real-time favorites sync daemon, and IPC bridge for `RotationManagerOverlay.lua`.
- `companion/Data/rotation_gui.py` / `rotation_gui.pyw`: Desktop Tkinter GUI for configuring rotation quotas and triggering fetches.
- `companion/Launch_ITGmania_Rotation.{bat,vbs}` & `companion/Launch_Rotation_Manager.{bat,vbs}`: Windows launchers.

## Local Setup

ITGmania itself is installed locally and **not** stored in this repository.

1. **Install official ITGmania (v1.3.0 or newer)** from [itgmania/itgmania/releases](https://github.com/itgmania/itgmania/releases) (default path: `C:\Games\ITGmania`).
2. **Clone this fork and deploy locally**:
   ```powershell
   git clone https://github.com/VictorBaezM/Simply-Love-SM5.git
   cd Simply-Love-SM5
   .\install.ps1
   ```
   *(Pass `-ItgRoot "D:\Path\To\ITGmania"` if installed somewhere other than `C:\Games\ITGmania`.)*

`install.ps1` cleanly replaces `Themes\Simply Love` (per upstream upgrade rules) and updates the companion scripts in `Data\` and the root folder without touching `Songs/`, `Save/`, or `Data\daily_rotation_state.json`.

## Automatic Upstream Sync

This fork includes [`.github/workflows/sync-upstream.yml`](./.github/workflows/sync-upstream.yml), which checks `Simply-Love/Simply-Love-SM5` (`itgmania-release`) every Monday (and can also be triggered manually in the **Actions** tab):
- If upstream updates merge cleanly with our minimal hooks, the workflow automatically pushes the updated `itgmania-release` branch.
- If an upstream refactor conflicts with one of the 5 hooked files, the workflow aborts cleanly and opens a GitHub Issue listing the exact conflicting file(s) and resolution steps.

To pull synced updates onto your local PC:
```powershell
git pull
.\install.ps1
```
