"""
ITGmania Online Trending Daily Rotation & Favorites Synchronization Manager
=============================================================================
Automates daily song rotation from Zenius-I-vanisher (Z-I-v) online trending DDR simfiles.

Features:
1. Online Trending Daily Rotation:
   - Connects to Z-I-v every new day.
   - Scrapes today's latest active and top trending DDR community simfiles.
   - Runs strict pre-ingestion checks: valid 4-panel dance-single steps, valid audio,
     and MULTI-DIFFICULTY only (minimum 2–5 difficulties, rejects single-diff).
   - Installs a fresh batch into 'Spotify Verified - Daily Rotation'.
   - Fallback: If offline, rotates fresh tracks from local library.
2. Favorites Protection:
   - Any rotation song favorited (using the 'F' key or controller) is permanently
     saved into 'Spotify Verified - Favorites' before the rotation changes.
3. Instant Wheel Updates:
   - Clears stale cache entries so ITGmania immediately displays the new batch.
"""

import os
import sys
import time
import json
import random
import shutil
import subprocess
import urllib.request
import urllib.parse
import urllib.error
import re
import io
import zipfile
import html
import threading
import ctypes
from pathlib import Path
from datetime import datetime, date
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed, wait as futures_wait, FIRST_COMPLETED

if sys.stdout is None:
    sys.stdout = io.StringIO()
if sys.stderr is None:
    sys.stderr = io.StringIO()

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass

ITG_ROOT = Path(r"C:\Games\ITGmania")
SONGS_DIR = ITG_ROOT / "Songs"
DATA_DIR = ITG_ROOT / "Data"
PROGRAM_DIR = ITG_ROOT / "Program"
EXE_PATH = PROGRAM_DIR / "ITGmania.exe"

ROTATION_PACK = SONGS_DIR / "Spotify Verified - Daily Rotation"
FAVORITES_PACK = SONGS_DIR / "Spotify Verified - Favorites"
STATE_FILE = DATA_DIR / "daily_rotation_state.json"
CACHE_DIR = Path(os.path.expandvars(r"%APPDATA%\ITGmania\Cache\Songs"))
SAVE_DIR = Path(os.path.expandvars(r"%APPDATA%\ITGmania\Save"))
PROFILE_DIR = SAVE_DIR / "LocalProfiles" / "00000000"
FAVORITES_TXT = PROFILE_DIR / "favorites.txt"
BRIDGE_DIR = SAVE_DIR / "RotationBridge"
BRIDGE_CMD_FILE = BRIDGE_DIR / "command.json"
BRIDGE_STATUS_FILE = BRIDGE_DIR / "status.json"
STAGING_DIR = DATA_DIR / "_staging"

DEFAULT_CATEGORY_QUOTAS = {
    "Rhythm Game": 3,
    "Electronic": 3,
    "Subject & Anime Themes": 3,
    "Rock & Alternative": 3,
    "Remixes": 3
}

OLD_ROTATION = SONGS_DIR / "00 Daily Rotation"
OLD_FAVORITES = SONGS_DIR / "00 Favorites"

HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}

def sanitize_filename(name):
    return re.sub(r'[\\/*?:"<>|]', '_', name).strip()

def _is_valid_signature(sig):
    """Returns False for corrupted/poisoned signatures with empty artist or empty title (e.g. 'base:ado:')."""
    if not sig or not isinstance(sig, str):
        return False
    parts = sig.split(":", 2)
    if len(parts) != 3:
        return False
    kind, artist_norm, title_norm = parts
    return kind in ("base", "remix") and len(title_norm.strip()) > 0

def load_state():
    if STATE_FILE.exists():
        try:
            st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(st, dict) and isinstance(st.get("history_signatures"), list):
                cleaned = [s for s in st["history_signatures"] if _is_valid_signature(s)]
                st["history_signatures"] = cleaned
            return st
        except Exception:
            pass
    return {"last_date": "", "recent_ids": [], "recent_names": [], "history_signatures": []}

def save_state(state):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")

def get_favorited_song_names():
    if not FAVORITES_TXT.exists():
        return set(), set()
    fav_paths = set()
    fav_names = set()
    try:
        txt = FAVORITES_TXT.read_text(encoding="utf-8", errors="ignore")
        for line in txt.splitlines():
            line = line.strip()
            if line and not line.startswith("---"):
                norm = line.replace("\\", "/").strip("/")
                fav_paths.add(norm)
                song_folder = norm.split("/")[-1].strip()
                if song_folder:
                    fav_names.add(song_folder.lower())
    except Exception as e:
        print(f"[Favorites] Error reading favorites.txt: {e}")
    return fav_paths, fav_names

def clear_pack_cache(pack_name):
    if not CACHE_DIR.exists():
        return
    cleared = 0
    prefix = f"Songs_{pack_name}_"
    for f in CACHE_DIR.iterdir():
        if f.name.startswith(prefix) or pack_name in f.name:
            try:
                f.unlink()
                cleared += 1
            except Exception:
                pass
    if cleared > 0:
        print(f"[Cache] Cleared {cleared} cache entries for '{pack_name}'")

def _atomic_copy_song_folder(src_dir, dest_pack, folder_name):
    """Copies a song folder into a staging area first, then moves it atomically into dest_pack."""
    dest_pack.mkdir(parents=True, exist_ok=True)
    dest = dest_pack / folder_name
    if dest.exists():
        return False
    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    tmp_dir = STAGING_DIR / f"copy_{int(time.time() * 1000)}_{random.randint(1000, 9999)}"
    try:
        shutil.copytree(src_dir, tmp_dir)
        shutil.move(str(tmp_dir), str(dest))
        return True
    finally:
        if tmp_dir.exists():
            try:
                shutil.rmtree(tmp_dir)
            except Exception:
                pass

def queue_pending_delete(folder_path):
    """Queues a song folder for safe deletion after ITGmania exits."""
    state = load_state()
    pending = list(state.get("pending_deletes", []))
    norm = str(Path(folder_path))
    if norm not in pending:
        pending.append(norm)
        state["pending_deletes"] = pending
        save_state(state)

def process_pending_deletes(log_cb=None):
    """Safely deletes queued song folders when ITGmania is NOT running."""
    state = load_state()
    pending = list(state.get("pending_deletes", []))
    if not pending:
        return 0
    remaining = []
    deleted = 0
    touched_packs = set()
    for p_str in pending:
        p = Path(p_str)
        if not p.exists():
            continue
        try:
            parent_name = p.parent.name
            shutil.rmtree(p)
            deleted += 1
            touched_packs.add(parent_name)
            msg = f"[Cleanup] Removed deferred folder: {parent_name}/{p.name}"
            if log_cb:
                log_cb(msg)
            else:
                print(msg)
        except Exception:
            remaining.append(p_str)
    state["pending_deletes"] = remaining
    save_state(state)
    for pack in touched_packs:
        clear_pack_cache(pack)
    return deleted

def _prune_deleted_songs_from_favorites_txt(deleted_folder_names_lower, log_cb=None):
    """Removes any entries in favorites.txt whose song folder was manually deleted from Favorites."""
    if not deleted_folder_names_lower or not FAVORITES_TXT.exists():
        return 0
    try:
        raw_lines = FAVORITES_TXT.read_text(encoding="utf-8", errors="ignore").splitlines()
        kept = []
        seen_folders = set()
        pruned = 0
        for line in raw_lines:
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("---"):
                kept.append(stripped)
                continue
            norm = stripped.replace("\\", "/").strip("/")
            folder_lower = norm.split("/")[-1].strip().lower()
            if folder_lower in deleted_folder_names_lower:
                pruned += 1
                msg = f"[Favorites] Pruned manually deleted song from favorites.txt: {norm.split('/')[-1]}"
                if log_cb:
                    log_cb(msg)
                else:
                    print(msg)
                continue
            if folder_lower in seen_folders:
                continue
            seen_folders.add(folder_lower)
            kept.append(stripped)
        if pruned > 0 or len(kept) < len([l for l in raw_lines if l.strip()]):
            FAVORITES_TXT.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
        return pruned
    except Exception as e:
        print(f"[Favorites] Error pruning favorites.txt: {e}")
        return 0

def sync_favorites(fav_paths, fav_names, log_cb=None, allow_delete=True):
    """
    Syncs favorited songs into 'Spotify Verified - Favorites'.
    - Detects songs manually deleted from the Favorites folder (via ITGmania Delete Song or Explorer)
      and prunes them from favorites.txt instead of re-adding them on next launch!
    - When allow_delete=False (live ITGmania session), newly favorited songs are copied atomically
      while unfavorited folders are deferred for safe cleanup on exit.
    Returns (added_count, removed_or_queued_count).
    """
    def emit(m):
        if log_cb:
            log_cb(m)
        else:
            print(m)

    FAVORITES_PACK.mkdir(parents=True, exist_ok=True)
    added_count = 0
    removed_count = 0
    existing_in_fav = {d.name.lower(): d for d in FAVORITES_PACK.iterdir() if d.is_dir()}

    # 1. Detect songs previously in Favorites that the user explicitly deleted from disk
    state = load_state()
    known_prev = set(state.get("known_favorites_folders", []))
    user_deleted = {name for name in known_prev if name not in existing_in_fav and name in fav_names}
    if user_deleted:
        _prune_deleted_songs_from_favorites_txt(user_deleted, log_cb=log_cb)
        fav_paths, fav_names = get_favorited_song_names()
        removed_count += len(user_deleted)

    # 2. Copy genuinely new favorited songs atomically into Favorites
    for fav_rel in fav_paths:
        parts = fav_rel.split("/")
        if len(parts) >= 2:
            pack_name, song_folder = parts[0], parts[1]
            src = SONGS_DIR / pack_name / song_folder
            if not src.exists():
                src = ROTATION_PACK / song_folder

            if src.exists() and song_folder.lower() not in existing_in_fav:
                emit(f"[Favorites] Preserving favorited song in 'Favorites': {song_folder}")
                if _atomic_copy_song_folder(src, FAVORITES_PACK, song_folder):
                    existing_in_fav[song_folder.lower()] = FAVORITES_PACK / song_folder
                    added_count += 1

    # 3. Remove (or queue for exit cleanup) songs unfavorited in favorites.txt
    for name_lower, d in list(existing_in_fav.items()):
        if name_lower not in fav_names:
            if allow_delete:
                emit(f"[Favorites] Removing unfavorited song from 'Favorites': {d.name}")
                try:
                    shutil.rmtree(d)
                    del existing_in_fav[name_lower]
                    removed_count += 1
                except Exception as e:
                    emit(f"[Favorites] Deferred removal for busy folder {d.name}: {e}")
                    queue_pending_delete(d)
            else:
                emit(f"[Favorites] Unfavorited '{d.name}' (queued safe folder cleanup on game exit)")
                queue_pending_delete(d)
                removed_count += 1

    # 4. Persist snapshot of folders currently in Favorites so future deletions are detected cleanly
    state = load_state()
    state["known_favorites_folders"] = sorted(existing_in_fav.keys())
    save_state(state)

    if allow_delete and (added_count > 0 or removed_count > 0):
        clear_pack_cache("Spotify Verified - Favorites")
    return added_count, removed_count

def validate_simfile_zip(zip_bytes):
    try:
        z = zipfile.ZipFile(io.BytesIO(zip_bytes))
        names = [
            n for n in z.namelist()
            if not n.startswith('__MACOSX/') and not os.path.basename(n).startswith('._')
        ]

        chart_candidates = [n for n in names if n.lower().endswith(('.ssc', '.sm'))]
        # Prefer .ssc first (matching ITGmania's precedence), then .sm
        chart_candidates.sort(key=lambda n: (0 if n.lower().endswith('.ssc') else 1, n))
        if not chart_candidates:
            return False, "No .sm/.ssc chart file in archive"

        audio_names = [n for n in names if n.lower().endswith(('.mp3', '.ogg', '.wav'))]
        if not audio_names:
            return False, "No audio file (.mp3/.ogg/.wav) in archive"

        largest_audio = max(z.getinfo(n).file_size for n in audio_names)
        if largest_audio < 400000:
            return False, f"Audio too small ({largest_audio} bytes)"

        def _parse_chart_file(cname):
            ct = z.read(cname).decode('utf-8', errors='ignore')
            bpms_m = re.search(r'#BPMS:([^;]*);', ct, re.I)
            if not bpms_m or not bpms_m.group(1).strip():
                return None, "Missing or invalid #BPMS"
            dsc = []
            if '#NOTEDATA:' in ct.upper():
                for sec in re.split(r'#NOTEDATA\s*:', ct, flags=re.I)[1:]:
                    st = re.search(r'#STEPSTYPE\s*:([^;]+);', sec, re.I)
                    df = re.search(r'#DIFFICULTY\s*:([^;]+);', sec, re.I)
                    mt = re.search(r'#METER\s*:([^;]+);', sec, re.I)
                    nm = re.search(r'#NOTES\s*:\s*([^;]+);', sec, re.I | re.DOTALL)
                    if st and 'dance-single' in st.group(1).lower() and df and nm:
                        nd = nm.group(1)
                        steps = sum(1 for m in nd.split(',') for l in m.splitlines() if any(c in '124' for c in l.strip()[:4]))
                        if steps > 0:
                            dsc.append({
                                'diff': df.group(1).strip(),
                                'meter': mt.group(1).strip() if mt else '?',
                                'steps': steps
                            })
            else:
                for b in re.findall(r'#NOTES\s*:([^;]+);', ct, re.I | re.DOTALL):
                    parts = [p.strip() for p in b.split(':')]
                    if len(parts) >= 6 and 'dance-single' in parts[0].lower():
                        nd = parts[5]
                        steps = sum(1 for m in nd.split(',') for l in m.splitlines() if any(c in '124' for c in l.strip()[:4]))
                        if steps > 0:
                            dsc.append({
                                'diff': parts[2],
                                'meter': parts[3],
                                'steps': steps
                            })
            if len(dsc) < 2:
                return None, f"Only {len(dsc)} difficulty present (multi-diff required)"
            return (ct, dsc), None

        chart_txt = None
        dance_single_charts = []
        last_err = "No valid chart"
        for cname in chart_candidates:
            parsed, err = _parse_chart_file(cname)
            if parsed:
                chart_txt, dance_single_charts = parsed
                break
            last_err = err

        if not chart_txt:
            return False, last_err

        title_m = re.search(r'#TITLE:([^;]*);', chart_txt, re.I)
        subtitle_m = re.search(r'#SUBTITLE:([^;]*);', chart_txt, re.I)
        title_tr_m = re.search(r'#TITLETRANSLIT:([^;]*);', chart_txt, re.I)
        subtitle_tr_m = re.search(r'#SUBTITLETRANSLIT:([^;]*);', chart_txt, re.I)
        artist_m = re.search(r'#ARTIST:([^;]*);', chart_txt, re.I)
        artist_tr_m = re.search(r'#ARTISTTRANSLIT:([^;]*);', chart_txt, re.I)
        credit_m = re.search(r'#CREDIT:([^;]*);', chart_txt, re.I)
        parsed_title = title_m.group(1).strip() if title_m else ""
        parsed_subtitle = subtitle_m.group(1).strip() if subtitle_m else ""
        parsed_title_tr = title_tr_m.group(1).strip() if title_tr_m else ""
        parsed_subtitle_tr = subtitle_tr_m.group(1).strip() if subtitle_tr_m else ""
        parsed_artist = artist_m.group(1).strip() if artist_m else ""
        parsed_artist_tr = artist_tr_m.group(1).strip() if artist_tr_m else ""
        parsed_credit = credit_m.group(1).strip() if credit_m else ""

        full_display_title = f"{parsed_title} {parsed_subtitle}".strip() if parsed_subtitle else parsed_title

        return True, {
            'title': full_display_title or parsed_title,
            'main_title': parsed_title,
            'subtitle': parsed_subtitle,
            'title_translit': f"{parsed_title_tr} {parsed_subtitle_tr}".strip(),
            'artist': parsed_artist,
            'artist_translit': parsed_artist_tr,
            'credit': parsed_credit,
            'charts': dance_single_charts,
            'diff_count': len(dance_single_charts),
            'zip_file': z
        }
    except Exception as e:
        return False, str(e)

ALLOWED_DANCE_STYLES = {
    "dance-single",
    "dance-double",
    "dance-solo",
    "dance-couple",
    "dance-routine",
    "dance-threepanel",
}

def _detect_image_format(file_path):
    """Detects real image format from file magic bytes to prevent RageSurface_Load_PNG crashes."""
    try:
        data = file_path.read_bytes()
        if len(data) < 16:
            return None
        if data[:8] == b'\x89PNG\r\n\x1a\n':
            if b'IEND' not in data[-64:]:
                return None  # truncated PNG
            return 'png'
        if data[:3] == b'\xff\xd8\xff':
            return 'jpg'
        if data[:2] == b'BM':
            return 'bmp'
        if data[:4] == b'GIF8':
            return 'gif'
    except Exception:
        pass
    return None

def _strip_non_dance_sm_blocks(txt):
    """Removes all non-dance #NOTES blocks (iidx-*, bm-*, pnm-*, ez2-*, maniax-*, etc.) from .sm files."""
    def _filter_block(match):
        block = match.group(0)
        body = match.group(1)
        first_colon = body.find(':')
        if first_colon == -1:
            return ""
        stype = body[:first_colon].strip().lower()
        if stype in ALLOWED_DANCE_STYLES:
            return block
        return ""

    # Match each #NOTES: ... ; block
    cleaned = re.sub(r'#NOTES:\s*([^;]*);', _filter_block, txt, flags=re.I | re.S)
    # Strip legacy obsolete headers that trigger parser warnings
    cleaned = re.sub(r'^\s*#(MENUCOLOR|METERTYPE|LISTSORT):[^;]*;\s*\r?\n?', '', cleaned, flags=re.I | re.M)
    return cleaned

def _strip_non_dance_ssc_blocks(txt):
    """Removes all non-dance #NOTEDATA sections from .ssc files."""
    parts = re.split(r'(?=#NOTEDATA\s*:)', txt, flags=re.I)
    if len(parts) <= 1:
        return txt
    header = parts[0]
    kept = [header]
    for sec in parts[1:]:
        m = re.search(r'#STEPSTYPE\s*:\s*([^;]+);', sec, flags=re.I)
        if m and m.group(1).strip().lower() in ALLOWED_DANCE_STYLES:
            kept.append(sec)
    return "".join(kept)

def sanitize_extracted_simfile_folder(song_dir):
    """
    Hardens an extracted simfile folder before ITGmania loads it:
    1. Fixes misnamed JPEG-as-.png images and removes corrupt/truncated images.
    2. Strips crash-inducing non-dance chart styles (iidx-*, bm-*, pnm-*, ez2-*, maniax-*, etc.).
    3. Repairs #MUSIC, #BANNER, #BACKGROUND, #JACKET, and #CDTITLE paths to match real files.
    """
    song_dir = Path(song_dir)
    if not song_dir.exists() or not song_dir.is_dir():
        return

    rename_map = {}
    image_exts = {'.png', '.jpg', '.jpeg', '.bmp', '.gif'}

    for f in list(song_dir.iterdir()):
        if not f.is_file():
            continue
        ext = f.suffix.lower()
        if ext in image_exts:
            real_fmt = _detect_image_format(f)
            if real_fmt is None:
                # Remove corrupt/truncated image so RageSurface_Load_PNG never crashes
                try:
                    f.unlink()
                except Exception:
                    pass
                continue
            if ext == '.png' and real_fmt == 'jpg':
                new_path = f.with_suffix('.jpg')
                if new_path.exists():
                    new_path = f.with_name(f.stem + "_fixed.jpg")
                try:
                    f.rename(new_path)
                    rename_map[f.name.lower()] = new_path.name
                except Exception:
                    pass

    files_in_dir = [f for f in song_dir.iterdir() if f.is_file()]
    files_lower = {f.name.lower(): f.name for f in files_in_dir}
    audio_files = [f for f in files_in_dir if f.suffix.lower() in ('.ogg', '.mp3', '.wav')]
    image_files = [f for f in files_in_dir if f.suffix.lower() in image_exts]

    primary_audio = max(audio_files, key=lambda f: f.stat().st_size).name if audio_files else None

    # Best-effort fallback image matching if a header points to a missing filename
    fallback_bg = next((f.name for f in image_files if '-bg' in f.stem.lower() or 'background' in f.stem.lower()), None)
    fallback_cd = next((f.name for f in image_files if 'cdtitle' in f.stem.lower()), None)
    fallback_jacket = next((f.name for f in image_files if 'jacket' in f.stem.lower()), None)
    fallback_bn = next(
        (f.name for f in image_files
         if f.name != fallback_bg and f.name != fallback_cd and f.name != fallback_jacket),
        None
    )

    def _resolve_asset(tag_val, fallback_name):
        val = tag_val.strip()
        if not val:
            return fallback_name or ""
        low = os.path.basename(val).lower()
        if low in rename_map:
            return rename_map[low]
        if low in files_lower:
            return files_lower[low]
        # Try matching stem across extensions (e.g., foo.png -> foo.jpg)
        stem = Path(low).stem
        for fl, orig in files_lower.items():
            if Path(fl).stem == stem and Path(fl).suffix.lower() in image_exts:
                return orig
        return fallback_name or ""

    for cf in files_in_dir:
        ext = cf.suffix.lower()
        if ext not in ('.sm', '.ssc'):
            continue
        try:
            txt = cf.read_text(encoding='utf-8', errors='ignore')
            if ext == '.sm':
                txt = _strip_non_dance_sm_blocks(txt)
            else:
                txt = _strip_non_dance_ssc_blocks(txt)

            if primary_audio:
                txt = re.sub(r'#MUSIC:[^;]*;', f'#MUSIC:{primary_audio};', txt, flags=re.I)

            for tag, fb in (
                ("BANNER", fallback_bn),
                ("BACKGROUND", fallback_bg),
                ("CDTITLE", fallback_cd),
                ("JACKET", fallback_jacket),
            ):
                def _repl_tag(m, _tag=tag, _fb=fb):
                    resolved = _resolve_asset(m.group(1), _fb)
                    return f'#{_tag}:{resolved};'
                txt = re.sub(rf'#{tag}:([^;]*);', _repl_tag, txt, flags=re.I)

            cf.write_text(txt, encoding='utf-8')
        except Exception:
            pass

    # If a folder contains both .ssc and .sm, ensure an empty/non-dance .ssc doesn't shadow a valid .sm!
    ssc_files = [f for f in song_dir.iterdir() if f.is_file() and f.suffix.lower() == '.ssc']
    sm_files = [f for f in song_dir.iterdir() if f.is_file() and f.suffix.lower() == '.sm']
    if ssc_files and sm_files:
        for ssc in ssc_files:
            try:
                stxt = ssc.read_text(encoding='utf-8', errors='ignore')
                if 'dance-single' not in stxt.lower():
                    ssc.unlink()
            except Exception:
                pass

def extract_simfile_to_folder(bundle_info, zip_bytes, target_dir, sf_id=None):
    tmp_dir = None
    try:
        t = bundle_info['title'] or "Unknown"
        a = bundle_info['artist'] or "Unknown"
        folder_name = sanitize_filename(f"{t} - {a}") if a != "Unknown" else sanitize_filename(t)
        final_dir = target_dir / folder_name
        if final_dir.exists():
            if sf_id:
                folder_name = sanitize_filename(f"{folder_name} ({sf_id})")
                final_dir = target_dir / folder_name
            if final_dir.exists():
                return True, folder_name

        # Extract into staging directory first, sanitize completely, then move atomically into Songs/
        STAGING_DIR.mkdir(parents=True, exist_ok=True)
        tmp_dir = STAGING_DIR / f"dl_{int(time.time() * 1000)}_{random.randint(1000, 9999)}"
        tmp_dir.mkdir(parents=True, exist_ok=True)

        z = zipfile.ZipFile(io.BytesIO(zip_bytes))
        for member in z.infolist():
            if member.is_dir():
                continue
            if member.filename.startswith('__MACOSX/'):
                continue
            fname = os.path.basename(member.filename)
            if not fname or fname.startswith('._'):
                continue
            clean_name = sanitize_filename(fname)
            dest = tmp_dir / clean_name
            with z.open(member) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)

        # Sanitize charts, images, and headers BEFORE moving into ITGmania's Songs/ folder
        sanitize_extracted_simfile_folder(tmp_dir)

        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp_dir), str(final_dir))
        tmp_dir = None
        return True, folder_name
    except Exception as e:
        return False, str(e)
    finally:
        if tmp_dir and tmp_dir.exists():
            try:
                shutil.rmtree(tmp_dir)
            except Exception:
                pass

REMIX_REGEX = re.compile(
    r'\b(remix|vip|bootleg|flip|rework|re-work|re-edit)\b|\([^)]*(remix|mix|edit|version|ver\.)[^)]*\)|-[^-]*(remix|mix|edit)-',
    re.IGNORECASE
)

def normalize_string(s):
    """Unicode-safe normalizer: preserves Japanese/Korean/accented characters so non-ASCII titles never collapse to empty!"""
    if not s:
        return ""
    s = html.unescape(str(s))
    s = re.sub(r'[^\w]', '', s.lower(), flags=re.UNICODE).replace('_', '')
    return s

def get_song_signature(title, artist="", genre="", extra_title_hint=""):
    title_clean = html.unescape(str(title or "")).strip()
    artist_clean = html.unescape(str(artist or "")).strip()
    hint_clean = html.unescape(str(extra_title_hint or "")).strip()

    is_remix = (
        (genre.lower() == "remixes")
        or bool(REMIX_REGEX.search(title_clean))
        or bool(REMIX_REGEX.search(hint_clean))
    )
    norm_artist = normalize_string(artist_clean)

    if is_remix:
        norm_full = normalize_string(title_clean) or normalize_string(hint_clean)
        sig = f"remix:{norm_artist}:{norm_full}"
        return is_remix, sig, norm_full
    else:
        base_title = re.sub(r'\s*[\(\[\{].*?[\)\]\}]', '', title_clean)
        norm_base = normalize_string(base_title)
        if not norm_base:
            norm_base = normalize_string(title_clean) or normalize_string(hint_clean)
        sig = f"base:{norm_artist}:{norm_base}"
        return is_remix, sig, norm_base

def scan_current_rotation_signatures():
    """Returns normalized signatures of songs currently sitting inside Daily Rotation."""
    signatures = set()
    if ROTATION_PACK.exists():
        for song_dir in ROTATION_PACK.iterdir():
            if song_dir.is_dir():
                folder = song_dir.name
                t, a = folder.split(" - ", 1) if " - " in folder else (folder, "")
                genre = "Remixes" if REMIX_REGEX.search(folder) else ""
                _, sig, _ = get_song_signature(t, a, genre)
                if _is_valid_signature(sig):
                    signatures.add(sig)
    return signatures

def scan_existing_library_signatures():
    signatures = set()
    for pack in SONGS_DIR.iterdir():
        if not pack.is_dir() or "Daily Rotation" in pack.name:
            continue
        if "Spotify" in pack.name:
            for song_dir in pack.iterdir():
                if song_dir.is_dir():
                    folder = song_dir.name
                    if " - " in folder:
                        t, a = folder.split(" - ", 1)
                    else:
                        t, a = folder, ""
                    genre = "Remixes" if "remix" in folder.lower() else ""
                    _, sig, _ = get_song_signature(t, a, genre)
                    signatures.add(sig)
    return signatures

GENRE_TARGETS = {
    "Rhythm Game": {
        "artists": [
            "Camellia", "kors k", "t+pazolite", "lapix", "USAO", "Sakuzyo", "Laur", 
            "RoughSketch", "REDALiCE", "P*Light", "Kobaryo", "dj TAKA", "TAG", "NAOKI", 
            "Ryu*", "Tatsh", "DJ YOSHITAKA", "Cranky", "void", "xi", "Team Grimoire", 
            "BlackY", "aran", "DJ Genki", "cosMo@Bousou-P", "LeaF", "Massive New Krew",
            "M2U", "sampling masters MEGA", "Hommarju", "DJ Noriken", "Yooh", "Morrigan",
            "onoken", "kradness", "Akira Complex", "Fracus", "sanxion7"
        ],
        "titles": [
            "BEMANI", "Sound Voltex", "beatmania", "Chunithm", "Arcaea", "Muse Dash",
            "Cytus", "Deemo", "Groove Coaster", "WACCA"
        ]
    },
    "Electronic": {
        "artists": [
            "Porter Robinson", "Madeon", "Skrillex", "Avicii", "Deadmau5", "Virtual Riot", 
            "Pegboard Nerds", "San Holo", "KUURO", "Pendulum", "Sub Focus", "Noisia", 
            "Martin Garrix", "Zedd", "Marshmello", "Knife Party", "Netsky", "Illenium", 
            "Excision", "The Prodigy", "Fatboy Slim", "Krewella", "REZZ", "RL Grime",
            "Seven Lions", "Galantis", "Major Lazer", "Yellow Claw", "Dillon Francis",
            "KOAN Sound", "Savant", "Au5", "Vicetone", "Throttle"
        ],
        "titles": [
            "Dubstep", "Drum & Bass", "DnB", "Electro", "Hardstyle", "Synthwave", "Trance",
            "Future Bass", "Glitch Hop", "Breakcore"
        ]
    },
    "Subject & Anime Themes": {
        "artists": [
            "Ado", "YOASOBI", "LiSA", "Eve", "Kenshi Yonezu", "ZUTOMAYO", "RADWIMPS", 
            "FLOW", "Linked Horizon", "Myth & Roid", "ClariS", "COOL&CREATE", "IOSYS", 
            "Alstroemeria Records", "ZUN", "DECO*27", "PinocchioP", "Kikuo", "Giga", 
            "Kanaria", "Survive Said The Prophet", "MAN WITH A MISSION", "TUYU", "Syudou",
            "ReoNa", "Kana-Boon", "ASIAN KUNG-FU GENERATION", "Official HIGE DANDism",
            "Vaundy", "King Gnu", "Creepy Nuts", "Reol"
        ],
        "titles": ["Theme", "OST", "Anime", "Touhou", "Vocaloid", "Opening", "Ending", "Soundtrack"]
    },
    "Rock & Alternative": {
        "artists": [
            "Linkin Park", "Fall Out Boy", "My Chemical Romance", "Muse", "Paramore", 
            "Green Day", "Evanescence", "Sum 41", "Blink-182", "The Offspring", 
            "ONE OK ROCK", "Asian Kung-Fu Generation", "DragonForce", "Skillet", 
            "Maximum The Hormone", "Rise Against", "Bring Me The Horizon", "Avril Lavigne",
            "Papa Roach", "Three Days Grace", "Foo Fighters", "Red Hot Chili Peppers",
            "System of a Down", "Breaking Benjamin", "Billy Talent", "All Time Low"
        ],
        "titles": ["Rock", "Metal", "Alternative", "Punk", "Hard Rock", "Nu Metal"]
    },
    "Remixes": {
        "artists": [],
        "titles": [
            "Remix", "VIP", "Bootleg", "Extended Mix", "Club Mix", "Speedy Mix", "Flip",
            "Re-Edit", "Rework", "Eurobeat Remix", "Hardcore Remix", "DnB Remix",
            "Dubstep Remix", "Trance Remix", "Hands Up Remix"
        ]
    }
}

_ziv_rate_lock = threading.Lock()
_last_ziv_search_ts = 0.0
_last_ziv_network_error = None

def query_ziv_ajax(title, artist):
    global _last_ziv_search_ts, _last_ziv_network_error
    url = "https://zenius-i-vanisher.com/v5.2/simfiles_search_ajax.php"
    post_data = urllib.parse.urlencode({'songtitle': title, 'songartist': artist}).encode('utf-8')
    candidates = []

    for attempt in range(3):
        # Polite pacing so rapid back-to-back refreshes don't trip Z-I-v's burst throttle
        with _ziv_rate_lock:
            now = time.monotonic()
            wait_s = 0.25 - (now - _last_ziv_search_ts)
            if wait_s > 0:
                time.sleep(wait_s)
            _last_ziv_search_ts = time.monotonic()

        req = urllib.request.Request(url, data=post_data, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                body_html = resp.read().decode('utf-8', errors='ignore')
            _last_ziv_network_error = None
            rows = re.findall(r'<tr[^>]*>.*?</tr>', body_html, re.DOTALL)
            for r in rows:
                m = re.search(r'href="viewsimfile\.php\?simfileid=(\d+)" title="([^"]+)"', r)
                sp = re.findall(r'<td[^>]*class="border centre"[^>]*>(.*?)</td>', r, re.DOTALL)
                if m:
                    sf_id = m.group(1)
                    full_title = m.group(2)
                    sp_str = sp[0].strip() if sp else ""
                    diffs = [x for x in sp_str.split('/') if x.strip() and x.strip() != '-']
                    if len(diffs) >= 2:
                        candidates.append({
                            'id': sf_id,
                            'title': full_title,
                            'diffs': diffs,
                            'meter_str': '/'.join(diffs)
                        })
            return candidates
        except urllib.error.HTTPError as e:
            _last_ziv_network_error = f"Z-I-v HTTP {e.code}"
            if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                retry_after = 0.0
                try:
                    retry_after = float(e.headers.get("Retry-After", 0))
                except Exception:
                    retry_after = 0.0
                time.sleep(min(10.0, max(retry_after, 1.5 * (2 ** attempt))))
                continue
            break
        except Exception as e:
            _last_ziv_network_error = f"Z-I-v connection error ({type(e).__name__})"
            if attempt < 2:
                time.sleep(1.5 * (2 ** attempt))
                continue
            break
    return candidates

def query_ziv_pack(category_id):
    """Scrapes verified multi-difficulty (2+ dance-single) charts directly from a Z-I-v pack/category page."""
    global _last_ziv_search_ts, _last_ziv_network_error
    url = f"https://zenius-i-vanisher.com/v5.2/viewsimfilecategory.php?categoryid={category_id}"
    candidates = []

    for attempt in range(3):
        with _ziv_rate_lock:
            now = time.monotonic()
            wait_s = 0.25 - (now - _last_ziv_search_ts)
            if wait_s > 0:
                time.sleep(wait_s)
            _last_ziv_search_ts = time.monotonic()

        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=14) as resp:
                body_html = resp.read().decode('utf-8', errors='ignore')
            _last_ziv_network_error = None
            rows = re.findall(r'<tr[^>]*>.*?</tr>', body_html, re.DOTALL)
            for r in rows:
                if 'viewsimfile.php?simfileid=' not in r:
                    continue
                m = re.search(r'href="viewsimfile\.php\?simfileid=(\d+)" title="([^"]+)"', r)
                if not m:
                    continue
                # Verify at least 2 dance-single stepcharts exist in this row
                sp_diffs = re.findall(r'style=dance-single', r, re.IGNORECASE)
                if len(sp_diffs) < 2:
                    continue
                sf_id = m.group(1)
                full_title = html.unescape(m.group(2)).strip()
                candidates.append({
                    'id': sf_id,
                    'title': full_title,
                    'diffs': sp_diffs,
                    'meter_str': f"{len(sp_diffs)} diffs"
                })
            return candidates
        except urllib.error.HTTPError as e:
            _last_ziv_network_error = f"Z-I-v HTTP {e.code}"
            if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(min(10.0, 1.5 * (2 ** attempt)))
                continue
            break
        except Exception as e:
            _last_ziv_network_error = f"Z-I-v connection error ({type(e).__name__})"
            if attempt < 2:
                time.sleep(1.5 * (2 ** attempt))
                continue
            break
    return candidates

_FULLWIDTH_TRANS = str.maketrans({
    "＆": "&", "＋": "+", "（": "(", "）": ")", "［": "[", "］": "]",
    "：": ":", "＂": "\"", "’": "'", "‘": "'", "　": " ",
    "「": "(", "」": ")", "『": "(", "』": ")", "【": "[", "】": "]",
    "／": "/", "，": ",",
})

def _normalize_artist_punct(s):
    if not s:
        return ""
    out = html.unescape(str(s)).translate(_FULLWIDTH_TRANS)
    return re.sub(r'\s+', ' ', out).strip()

ARTIST_SEARCH_ALIASES = {
    "Ado": ["Ado"],
    "Camellia": ["Camellia", "かめりあ"],
    "Kenshi Yonezu": ["Kenshi Yonezu", "米津玄師", "Hachi"],
    "Sakuzyo": ["Sakuzyo", "削除"],
    "Hiroyuki Sawano": ["Hiroyuki Sawano", "SawanoHiroyuki"],
    "Reol": ["Reol", "REOL"],
    "ASIAN KUNG-FU GENERATION": ["ASIAN KUNG-FU GENERATION", "Asian Kung-Fu Generation"],
    "t+pazolite": ["t+pazolite"],
    "Ryu☆": ["Ryu☆", "Ryu*"],
    "Yorushika": ["Yorushika", "ヨルシカ"],
    "ZUTOMAYO": ["ZUTOMAYO", "ずっと真夜中でいいのに"],
    "Myth & Roid": ["Myth & Roid", "MYTH&ROID", "MYTH＆ROID"],
    "COOL&CREATE": ["COOL&CREATE", "COOL & CREATE"],
}

def _get_artist_aliases(target_artist):
    val = _normalize_artist_punct(target_artist)
    if not val:
        return []
    out = []
    seen = set()
    def _add(x):
        xc = (x or "").strip()
        if xc and xc.lower() not in seen:
            seen.add(xc.lower())
            out.append(xc)

    for k, aliases in ARTIST_SEARCH_ALIASES.items():
        if k.lower() == val.lower():
            for a in aliases:
                _add(a)
            break
    _add(val)

    # Automatically add spaced, tight, and fullwidth '&' / '+' variants so Z-I-v SQL LIKE finds all spellings!
    if "&" in val:
        _add(re.sub(r'\s*&\s*', ' & ', val))
        _add(re.sub(r'\s*&\s*', '&', val))
        _add(re.sub(r'\s*&\s*', '＆', val))
    if "+" in val:
        _add(re.sub(r'\s*\+\s*', ' + ', val))
        _add(re.sub(r'\s*\+\s*', '+', val))
    return out

def _build_artist_split_regex(targ_norm):
    """Builds a collaboration/credit splitter that NEVER breaks characters present inside target_artist (like & or +)."""
    char_delims = r',/×:\(\)\[\]|"'
    if "&" not in targ_norm:
        char_delims += "&"
    if "+" not in targ_norm:
        char_delims += "+"
    word_delims = [
        r'\bfeat\.?\b', r'\bft\.?\b', r'\bfeaturing\b', r'\bwith\b', r'\bvs\.?\b',
        r'\bremixed\s+by\b', r'\bremix\s+by\b', r'\bcovered\s+by\b', r'\bcover\s+by\b',
        r'\boriginally\s+by\b', r'\bby\b', r'\bcv\.?\b', r'\bvocals?\b', r'\bva\.?\b', r'\bcover\b',
    ]
    if " and " not in f" {targ_norm} ":
        word_delims.append(r'\band\b')
    # Spaced 'x' collaboration (e.g. 'LINKIN PARK X STEVE AOKI', 'ginkiha x Hommarju')
    if " x " not in f" {targ_norm} ":
        word_delims.append(r'(?<=\s)x(?=\s)')
    pat = r'\s*(?:' + '|'.join(word_delims) + f'|[{char_delims}]' + r'|\s+-\s+|\s+[–—]\s+)\s*'
    return re.compile(pat, re.IGNORECASE)

def _artist_matches_exact(candidate_artist, target_artist):
    """
    Case-insensitive, punctuation-aware exact artist token match (never substring-inside-word!).
    Preserves punctuation inside artist names ('MYTH & ROID' == 'MYTH&ROID' == 'MYTH＆ROID',
    't+pazolite', 'COOL&CREATE'), handles collaborations ('X', '×', 'feat.', 'remixed by', quotes,
    parenthesized/cover credits), and rejects substring false positives ('Madonna', 'Franz Tornado',
    'Nelly Furtado', 'SHANADOO', 'Ado Mizumori', 'BADMYTH', 'HoloMyth', 'Pyramyth').
    """
    if not candidate_artist or not target_artist:
        return False
    cand = _normalize_artist_punct(candidate_artist).lower()
    targ = _normalize_artist_punct(target_artist).lower()
    if not cand or not targ:
        return False

    # Collapse spaces around '&' and '+' so 'MYTH & ROID' == 'MYTH&ROID'
    cand_compact = re.sub(r'\s*([&+])\s*', r'\1', cand)
    targ_compact = re.sub(r'\s*([&+])\s*', r'\1', targ)
    if cand_compact == targ_compact:
        return True

    # Normalize attached 'feat.Ado' / 'ft.Ado' -> 'feat. Ado' before tokenizing
    norm = re.sub(r'\b(feat|ft)\.([^\s])', r'\1. \2', cand_compact, flags=re.IGNORECASE)
    split_re = _build_artist_split_regex(targ_compact)
    tokens = [tok.strip(" .-_\"'~!") for tok in split_re.split(norm) if tok.strip(" .-_\"'~!")]
    if targ_compact in tokens:
        return True
    # Also handle short role suffixes inside a token like "ado ver" or "ado version" or "ado cover"
    for tok in tokens:
        if re.match(rf'^{re.escape(targ_compact)}\s+(?:ver\.?|version|cover|vocal|mix|remix)$', tok):
            return True
    return False

def _title_credits_artist(song_title, target_artist):
    """
    Detects explicit artist/cover credits embedded in a song title or subtitle
    (useful when a chart creator put their own username in #ARTIST: and wrote e.g.
    'Song Title (Ado Cover)', 'Song Title [Ado]', 'Song Title feat. Ado', or 'Ado - Song').
    Strictly rejects substring-inside-word matches like 'Shadow', 'El Dorado', 'Madoka'.
    """
    if not song_title or not target_artist:
        return False
    title = html.unescape(str(song_title)).strip().lower()
    targ = html.unescape(str(target_artist)).strip().lower()
    if not title or not targ:
        return False

    # 1. Check inside parenthesized/bracketed segments: "(Ado)", "(Ado Cover)", "(feat. Ado)", "[Ado ver.]"
    for seg in re.findall(r'[\(\[]([^\)\]]+)[\)\]]', title):
        if _artist_matches_exact(seg, targ):
            return True

    # 2. Check explicit credit phrases anywhere in title
    esc = re.escape(targ)
    credit_patterns = [
        rf'(?:^|\s)(?:feat\.?|ft\.?|featuring|by|covered\s+by|vocal\s*:?)\s*{esc}(?![a-z0-9])',
        rf'(?<![a-z0-9]){esc}\s+(?:cover|ver\.?|version|special\s+medley|medley)(?![a-z0-9])',
        rf'^{esc}\s*[-–—:]\s+',
        rf'\s+[-–—]\s*{esc}$',
    ]
    return any(re.search(pat, title, re.IGNORECASE) for pat in credit_patterns)

def scrape_curated_genre_candidates(today_str, recent_ids, blocked_signatures, category_quotas=None, total_search_candidates=50, selected_genres=None, target_candidates_per_genre=None, force=False, log_cb=None, progress_cb=None):
    """Gathers trending & top simfiles across active genres, with candidate search depth proportional to quotas."""
    curated_candidates = []
    seen_ids = set(recent_ids)
    seen_signatures = set(blocked_signatures)

    if category_quotas is None:
        if selected_genres:
            category_quotas = {g: 3 for g in selected_genres}
        else:
            category_quotas = {g: 3 for g in GENRE_TARGETS.keys()}

    active_genres = [g for g in category_quotas.keys() if category_quotas.get(g, 0) > 0 and g in GENRE_TARGETS]
    total_quota = sum(category_quotas[g] for g in active_genres) or 1
    num_genres = len(active_genres) or 1

    for g_idx, genre in enumerate(active_genres):
        data = GENRE_TARGETS[genre]
        quota = category_quotas[genre]

        if target_candidates_per_genre is not None:
            target_candidates_for_genre = target_candidates_per_genre
        else:
            # Proportional depth: guarantee at least quota + 3 candidates (min 5), scaled by total_search_candidates
            target_candidates_for_genre = max(quota + 3, round(total_search_candidates * (quota / total_quota)))

        if progress_cb:
            base_pct = 5 + int((g_idx / num_genres) * 30)
            progress_cb(base_pct, f"Searching {genre} ({g_idx + 1}/{num_genres})...")

        salt = str(time.time()) if force else "daily"
        rng = random.Random(f"{today_str}_{genre}_{salt}")
        queries = [("", a) for a in data["artists"]] + [(t, "") for t in data["titles"]]
        rng.shuffle(queries)

        genre_picks = []
        for t, a in queries:
            results = query_ziv_ajax(t, a)
            rng.shuffle(results)
            for cand in results:
                sf_id = cand['id']
                raw_title = cand['title']
                if " / " in raw_title:
                    song_title, _, song_artist = raw_title.partition(" / ")
                else:
                    song_title, song_artist = raw_title, a

                # When searching by artist, require exact artist token match (never substring like 'ado' in 'Madonna')
                if a and not _artist_matches_exact(song_artist, a):
                    continue

                is_remix, sig, norm_name = get_song_signature(song_title, song_artist, genre)
                if sf_id not in seen_ids and sig not in seen_signatures:
                    seen_ids.add(sf_id)
                    seen_signatures.add(sig)
                    genre_picks.append((sf_id, raw_title, genre, sig))
                    if len(genre_picks) >= target_candidates_for_genre:
                        break
            if progress_cb and target_candidates_for_genre > 0:
                sub_frac = min(1.0, len(genre_picks) / target_candidates_for_genre)
                pct = 5 + int(((g_idx + sub_frac) / num_genres) * 30)
                progress_cb(pct, f"Searching {genre}: {len(genre_picks)}/{target_candidates_for_genre} candidates")
            if len(genre_picks) >= target_candidates_for_genre:
                break

        msg = f"[Z-I-v Search] Found {len(genre_picks)} fresh unrecommended candidates for '{genre}' (Quota: {quota}, Searched: {target_candidates_for_genre})"
        if log_cb:
            log_cb(msg)
        else:
            print(msg)
        curated_candidates.extend(genre_picks)

    return curated_candidates

MAX_SIMFILE_ZIP_BYTES = 110 * 1024 * 1024  # Allow normal & video simfiles up to 110MB; skip massive bloated packs
MAX_SINGLE_DOWNLOAD_SEC = 32.0             # Hard per-download wall-clock cap against trickling streams

def download_and_verify_candidate(sf_id, title, genre, expected_sig=None, blocked_signatures=None, required_artist=None):
    """Returns (sf_id, info_dict_or_None, zip_bytes_or_None, skip_reason_or_None)."""
    dl_url = f"https://zenius-i-vanisher.com/v5.2/download.php?type=ddrsimfile&simfileid={sf_id}"
    data = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(dl_url, headers={'User-Agent': HEADERS['User-Agent']})
            dl_start = time.monotonic()
            with urllib.request.urlopen(req, timeout=12) as resp:
                content_len = resp.headers.get('Content-Length')
                if content_len:
                    try:
                        if int(content_len) > MAX_SIMFILE_ZIP_BYTES:
                            return sf_id, None, None, "over_size_limit"
                    except ValueError:
                        pass
                chunks = []
                total_bytes = 0
                while True:
                    if (time.monotonic() - dl_start) > MAX_SINGLE_DOWNLOAD_SEC:
                        return sf_id, None, None, "download_timeout"
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > MAX_SIMFILE_ZIP_BYTES:
                        return sf_id, None, None, "over_size_limit"
                    chunks.append(chunk)
                data = b"".join(chunks)
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 503) and attempt == 0:
                time.sleep(2.0)
                continue
            return sf_id, None, None, f"http_{e.code}"
        except Exception:
            return sf_id, None, None, "download_error"

    if not data:
        return sf_id, None, None, "empty_download"
    try:
        is_valid, info = validate_simfile_zip(data)
        if not is_valid:
            reason_str = str(info or "invalid_zip").lower()
            if "no .sm/.ssc" in reason_str or "no chart" in reason_str:
                return sf_id, None, None, "no_sm_ssc"
            if "no audio" in reason_str or "audio too small" in reason_str:
                return sf_id, None, None, "no_audio"
            if "difficulty" in reason_str:
                return sf_id, None, None, "single_diff"
            return sf_id, None, None, "invalid_chart"

        ziv_title_part, _, ziv_artist_part = str(title).partition(" / ") if " / " in str(title) else (str(title), "", "")
        if not info['title']:
            info['title'] = ziv_title_part
        info['genre'] = genre
        if required_artist:
            aliases = _get_artist_aliases(required_artist)
            a_ok = any(
                _artist_matches_exact(info.get('artist', ''), al)
                or _artist_matches_exact(info.get('artist_translit', ''), al)
                or _title_credits_artist(info.get('title', ''), al)
                or _artist_matches_exact(ziv_artist_part, al)
                or _title_credits_artist(ziv_title_part, al)
                for al in aliases
            )
            if not a_ok:
                return sf_id, None, None, "artist_mismatch"
        # Combine chart title+subtitle and Z-I-v listing title hint so remixes in #SUBTITLE are preserved!
        is_remix, true_sig, _ = get_song_signature(
            info['title'],
            info['artist'] or info.get('artist_translit', ''),
            genre,
            extra_title_hint=ziv_title_part
        )
        info['sig'] = true_sig if _is_valid_signature(true_sig) else (expected_sig or true_sig)
        if blocked_signatures and _is_valid_signature(true_sig) and true_sig in blocked_signatures and true_sig != expected_sig:
            return sf_id, None, None, "already_owned"
        return sf_id, info, data, None
    except Exception:
        return sf_id, None, None, "parse_error"

# Real, Z-I-v-verified multi-source recipes for every Tag in the in-game picker!
# Each recipe uses real Z-I-v pack IDs (viewsimfilecategory.php), verified artists/composers,
# and/or verified title keywords so tags like Cytus, Deemo, Sound Voltex, Touhou, Vocaloid,
# K-Pop, Anime, Eurobeat, etc. ALWAYS fetch genuine, high-quality multi-difficulty charts.
TAG_RECIPES = {
    "Cytus": {
        "pack_ids": [],
        "artists": ["M2U", "onoken", "Sakuzyo", "3R2", "Cranky", "t+pazolite", "Team Grimoire", "Yamajet", "SIHanatsuka", "void", "Rabpit", "KIVA", "KillerBlood", "xi", "Tatsh"],
        "titles": ["Angelic Sphere", "Freedom Dive", "Halcyon", "Grand Chariot"],
    },
    "Deemo": {
        "pack_ids": [],
        "artists": ["M2U", "Sakuzyo", "Mili", "onoken", "Cranky", "Rabpit", "Nicode", "xi", "Yamajet", "3R2", "Team Grimoire", "void"],
        "titles": ["Nine Point Eight", "Wings of Piano", "Fluquor"],
    },
    "Sound Voltex": {
        "pack_ids": [806],
        "artists": ["Camellia", "Laur", "Kobaryo", "BlackY", "t+pazolite", "USAO", "P*Light", "Hommarju", "lapix", "DJ Noriken", "aran", "Yooh", "cosMo@Bousou-P", "Redalice"],
        "titles": ["SOUND VOLTEX"],
    },
    "BEMANI": {
        "pack_ids": [1818, 1486, 1516, 206],
        "artists": ["NAOKI", "dj TAKA", "DJ YOSHITAKA", "Ryu☆", "kors k", "Sota Fujimori", "TAG", "U1-ASAMi", "L.E.D.", "Tatsh"],
        "titles": ["BEMANI"],
    },
    "DDR Official": {
        "pack_ids": [1456, 37, 16],
        "artists": ["NAOKI", "BeForU", "CAPTAIN JACK", "SMiLE.dk", "TAG", "U1-ASAMi"],
        "titles": [],
    },
    "Touhou": {
        "pack_ids": [407, 415, 416, 1104, 1556],
        "artists": ["IOSYS", "Alstroemeria Records", "COOL&CREATE", "SOUND HOLIC", "A-One", "ShibayanRecords", "DiGiTAL WiNG", "Eurobeat Union", "Halozy", "beatMARIO"],
        "titles": ["Touhou"],
    },
    "Vocaloid": {
        "pack_ids": [1813],
        "artists": ["DECO*27", "PinocchioP", "Giga", "Kikuo", "Kanaria", "cosMo@Bousou-P", "wowaka", "supercell", "Kairiki Bear", "Nayutalien", "Mitchie M", "livetune", "MikitoP", "40mP", "Reol", "Hatsune Miku", "Kagamine Rin", "GUMI", "Megurine Luka"],
        "titles": ["Vocaloid"],
    },
    "Anime": {
        "pack_ids": [1516, 1432, 1081],
        "artists": ["LiSA", "YOASOBI", "Aimer", "Ado", "Kenshi Yonezu", "ClariS", "FLOW", "Kana-Boon", "Creepy Nuts", "King Gnu", "Eve", "Linked Horizon", "Hiroyuki Sawano", "MYTH & ROID", "fripSide", "Eir Aoi", "ASIAN KUNG-FU GENERATION", "Mrs. GREEN APPLE"],
        "titles": ["Anime"],
    },
    "J-Pop": {
        "pack_ids": [],
        "artists": ["YOASOBI", "Ado", "Kenshi Yonezu", "King Gnu", "Eve", "Official HIGE DANdism", "Perfume", "Kyary Pamyu Pamyu", "Mrs. GREEN APPLE", "Vaundy", "Creepy Nuts", "Aimer", "LiSA", "Reol", "fripSide", "RADWIMPS", "BABYMETAL"],
        "titles": [],
    },
    "K-Pop": {
        "pack_ids": [1810, 1150, 1549, 1802, 1696, 1302],
        "artists": ["TWICE", "BLACKPINK", "BTS", "Stray Kids", "NewJeans", "IVE", "aespa", "LE SSERAFIM", "ITZY", "SEVENTEEN", "Red Velvet", "EXO", "PSY", "BIGBANG"],
        "titles": [],
    },
    "Eurobeat": {
        "pack_ids": [1884, 1751, 1556, 999],
        "artists": ["Dave Rodgers", "Manuel", "Mega NRG Man", "Ken Blast", "Niko", "Fastway", "Domino", "Dejo", "m.o.v.e", "Eurobeat Union"],
        "titles": ["Eurobeat"],
    },
    "Video Game": {
        "pack_ids": [956],
        "artists": ["Toby Fox", "ZUN", "Shoji Meguro", "Yoko Shimomura", "Jun Senoue", "Tomoya Ohtani", "Daisuke Ishiwatari", "Koji Kondo"],
        "titles": ["OST", "Theme"],
    },
    "Chiptune": {
        "pack_ids": [],
        "artists": ["Anamanaguchi", "Nitro Fun", "Savant", "YMCK", "Kitsune^2", "Renard", "Toby Fox"],
        "titles": ["Chiptune", "8-Bit", "8bit"],
    },
    "Synthwave": {
        "pack_ids": [],
        "artists": ["Carpenter Brut", "Perturbator", "Kavinsky", "The Midnight", "Gunship", "Dance With The Dead", "FM-84", "Daft Punk"],
        "titles": ["Synthwave", "Retrowave"],
    },
    "Nightcore": {
        "pack_ids": [],
        "artists": [],
        "titles": ["Nightcore", "Speedy Mix"],
    },
    "Hardcore / J-Core": {
        "pack_ids": [],
        "artists": ["USAO", "t+pazolite", "kors k", "DJ Noriken", "P*Light", "DJ Genki", "S3RL", "Darren Styles", "Gammer", "Stonebank", "Nanobii", "Hommarju", "aran", "Ryu☆", "Redalice", "JAKAZiD"],
        "titles": ["Hardcore", "Happy Hardcore", "UK Hardcore"],
    },
    "Speedcore": {
        "pack_ids": [],
        "artists": ["Kobaryo", "Camellia", "Laur", "t+pazolite", "RoughSketch", "m1dy"],
        "titles": ["Speedcore"],
    },
    "Hardstyle": {
        "pack_ids": [],
        "artists": ["Headhunterz", "Da Tweekaz", "Sub Zero Project", "Brennan Heart", "Wildstylez", "Coone", "Showtek"],
        "titles": ["Hardstyle", "Rawstyle"],
    },
    "Drum & Bass": {
        "pack_ids": [],
        "artists": ["Pendulum", "Sub Focus", "Netsky", "Feint", "Muzzy", "MUZZ", "Noisia", "Fox Stevenson", "KOAN Sound", "Delta Heavy"],
        "titles": ["DnB", "Drum & Bass"],
    },
    "Dubstep": {
        "pack_ids": [],
        "artists": ["Skrillex", "Knife Party", "Virtual Riot", "Excision", "Zomboy", "Pegboard Nerds", "Panda Eyes", "Teminite", "Nero", "Krewella", "KUURO", "Au5"],
        "titles": ["Dubstep"],
    },
    "EDM / House": {
        "pack_ids": [],
        "artists": ["Avicii", "Porter Robinson", "Madeon", "Daft Punk", "Deadmau5", "Zedd", "Calvin Harris", "Martin Garrix", "Swedish House Mafia", "Galantis", "Vicetone", "Illenium", "Seven Lions", "Marshmello", "Alan Walker", "TheFatRat", "Tobu", "San Holo"],
        "titles": ["Electro", "Club Mix"],
    },
    "Trance": {
        "pack_ids": [],
        "artists": ["Armin van Buuren", "Tiesto", "Above & Beyond", "Infected Mushroom", "Gareth Emery", "Paul van Dyk", "ATB", "Sota Fujimori", "dj TAKA"],
        "titles": ["Trance"],
    },
    "Rock": {
        "pack_ids": [],
        "artists": ["Linkin Park", "Muse", "Foo Fighters", "ONE OK ROCK", "ASIAN KUNG-FU GENERATION", "Evanescence", "Breaking Benjamin", "Three Days Grace", "Rise Against", "Red Hot Chili Peppers"],
        "titles": ["Rock"],
    },
    "Metal": {
        "pack_ids": [],
        "artists": ["DragonForce", "System of a Down", "Bring Me The Horizon", "Maximum The Hormone", "BABYMETAL", "Avenged Sevenfold", "Metallica", "Slipknot", "Skillet", "Disturbed"],
        "titles": ["Metal"],
    },
    "Pop Punk": {
        "pack_ids": [],
        "artists": ["Fall Out Boy", "Paramore", "My Chemical Romance", "Green Day", "Blink-182", "Sum 41", "The Offspring", "Avril Lavigne", "All Time Low", "Billy Talent"],
        "titles": ["Punk"],
    },
    "Remix": {
        "pack_ids": [],
        "artists": [],
        "titles": ["Remix", "Rework", "Re-Edit", "Flip"],
    },
    "VIP": {
        "pack_ids": [],
        "artists": [],
        "titles": ["VIP"],
    },
    "Bootleg": {
        "pack_ids": [],
        "artists": [],
        "titles": ["Bootleg"],
    },
    "Eurobeat Remix": {
        "pack_ids": [1556],
        "artists": [],
        "titles": ["Eurobeat Remix", "Eurobeat Mix", "Eurobeat Version"],
    },
    "DnB Remix": {
        "pack_ids": [],
        "artists": [],
        "titles": ["DnB Remix", "Drum & Bass Remix"],
    },
    "Hardcore Remix": {
        "pack_ids": [],
        "artists": [],
        "titles": ["Hardcore Remix", "Happy Hardcore Remix"],
    },
    "Extended / Club Mix": {
        "pack_ids": [],
        "artists": [],
        "titles": ["Extended Mix", "Club Mix", "Speedy Mix", "Hands Up"],
    },
}

def _resolve_tag_recipe(tag_name):
    t_low = (tag_name or "").strip().lower()
    for k, recipe in TAG_RECIPES.items():
        if k.lower() == t_low:
            return k, recipe
    return tag_name, {"pack_ids": [], "artists": [], "titles": [tag_name]}

def harvest_library_artists(min_songs=2):
    """
    Fast 2-level scan of installed Songs/<pack>/<song>/*.sm|.ssc reading ONLY #ARTIST:
    (never #CREDIT:, so beatmap creators are never mixed in). Returns real musical artists
    appearing at least `min_songs` times in the user's library, sorted cleanly.
    """
    from collections import Counter
    counts = Counter()
    display_case = {}
    if not SONGS_DIR.exists():
        return []
    try:
        for pack in SONGS_DIR.iterdir():
            if not pack.is_dir():
                continue
            for song_dir in pack.iterdir():
                if not song_dir.is_dir():
                    continue
                chart_file = None
                try:
                    for f in song_dir.iterdir():
                        if f.is_file() and f.suffix.lower() in ('.ssc', '.sm'):
                            chart_file = f
                            if f.suffix.lower() == '.ssc':
                                break
                except Exception:
                    continue
                if not chart_file:
                    continue
                try:
                    with open(chart_file, 'r', encoding='utf-8', errors='ignore') as fh:
                        head = fh.read(1600)
                    m = re.search(r'#ARTIST:([^;]+);', head, re.I)
                    if not m:
                        continue
                    raw_a = _normalize_artist_punct(m.group(1))
                    # Strip trailing collaboration credits (feat. ..., ft. ..., vs. ...) so we index primary musical artist
                    primary_a = re.split(r'\s+(?:feat\.?|ft\.?|featuring|vs\.?)\s+', raw_a, maxsplit=1, flags=re.I)[0].strip(" -_\"'")
                    if not (2 <= len(primary_a) <= 38):
                        continue
                    if re.match(r'^[\d.\'\s\-]+$', primary_a):
                        continue
                    if re.search(r'[\(\)\[\]/\\;]|unknown|various|n/a|tbd|none', primary_a, re.I):
                        continue
                    low = primary_a.lower()
                    counts[low] += 1
                    # Prefer capitalized/mixed-case representation over all-lowercase
                    if low not in display_case or (display_case[low].islower() and not primary_a.islower()):
                        display_case[low] = primary_a
                except Exception:
                    continue
    except Exception:
        pass
    return sorted([display_case[k] for k, v in counts.items() if v >= min_songs], key=lambda s: s.lower())

EXTRA_CURATED_ARTISTS = [
    "M2U", "Sakuzyo", "Mili", "onoken", "3R2", "Rabpit", "Team Grimoire", "Yamajet", "SIHanatsuka",
    "TWICE", "BLACKPINK", "BTS", "Stray Kids", "NewJeans", "IVE", "aespa", "LE SSERAFIM", "ITZY", "SEVENTEEN",
    "BABYMETAL", "Dave Rodgers", "Toby Fox", "Vaundy", "RADWIMPS", "Mrs. GREEN APPLE", "Official HIGE DANdism",
    "Aimer", "Yorushika", "ZUTOMAYO", "Hiroyuki Sawano", "fripSide", "Eir Aoi", "Perfume", "Kyary Pamyu Pamyu",
    "Daft Punk", "Calvin Harris", "Swedish House Mafia", "Alan Walker", "TheFatRat", "Tobu", "Armin van Buuren",
    "Tiesto", "Above & Beyond", "Infected Mushroom", "Headhunterz", "Da Tweekaz", "S3RL", "Darren Styles",
    "Carpenter Brut", "Perturbator", "Kavinsky", "Anamanaguchi", "Nitro Fun", "Fox Stevenson", "Feint", "MUZZ",
    "Panda Eyes", "Teminite", "Nero", "Subtronics", "Queen", "Metallica", "Avenged Sevenfold", "Slipknot",
    "Disturbed", "Sabaton", "Panic! At The Disco", "Simple Plan", "Lady Gaga", "Eminem", "Utada Hikaru",
    "Koji Kondo", "Yoko Shimomura", "Shoji Meguro", "Nhato", "Silentroom", "Feryquitous", "Fraxtil",
    "SOUND HOLIC", "A-One", "Eurobeat Union", "Halozy", "DiGiTAL WiNG", "beatMARIO",
    "Hatsune Miku", "wowaka", "supercell", "Kairiki Bear", "Nayutalien", "Mitchie M", "livetune", "MikitoP", "40mP",
]

def get_curated_focus_catalog(state=None):
    """Returns sorted, case-insensitively deduplicated lists of Z-I-v/library musical artists and functional tags."""
    artists_by_lower = {}
    def _add_artist(a):
        a_clean = (a or "").strip()
        if a_clean and a_clean.lower() not in artists_by_lower:
            artists_by_lower[a_clean.lower()] = a_clean

    for data in GENRE_TARGETS.values():
        for a in data.get("artists", []):
            _add_artist(a)
    for recipe in TAG_RECIPES.values():
        for a in recipe.get("artists", []):
            _add_artist(a)
    for extra_a in EXTRA_CURATED_ARTISTS:
        _add_artist(extra_a)

    # Merge cached real #ARTIST: names harvested from the user's own ITGmania packs
    st = state if isinstance(state, dict) else load_state()
    for lib_a in st.get("cached_library_artists", []):
        _add_artist(lib_a)

    tags_sorted = sorted(TAG_RECIPES.keys(), key=lambda s: s.lower())
    return (
        sorted(artists_by_lower.values(), key=lambda s: s.lower()),
        tags_sorted,
    )

def scrape_focused_candidates(today_str, recent_ids, library_sigs, history_sigs, current_rot_sigs, focus_mode, focus_value, total_search_candidates=50, target_count=15, force=False, allow_history_fallback=True, log_cb=None, progress_cb=None, meta_out=None):
    """
    Fetches Z-I-v candidates focused specifically on a chosen Artist or Tag/Game/Subgenre.
    - For TAGS: Uses real TAG_RECIPES (Z-I-v Pack pages + verified composers/artists + title keywords)
      instead of naive songtitle-only searches.
    - For ARTISTS: Searches exact artist aliases + covers/parenthesized credits + title credit matches
      (handling beatmap creators who put their own username in #ARTIST:).
    - Uses a 2-tier strategy so small-catalog artists don't dry up on repeat refreshes:
      Tier 1: brand-new unseen & unowned; Tier 2 (optional): earlier unowned rotation history.
    """
    tier1 = []
    tier2 = []
    seen_ids = set()
    seen_sigs_t1 = set(library_sigs) | set(history_sigs) | set(current_rot_sigs)
    seen_sigs_t2 = set(library_sigs) | set(current_rot_sigs)

    val = (focus_value or "").strip()
    if not val:
        return []

    salt = str(time.time()) if force else "daily"
    rng = random.Random(f"{today_str}_focus_{focus_mode}_{val}_{salt}")
    target_cands = max(15, int(total_search_candidates))
    raw_matches_total = 0

    def ingest_results(results, genre_label, required_artist_aliases=None, title_credit_only_aliases=None, required_title_word=None, is_remix_tag=False):
        nonlocal raw_matches_total
        rng.shuffle(results)
        for cand in results:
            sf_id = cand['id']
            if sf_id in seen_ids:
                continue
            raw_title = cand['title']
            if " / " in raw_title:
                song_title, _, song_artist = raw_title.partition(" / ")
            else:
                song_title, song_artist = raw_title, ""

            if required_artist_aliases:
                if not any(
                    _artist_matches_exact(song_artist, al) or _title_credits_artist(song_title, al)
                    for al in required_artist_aliases
                ):
                    continue
            elif title_credit_only_aliases:
                if not any(_title_credits_artist(song_title, al) for al in title_credit_only_aliases):
                    continue
            elif required_title_word:
                # Enforce word-boundary match so e.g. 'OST' never matches 'Ghost' and 'ANiMA' never matches 'Animals'
                if not re.search(rf'(?<![a-z0-9]){re.escape(required_title_word.lower())}(?![a-z0-9])', html.unescape(song_title).lower()):
                    continue

            raw_matches_total += 1
            sig_genre = "Remixes" if is_remix_tag else genre_label
            _, sig, _ = get_song_signature(song_title, song_artist, sig_genre)
            seen_ids.add(sf_id)

            if sf_id not in recent_ids and sig not in seen_sigs_t1:
                seen_sigs_t1.add(sig)
                seen_sigs_t2.add(sig)
                tier1.append((sf_id, raw_title, genre_label, sig))
            elif allow_history_fallback and sig not in seen_sigs_t2:
                seen_sigs_t2.add(sig)
                tier2.append((sf_id, raw_title, genre_label, sig))

    if focus_mode == "artist":
        genre_label = f"Artist: {val}"
        aliases = _get_artist_aliases(val)
        if progress_cb:
            progress_cb(10, f"Searching Z-I-v for {genre_label} (incl. covers & title credits)...")
        # 1. Artist-field search across all aliases (allows exact, collab, parenthesized, and cover credits)
        for al in aliases:
            res = query_ziv_ajax("", al)
            ingest_results(res, genre_label, required_artist_aliases=aliases)
        # 2. Title-field search for beatmaps where the stepper put their own username in #ARTIST:
        #    and credited the artist in the title/subtitle (e.g. "Song (Ado Cover)" / "Song [Ado]")
        res_title = query_ziv_ajax(val, "")
        ingest_results(res_title, genre_label, title_credit_only_aliases=aliases)

        if progress_cb:
            progress_cb(35, f"Found {len(tier1)} brand-new (+{len(tier2)} history) for {genre_label}")
    else:
        canon_tag, recipe = _resolve_tag_recipe(val)
        genre_label = f"Tag: {canon_tag}"
        is_remix_tag = any(k in canon_tag.lower() for k in ("remix", "vip", "bootleg", "club mix", "extended"))
        if progress_cb:
            progress_cb(10, f"Searching Z-I-v packs & composers for {genre_label}...")

        # Build shuffled work plan: real Z-I-v packs first (fast & dense!), then artists & verified title keywords
        pack_ids = list(recipe.get("pack_ids", []))
        rng.shuffle(pack_ids)
        search_ops = [("pack", pid) for pid in pack_ids]

        sub_queries = [("artist", a) for a in recipe.get("artists", [])] + [("title", t) for t in recipe.get("titles", [])]
        rng.shuffle(sub_queries)
        search_ops.extend(sub_queries)

        for idx_op, (kind, qval) in enumerate(search_ops):
            if kind == "pack":
                res = query_ziv_pack(qval)
                ingest_results(res, genre_label, is_remix_tag=is_remix_tag)
            elif kind == "artist":
                res = query_ziv_ajax("", qval)
                ingest_results(res, genre_label, required_artist_aliases=_get_artist_aliases(qval), is_remix_tag=is_remix_tag)
            else:
                res = query_ziv_ajax(qval, "")
                ingest_results(res, genre_label, required_title_word=qval, is_remix_tag=is_remix_tag)

            if progress_cb:
                found_now = len(tier1) + (len(tier2) if allow_history_fallback else 0)
                frac = min(1.0, found_now / max(1, target_cands))
                pct = 10 + int(frac * 25)
                progress_cb(pct, f"Tag {canon_tag}: {len(tier1)} fresh (+{len(tier2)} history)...")

            # Stop early once we have plenty of fresh candidates so tag fetches stay snappy!
            if len(tier1) >= target_cands:
                break
            # Cap query count on huge artist rosters once we already have solid coverage
            if idx_op >= 10 and (len(tier1) + len(tier2)) >= max(target_count * 2, 24):
                break

    # Combine Tier 1 first, then fill from Tier 2 if needed
    curated_candidates = tier1[:target_cands]
    if allow_history_fallback and len(curated_candidates) < target_cands and tier2:
        need = target_cands - len(curated_candidates)
        curated_candidates.extend(tier2[:need])
        if len(tier1) < target_count:
            fb_msg = f"[Focus Fallback] Added {min(need, len(tier2))} earlier unowned tracks for '{val}' (Tier 1 fresh: {len(tier1)}, Total Z-I-v matches: {raw_matches_total})"
            if log_cb:
                log_cb(fb_msg)
            else:
                print(fb_msg)

    if isinstance(meta_out, dict):
        meta_out["raw_matches_total"] = raw_matches_total
        meta_out["tier1_count"] = len(tier1)
        meta_out["tier2_count"] = len(tier2)

    msg = f"[Z-I-v Focus Search] Collected {len(curated_candidates)} candidates for {genre_label} ({len(tier1)} brand-new, {max(0, len(curated_candidates)-len(tier1))} history fallback, {raw_matches_total} total Z-I-v matches)"
    if log_cb:
        log_cb(msg)
    else:
        print(msg)
    return curated_candidates

def update_daily_rotation(state, fav_names, target_count=None, force=False, selected_genres=None, category_quotas=None, total_search_candidates=None, log_cb=None, live_session=False, progress_cb=None, swap_wait_cb=None, focus_mode="none", focus_value="", focus_target_count=None, allow_history_fallback=True):
    def emit(m):
        if log_cb:
            log_cb(m)
        else:
            print(m)

    def report_progress(pct, label):
        if progress_cb:
            progress_cb(max(0, min(100, int(pct))), label)

    global _last_ziv_network_error
    _last_ziv_network_error = None
    today_str = date.today().isoformat()

    # Determine quotas and search pool
    if category_quotas is None:
        if "category_quotas" in state and isinstance(state["category_quotas"], dict):
            category_quotas = state["category_quotas"]
        elif selected_genres:
            t_count = target_count or 15
            per_q = max(1, t_count // len(selected_genres))
            category_quotas = {g: per_q for g in selected_genres}
        else:
            t_count = target_count or 15
            per_q = max(1, t_count // len(GENRE_TARGETS))
            category_quotas = {g: per_q for g in GENRE_TARGETS.keys()}

    if total_search_candidates is None:
        total_search_candidates = state.get("total_search_candidates", 50)

    focus_mode = (focus_mode or "none").strip().lower()
    focus_value = (focus_value or "").strip()
    if focus_mode == "tag" and focus_value:
        focus_value = _resolve_tag_recipe(focus_value)[0]
    is_focused = (focus_mode in ("artist", "tag") and len(focus_value) > 0)

    if is_focused:
        if focus_target_count is not None and int(focus_target_count) > 0:
            target_count = int(focus_target_count)
        else:
            target_count = max(5, sum(category_quotas.values()) or 15)
    else:
        target_count = sum(category_quotas.values())
        if target_count == 0:
            state["_last_outcome"] = "All category quotas are set to 0."
            emit("[Rotation] All category quotas are set to 0. Nothing to install.")
            return False

    # Clean old legacy folders if present
    if OLD_ROTATION.exists():
        shutil.rmtree(OLD_ROTATION)
        clear_pack_cache("00 Daily Rotation")
    if OLD_FAVORITES.exists():
        shutil.rmtree(OLD_FAVORITES)
        clear_pack_cache("00 Favorites")

    if not force and state.get("last_date") == today_str and ROTATION_PACK.exists() and any(d.is_dir() for d in ROTATION_PACK.iterdir()):
        state["_last_outcome"] = f"Today's rotation ({today_str}) is already active."
        emit(f"[Rotation] Today's rotation ({today_str}) is already active.")
        return False

    emit(f"\n[Rotation] Fetching fresh trending DDR songs from Z-I-v for {today_str}...")
    if is_focused:
        emit(f"[Plan] Focused Search -> {focus_mode.upper()}: '{focus_value}' | Target: {target_count} songs | Pool: {total_search_candidates}")
    else:
        emit(f"[Plan] Target rotation: {target_count} songs | Search pool: {total_search_candidates} candidates")
        for g, q in category_quotas.items():
            if q > 0:
                emit(f"  • {g}: {q} songs")

    # 1. Gather curated trending candidates across requested genres (or specific Focus Artist/Tag)
    # (Do NOT touch existing Daily Rotation folder until fresh songs are downloaded & sanitized!)
    recent_ids = set(state.get("recent_ids", []))
    library_sigs = scan_existing_library_signatures()
    current_rot_sigs = scan_current_rotation_signatures()
    history_sigs = {s for s in state.get("history_signatures", []) if _is_valid_signature(s)}

    for name in state.get("recent_songs", []):
        t, _, a = name.partition(" - ")
        _, s, _ = get_song_signature(t, a)
        if _is_valid_signature(s):
            history_sigs.add(s)

    blocked_signatures = library_sigs | history_sigs | current_rot_sigs
    emit(f"[History] Active blocked songs: {len(blocked_signatures)} (Library: {len(library_sigs)}, History: {len(history_sigs)})")

    focus_meta = {}
    if is_focused:
        focus_label = f"{'Artist' if focus_mode == 'artist' else 'Tag'}: {focus_value}"
        report_progress(5, f"Scanning Z-I-v for {focus_label}...")
        active_genres = [focus_label]
        effective_quotas = {focus_label: target_count}
        candidates = scrape_focused_candidates(
            today_str=today_str,
            recent_ids=recent_ids,
            library_sigs=library_sigs,
            history_sigs=history_sigs,
            current_rot_sigs=current_rot_sigs,
            focus_mode=focus_mode,
            focus_value=focus_value,
            total_search_candidates=total_search_candidates,
            target_count=target_count,
            force=force,
            allow_history_fallback=allow_history_fallback,
            log_cb=log_cb,
            progress_cb=progress_cb,
            meta_out=focus_meta
        )
        # During focused verification, only hard-block permanent library + current rotation (allow Tier 2 history fallback!)
        verify_blocked_sigs = (library_sigs | current_rot_sigs) if allow_history_fallback else blocked_signatures
        emit(f"\n[Z-I-v] Collected {len(candidates)} candidates for {focus_label}.")
    else:
        report_progress(5, f"Scanning Z-I-v across {len([g for g, q in category_quotas.items() if q > 0])} categories...")
        active_genres = [g for g, q in category_quotas.items() if q > 0 and g in GENRE_TARGETS]
        effective_quotas = category_quotas
        candidates = scrape_curated_genre_candidates(
            today_str=today_str,
            recent_ids=recent_ids,
            blocked_signatures=blocked_signatures,
            category_quotas=category_quotas,
            total_search_candidates=total_search_candidates,
            force=force,
            log_cb=log_cb,
            progress_cb=progress_cb
        )
        verify_blocked_sigs = blocked_signatures
        emit(f"\n[Z-I-v] Collected {len(candidates)} high-energy fresh candidates across {len(active_genres)} selected genres.")

    if not candidates:
        if _last_ziv_network_error:
            msg = f"Z-I-v temporarily rate-limited or unreachable ({_last_ziv_network_error}). Wait 1-2 min and retry."
        elif is_focused and focus_meta.get("raw_matches_total", 0) > 0:
            msg = f"All {focus_meta['raw_matches_total']} Z-I-v charts for '{focus_value}' are already in your library!"
        else:
            msg = f"No multi-diff Z-I-v charts found for '{focus_value}'." if is_focused else "No fresh unrecommended candidates found."
        state["_last_outcome"] = msg
        emit(f"[Rotation] {msg} Keeping existing Daily Rotation intact.")
        return False

    report_progress(35, f"Downloading & verifying 0/{target_count} songs ({len(candidates)} candidates)...")

    verified_by_genre = {g: [] for g in active_genres}
    verified_simfiles = []
    emit("[Z-I-v] Downloading and validating multi-difficulty DDR charts in parallel...")

    total_cands = max(1, len(candidates))
    checked_cands = 0
    extra_verified = []

    required_artist = focus_value if (is_focused and focus_mode == "artist") else None

    # Group candidates by genre and submit dynamically in round-robin order so:
    #  - All active categories progress in parallel
    #  - Already-fulfilled categories immediately stop wasting downloads
    #  - Slow/stalled downloads can never hang the fetch past MAX_DOWNLOAD_PHASE_SEC
    queues_by_genre = {g: deque() for g in active_genres}
    for sf in candidates:
        g = sf[2]
        if g not in queues_by_genre:
            queues_by_genre[g] = deque()
        queues_by_genre[g].append(sf)

    rr_idx = 0
    def pick_next_candidate():
        nonlocal rr_idx
        n_g = len(active_genres)
        if n_g == 0:
            return None
        # Priority 1: Pick from a genre that still needs songs to meet its quota
        for step in range(n_g):
            g = active_genres[(rr_idx + step) % n_g]
            if len(verified_by_genre[g]) < effective_quotas.get(g, 0) and queues_by_genre[g]:
                rr_idx = (rr_idx + step + 1) % n_g
                return queues_by_genre[g].popleft()
        # Priority 2: If unfulfilled genres ran dry, allow extra_verified fallback up to target_count
        if (len(verified_simfiles) + len(extra_verified)) < target_count:
            for step in range(n_g):
                g = active_genres[(rr_idx + step) % n_g]
                if queues_by_genre[g]:
                    rr_idx = (rr_idx + step + 1) % n_g
                    return queues_by_genre[g].popleft()
        return None

    MAX_WORKERS = 4
    MAX_DOWNLOAD_PHASE_SEC = 115.0
    phase_deadline = time.monotonic() + MAX_DOWNLOAD_PHASE_SEC
    skip_counts = {}

    ex = ThreadPoolExecutor(max_workers=MAX_WORKERS)
    in_flight = {}
    try:
        while len(in_flight) < MAX_WORKERS:
            nxt = pick_next_candidate()
            if nxt is None:
                break
            fut = ex.submit(download_and_verify_candidate, nxt[0], nxt[1], nxt[2], nxt[3], verify_blocked_sigs, required_artist)
            in_flight[fut] = nxt

        while in_flight:
            remaining = phase_deadline - time.monotonic()
            if remaining <= 0:
                emit(f"[Z-I-v] Download budget reached; proceeding with {len(verified_simfiles) + len(extra_verified)} verified songs.")
                break

            done, _ = futures_wait(in_flight.keys(), timeout=min(remaining, 2.5), return_when=FIRST_COMPLETED)
            if not done:
                continue

            for fut in done:
                in_flight.pop(fut, None)
                checked_cands += 1
                try:
                    sf_id, info, zip_data, skip_reason = fut.result()
                except Exception:
                    sf_id, info, zip_data, skip_reason = None, None, None, "worker_error"

                if info and zip_data:
                    g = info['genre']
                    quota = effective_quotas.get(g, 0)
                    if g in verified_by_genre and len(verified_by_genre[g]) < quota:
                        verified_by_genre[g].append((sf_id, info, zip_data))
                        verified_simfiles.append((sf_id, info, zip_data))
                        diff_list = [f"{c['diff']}({c['meter']})" for c in info['charts']]
                        emit(f"  ✓ [{g.upper()}] '{info['title']}' by '{info['artist']}' | {info['diff_count']} diffs: {diff_list}")
                    else:
                        extra_verified.append((sf_id, info, zip_data))
                elif skip_reason:
                    skip_counts[skip_reason] = skip_counts.get(skip_reason, 0) + 1

            # Progress smoothly tracks both verified songs and checked candidates (35% -> 82%)
            ratio_songs = min(1.0, len(verified_simfiles) / max(1, target_count))
            ratio_cands = min(1.0, checked_cands / total_cands)
            dl_pct = 35 + int(max(ratio_songs, ratio_cands * 0.85) * 47)
            report_progress(
                dl_pct,
                f"Downloading & verifying: {len(verified_simfiles)}/{target_count} songs ({checked_cands}/{total_cands} checked)"
            )

            # Early exit once all active quotas are completely satisfied!
            if all(len(verified_by_genre[g]) >= effective_quotas.get(g, 0) for g in active_genres):
                for pending_fut in list(in_flight.keys()):
                    pending_fut.cancel()
                break

            # Top up worker pool only for genres that still need songs
            while len(in_flight) < MAX_WORKERS:
                nxt = pick_next_candidate()
                if nxt is None:
                    break
                fut = ex.submit(download_and_verify_candidate, nxt[0], nxt[1], nxt[2], nxt[3], verify_blocked_sigs, required_artist)
                in_flight[fut] = nxt
    finally:
        for pending_fut in list(in_flight.keys()):
            pending_fut.cancel()
        ex.shutdown(wait=False, cancel_futures=True)

    if skip_counts:
        skip_str = ", ".join(f"{k}={v}" for k, v in sorted(skip_counts.items(), key=lambda kv: -kv[1]))
        emit(f"[Verify Summary] {len(verified_simfiles)} verified / {checked_cands} checked (skipped: {skip_str})")

    # Fallback to fill any remaining slots up to target_count
    if len(verified_simfiles) < target_count:
        seen_v = {v[0] for v in verified_simfiles}
        for sf_id, info, zip_data in extra_verified:
            if len(verified_simfiles) >= target_count:
                break
            if sf_id not in seen_v:
                verified_simfiles.append((sf_id, info, zip_data))
                seen_v.add(sf_id)

    # 3. Extract & sanitize verified songs into a clean staging batch BEFORE replacing Daily Rotation
    installed_ids = []
    installed_names = []
    installed_signatures = []
    to_install = min(len(verified_simfiles), target_count) or 1
    report_progress(82, f"Sanitizing & staging 0/{to_install} songs...")

    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    batch_dir = STAGING_DIR / f"rotation_batch_{int(time.time() * 1000)}_{random.randint(100, 999)}"
    batch_dir.mkdir(parents=True, exist_ok=True)

    try:
        for sf_id, info, zip_data in verified_simfiles:
            if len(installed_names) >= target_count:
                break
            success, folder = extract_simfile_to_folder(info, zip_data, batch_dir, sf_id=sf_id)
            if not success:
                emit(f"  ! [Extract Failed] '{info.get('title')}' (id={sf_id}): {folder}")
                continue
            if folder not in installed_names:
                installed_ids.append(sf_id)
                installed_names.append(folder)
                installed_signatures.append(info.get('sig') or get_song_signature(info['title'], info['artist'], info['genre'])[1])
                inst_pct = 82 + int((len(installed_names) / to_install) * 8)
                report_progress(inst_pct, f"Sanitizing & staging: {len(installed_names)}/{to_install} songs")

        if not installed_names:
            msg = f"All candidates for '{focus_value}' failed chart verification or are already owned." if is_focused else "No valid multi-difficulty songs were downloaded."
            state["_last_outcome"] = msg
            emit(f"[Rotation] {msg} Keeping existing Daily Rotation intact.")
            return False

        # 4. If running inside live ITGmania session, ask ITGmania to stop audio & close wheel section first!
        if swap_wait_cb:
            report_progress(91, "Releasing song handles for clean folder swap...")
            swap_wait_cb()

        # 5. Cleanly REPLACE old Daily Rotation contents with the fresh staged batch!
        report_progress(94, "Replacing old Daily Rotation songs with fresh batch...")
        pending_deletes = list(state.get("pending_deletes", []))
        ROTATION_PACK.mkdir(parents=True, exist_ok=True)

        for d in list(ROTATION_PACK.iterdir()):
            if not d.is_dir():
                continue
            if d.name.lower() in fav_names:
                FAVORITES_PACK.mkdir(parents=True, exist_ok=True)
                fav_dest = FAVORITES_PACK / d.name
                if not fav_dest.exists():
                    emit(f"[Favorites Protection] Preserving favorited rotation song: {d.name}")
                    _atomic_copy_song_folder(d, FAVORITES_PACK, d.name)

            # Remove old rotation song folder (with brief retry backoff in case OS is releasing a handle)
            removed_ok = False
            for attempt in range(4):
                try:
                    shutil.rmtree(d)
                    removed_ok = True
                    break
                except Exception:
                    time.sleep(0.25)
            if not removed_ok:
                norm_d = str(d)
                if norm_d not in pending_deletes:
                    pending_deletes.append(norm_d)
                emit(f"[Rotation] Busy folder deferred for exit cleanup: {d.name}")

        # Move fresh sanitized song folders into Daily Rotation
        moved_count = 0
        for staged_song in list(batch_dir.iterdir()):
            if staged_song.is_dir():
                dest_song = ROTATION_PACK / staged_song.name
                if dest_song.exists():
                    try:
                        shutil.rmtree(dest_song)
                    except Exception:
                        continue
                shutil.move(str(staged_song), str(dest_song))
                moved_count += 1

        clear_pack_cache("Spotify Verified - Daily Rotation")
        emit(f"\n[Rotation] Cleanly replaced Daily Rotation with {moved_count} fresh songs!")
        report_progress(100, f"Replaced with {moved_count} fresh songs! Reloading ITGmania...")

        # Update state (preserving pending_deletes and known_favorites_folders cleanly)
        latest_disk_state = load_state()
        state["last_date"] = today_str
        state["recent_ids"] = (installed_ids + state.get("recent_ids", []))[:100]
        valid_new_sigs = [s for s in installed_signatures if _is_valid_signature(s)]
        all_hist = valid_new_sigs + [s for s in state.get("history_signatures", []) if _is_valid_signature(s) and s not in valid_new_sigs]
        state["history_signatures"] = all_hist[:5000]
        state["category_quotas"] = category_quotas
        state["total_search_candidates"] = total_search_candidates
        state["focus_mode"] = focus_mode
        state["focus_value"] = focus_value
        if is_focused:
            state["focus_target_count"] = target_count
        state["allow_history_fallback"] = bool(allow_history_fallback)
        state["pending_deletes"] = pending_deletes
        state["known_favorites_folders"] = latest_disk_state.get("known_favorites_folders", state.get("known_favorites_folders", []))
        state.pop("_last_outcome", None)
        save_state(state)
        state["_last_outcome"] = f"Replaced with {moved_count} fresh songs!"
        return True
    finally:
        if batch_dir.exists():
            try:
                shutil.rmtree(batch_dir)
            except Exception:
                pass

def run():
    if "--gui" in sys.argv:
        import subprocess
        gui_script = DATA_DIR / "rotation_gui.py"
        subprocess.Popen(["C:\\Python314\\pythonw.exe", str(gui_script)])
        return

    print("=" * 70)
    print("  ITGmania Online Trending Daily Rotation & Favorites Manager  ")
    print("=" * 70)
    process_pending_deletes()
    state = load_state()
    fav_paths, fav_names = get_favorited_song_names()
    print(f"[Favorites] Active favorited songs: {len(fav_names)}")

    force = "--force" in sys.argv
    quotas = state.get("category_quotas")
    search_depth = state.get("total_search_candidates", 50)
    update_daily_rotation(state, fav_names, force=force, category_quotas=quotas, total_search_candidates=search_depth, live_session=False)
    sync_favorites(fav_paths, fav_names, allow_delete=True)
    print("=" * 70)

def _count_pack_songs(pack_dir):
    try:
        if pack_dir.exists():
            return sum(1 for d in pack_dir.iterdir() if d.is_dir())
    except Exception:
        pass
    return 0

def _get_effective_quotas(state):
    saved = state.get("category_quotas")
    result = dict(DEFAULT_CATEGORY_QUOTAS)
    if isinstance(saved, dict):
        for k in result.keys():
            if k in saved:
                try:
                    result[k] = max(0, min(10, int(saved[k])))
                except Exception:
                    pass
    return result

def _acquire_companion_mutex():
    """Returns a Windows mutex handle if this process is the sole companion instance, else None."""
    try:
        ERROR_ALREADY_EXISTS = 183
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, "Local\\ITGmaniaRotationCompanionMutex_v1")
        if not handle:
            return None
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return None
        return handle
    except Exception:
        return True

class InGameCompanionBridge:
    """
    Lightweight file-IPC bridge between ITGmania's in-game Lua UI (/Save/RotationBridge/)
    and the Python rotation & favorites sync engine.
    """
    def __init__(self):
        BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.worker_thread = None
        self.swap_event = threading.Event()
        state = load_state()
        focus_artists, focus_tags = get_curated_focus_catalog(state)
        startup_logs = ["Companion connected. Press R for Hub or S to Search."]
        startup_text = "Ready"
        if _LAST_UPDATE_INFO:
            if _LAST_UPDATE_INFO.get("updated"):
                short_sha = (_LAST_UPDATE_INFO.get("new_sha") or "")[:8]
                startup_logs.append(f"[Updater] Auto-updated Simply Love fork to {short_sha}.")
                startup_text = f"Updated fork to {short_sha}!"
            if _LAST_UPDATE_INFO.get("itgmania_update_notice"):
                startup_logs.append(f"[Updater] {_LAST_UPDATE_INFO['itgmania_update_notice']}")
                if startup_text == "Ready":
                    startup_text = _LAST_UPDATE_INFO["itgmania_update_notice"]
        self.status = {
            "service_alive": True,
            "heartbeat": int(time.time()),
            "state": "idle",
            "action": "",
            "job_id": 0,
            "progress_pct": 0,
            "progress_stage": "Ready",
            "progress_text": startup_text,
            "log_lines": startup_logs,
            "needs_reload": False,
            "reload_token": 0,
            "reload_mode": "additions",
            "swap_token": 0,
            "favorites_dirty": False,
            "rotation_count": _count_pack_songs(ROTATION_PACK),
            "favorites_count": _count_pack_songs(FAVORITES_PACK),
            "category_quotas": _get_effective_quotas(state),
            "total_search_candidates": int(state.get("total_search_candidates", 50)),
            "focus_mode": state.get("focus_mode", "none"),
            "focus_value": state.get("focus_value", ""),
            "focus_target_count": int(state.get("focus_target_count", 15)),
            "allow_history_fallback": bool(state.get("allow_history_fallback", True)),
            "available_focus_artists": focus_artists,
            "available_focus_tags": focus_tags,
            "last_date": state.get("last_date", "")
        }
        self._write_status()
        # Refresh harvested #ARTIST: names from installed packs asynchronously so startup stays instant
        threading.Thread(target=self._refresh_library_artist_catalog_bg, daemon=True).start()

    def _refresh_library_artist_catalog_bg(self):
        try:
            lib_artists = harvest_library_artists(min_songs=2)
            if not lib_artists:
                return
            st = load_state()
            if st.get("cached_library_artists") != lib_artists:
                st["cached_library_artists"] = lib_artists
                save_state(st)
            full_artists, full_tags = get_curated_focus_catalog(st)
            with self.lock:
                self.status["available_focus_artists"] = full_artists
                self.status["available_focus_tags"] = full_tags
            self._write_status()
        except Exception:
            pass

    def _write_status(self):
        try:
            BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
            with self.lock:
                self.status["heartbeat"] = int(time.time())
                self.status["rotation_count"] = _count_pack_songs(ROTATION_PACK)
                self.status["favorites_count"] = _count_pack_songs(FAVORITES_PACK)
                payload = json.dumps(self.status, indent=2)
            tmp_file = BRIDGE_DIR / "status.tmp"
            tmp_file.write_text(payload, encoding="utf-8")
            os.replace(str(tmp_file), str(BRIDGE_STATUS_FILE))
        except Exception as e:
            print(f"[Bridge] Failed writing status: {e}")

    def _append_log(self, msg):
        clean = str(msg).strip()
        if not clean:
            return
        print(clean)
        lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]
        with self.lock:
            for ln in lines:
                self.status["log_lines"].append(ln)
                self.status["progress_text"] = ln
            self.status["log_lines"] = self.status["log_lines"][-12:]
        self._write_status()

    def _update_progress(self, pct, stage_label):
        with self.lock:
            self.status["progress_pct"] = max(0, min(100, int(pct)))
            self.status["progress_stage"] = str(stage_label)
            self.status["progress_text"] = str(stage_label)
        self._write_status()

    def _wait_for_swap_release(self):
        """Asks ITGmania to stop audio & close the wheel section before deleting old rotation folders."""
        self.swap_event.clear()
        token = int(time.time() * 1000)
        with self.lock:
            self.status["state"] = "ready_to_swap"
            self.status["swap_token"] = token
            self.status["progress_pct"] = 91
            self.status["progress_stage"] = "Preparing clean folder replacement..."
        self._write_status()
        # Wait up to 6s for ITGmania to acknowledge release; proceed safely either way
        self.swap_event.wait(timeout=6.0)
        with self.lock:
            self.status["state"] = "running"
            self.status["swap_token"] = 0
        self._write_status()
        time.sleep(0.15)

    def _run_rotation_job(self, job_id, quotas, search_pool, force, focus_mode="none", focus_value="", focus_target_count=15, allow_history_fallback=True):
        try:
            is_foc = focus_mode in ("artist", "tag") and bool(focus_value)
            planned_cnt = int(focus_target_count) if is_foc else sum(quotas.values())
            focus_desc = f"{focus_mode.upper()}: {focus_value}" if is_foc else "Category Mix"
            with self.lock:
                self.status["state"] = "running"
                self.status["action"] = "rotate"
                self.status["job_id"] = job_id
                self.status["needs_reload"] = False
                self.status["swap_token"] = 0
                self.status["progress_pct"] = 2
                self.status["progress_stage"] = f"Preparing rotation ({planned_cnt} songs | {focus_desc})..."
                self.status["category_quotas"] = dict(quotas)
                self.status["total_search_candidates"] = int(search_pool)
                self.status["focus_mode"] = focus_mode
                self.status["focus_value"] = focus_value
                self.status["focus_target_count"] = int(focus_target_count)
                self.status["allow_history_fallback"] = bool(allow_history_fallback)
                self.status["log_lines"] = [f"Starting rotation ({planned_cnt} songs | {focus_desc} | pool {search_pool})..."]
                self.status["progress_text"] = f"Preparing rotation ({planned_cnt} songs)..."
            self._write_status()

            state = load_state()
            fav_paths, fav_names = get_favorited_song_names()
            changed = update_daily_rotation(
                state=state,
                fav_names=fav_names,
                force=force,
                category_quotas=quotas,
                total_search_candidates=search_pool,
                log_cb=self._append_log,
                live_session=True,
                progress_cb=self._update_progress,
                swap_wait_cb=self._wait_for_swap_release,
                focus_mode=focus_mode,
                focus_value=focus_value,
                focus_target_count=focus_target_count,
                allow_history_fallback=allow_history_fallback
            )
            sync_favorites(fav_paths, fav_names, log_cb=self._append_log, allow_delete=False)

            token = int(time.time() * 1000)
            outcome_msg = state.get("_last_outcome") or "No new songs installed."
            with self.lock:
                self.status["last_date"] = state.get("last_date", "")
                self.status["favorites_dirty"] = False
                if changed:
                    self.status["state"] = "done"
                    self.status["progress_pct"] = 100
                    self.status["needs_reload"] = True
                    self.status["reload_token"] = token
                    self.status["reload_mode"] = "full"
                    self.status["reload_reason"] = "rotation"
                    self.status["progress_stage"] = "Complete! Reloading fresh rotation..."
                    self.status["progress_text"] = "Fresh rotation ready! Reloading..."
                else:
                    self.status["state"] = "error" if force else "done"
                    self.status["progress_pct"] = 0
                    self.status["needs_reload"] = False
                    self.status["progress_stage"] = outcome_msg
                    self.status["progress_text"] = outcome_msg
            self._write_status()
        except Exception as e:
            self._append_log(f"[Error] Rotation failed: {e}")
            with self.lock:
                self.status["state"] = "error"
                self.status["progress_pct"] = 0
                self.status["progress_stage"] = f"Error: {e}"
                self.status["progress_text"] = f"Error: {e}"
            self._write_status()

    def _run_sync_favorites_job(self, job_id):
        try:
            with self.lock:
                self.status["state"] = "running"
                self.status["action"] = "sync_favorites"
                self.status["job_id"] = job_id
                self.status["needs_reload"] = False
                self.status["progress_pct"] = 35
                self.status["progress_stage"] = "Syncing favorited songs..."
                self.status["progress_text"] = "Syncing favorited songs..."
            self._write_status()

            fav_paths, fav_names = get_favorited_song_names()
            added, queued = sync_favorites(fav_paths, fav_names, log_cb=self._append_log, allow_delete=False)

            token = int(time.time() * 1000)
            with self.lock:
                self.status["state"] = "done"
                self.status["progress_pct"] = 100
                self.status["favorites_dirty"] = False
                if added > 0:
                    self.status["needs_reload"] = True
                    self.status["reload_token"] = token
                    self.status["reload_mode"] = "additions"
                    self.status["reload_reason"] = "favorite_added"
                    self.status["progress_stage"] = f"Added {added} favorite(s)! Loading into pack..."
                    self.status["progress_text"] = f"Added {added} favorite(s)! Loading into pack..."
                elif queued > 0:
                    self.status["needs_reload"] = False
                    self.status["progress_stage"] = f"Unfavorited {queued} song(s) (cleanup on exit)"
                    self.status["progress_text"] = f"Unfavorited {queued} song(s) (folder cleanup queued on exit)."
                else:
                    self.status["needs_reload"] = False
                    self.status["progress_stage"] = f"Favorites up to date ({len(fav_names)} songs)"
                    self.status["progress_text"] = f"Favorites already up to date ({len(fav_names)} songs)."
            self._write_status()
        except Exception as e:
            self._append_log(f"[Error] Favorites sync failed: {e}")
            with self.lock:
                self.status["state"] = "error"
                self.status["progress_text"] = f"Sync error: {e}"
            self._write_status()

    def handle_command_file(self):
        if not BRIDGE_CMD_FILE.exists():
            return
        try:
            raw = BRIDGE_CMD_FILE.read_text(encoding="utf-8", errors="ignore").strip()
            try:
                BRIDGE_CMD_FILE.unlink()
            except Exception:
                pass
            if not raw:
                return
            cmd = json.loads(raw)
        except Exception as e:
            print(f"[Bridge] Invalid command.json: {e}")
            return

        action = cmd.get("action", "")
        job_id = cmd.get("id", int(time.time() * 1000))

        if action == "commit_swap":
            self.swap_event.set()
            return

        if action == "ack_reload":
            with self.lock:
                self.status["needs_reload"] = False
                self.status["swap_token"] = 0
                if self.status["state"] == "done":
                    self.status["state"] = "idle"
                    self.status["progress_pct"] = 0
                    self.status["progress_stage"] = "Ready"
                    self.status["progress_text"] = "Ready"
            self._write_status()
            return

        if action == "save_config":
            state = load_state()
            quotas = cmd.get("category_quotas")
            if isinstance(quotas, dict):
                clean_q = {}
                for k in DEFAULT_CATEGORY_QUOTAS.keys():
                    clean_q[k] = max(0, min(10, int(quotas.get(k, DEFAULT_CATEGORY_QUOTAS[k]))))
                state["category_quotas"] = clean_q
            if "total_search_candidates" in cmd:
                state["total_search_candidates"] = max(15, min(100, int(cmd["total_search_candidates"])))
            if "focus_mode" in cmd:
                fm = str(cmd.get("focus_mode", "none")).lower()
                state["focus_mode"] = fm if fm in ("none", "artist", "tag") else "none"
            if "focus_value" in cmd:
                state["focus_value"] = str(cmd.get("focus_value", "")).strip()
            if "focus_target_count" in cmd:
                state["focus_target_count"] = max(3, min(30, int(cmd["focus_target_count"])))
            if "allow_history_fallback" in cmd:
                state["allow_history_fallback"] = bool(cmd["allow_history_fallback"])
            save_state(state)
            with self.lock:
                self.status["category_quotas"] = _get_effective_quotas(state)
                self.status["total_search_candidates"] = int(state.get("total_search_candidates", 50))
                self.status["focus_mode"] = state.get("focus_mode", "none")
                self.status["focus_value"] = state.get("focus_value", "")
                self.status["focus_target_count"] = int(state.get("focus_target_count", 15))
                self.status["allow_history_fallback"] = bool(state.get("allow_history_fallback", True))
            self._write_status()
            return

        if self.worker_thread and self.worker_thread.is_alive():
            self._append_log("[Bridge] A job is already running; please wait.")
            return

        if action == "rotate":
            state = load_state()
            raw_q = cmd.get("category_quotas")
            if isinstance(raw_q, dict):
                quotas = {k: max(0, min(10, int(raw_q.get(k, DEFAULT_CATEGORY_QUOTAS[k])))) for k in DEFAULT_CATEGORY_QUOTAS.keys()}
            else:
                quotas = _get_effective_quotas(state)
            search_pool = max(15, min(100, int(cmd.get("total_search_candidates", state.get("total_search_candidates", 50)))))
            force = bool(cmd.get("force", True))
            focus_mode = str(cmd.get("focus_mode", "none")).lower()
            focus_value = str(cmd.get("focus_value", "")).strip()
            focus_target_count = max(3, min(30, int(cmd.get("focus_target_count", state.get("focus_target_count", 15)))))
            allow_history_fallback = bool(cmd.get("allow_history_fallback", state.get("allow_history_fallback", True)))
            self.worker_thread = threading.Thread(
                target=self._run_rotation_job,
                args=(job_id, quotas, search_pool, force, focus_mode, focus_value, focus_target_count, allow_history_fallback),
                daemon=True
            )
            self.worker_thread.start()

        elif action == "sync_favorites":
            self.worker_thread = threading.Thread(
                target=self._run_sync_favorites_job,
                args=(job_id,),
                daemon=True
            )
            self.worker_thread.start()

    def run_loop(self, proc=None):
        """Monitors both ITGmania IPC commands and favorites.txt in real-time."""
        last_fav_mtime = FAVORITES_TXT.stat().st_mtime if FAVORITES_TXT.exists() else 0
        last_heartbeat = 0
        print("[Companion] ITGmania In-Game Rotation & Favorites Bridge active...")

        while True:
            if proc is not None and proc.poll() is not None:
                break

            try:
                self.handle_command_file()

                if FAVORITES_TXT.exists():
                    curr_mtime = FAVORITES_TXT.stat().st_mtime
                    if curr_mtime > last_fav_mtime:
                        last_fav_mtime = curr_mtime
                        paths, names = get_favorited_song_names()
                        added, queued = sync_favorites(paths, names, log_cb=self._append_log, allow_delete=False)
                        if added > 0:
                            token = int(time.time() * 1000)
                            with self.lock:
                                self.status["state"] = "done"
                                self.status["action"] = "auto_favorite"
                                self.status["favorites_dirty"] = False
                                self.status["needs_reload"] = True
                                self.status["reload_token"] = token
                                self.status["reload_mode"] = "additions"
                                self.status["reload_reason"] = "favorite_added"
                                self.status["progress_text"] = f"Favorite added! Updating Favorites pack..."
                            self._write_status()
                        elif queued > 0:
                            with self.lock:
                                self.status["favorites_dirty"] = False
                                self.status["progress_text"] = "Unfavorited (safe cleanup queued for exit)"
                            self._write_status()

                now = time.time()
                if now - last_heartbeat >= 2.0:
                    last_heartbeat = now
                    self._write_status()
            except Exception as e:
                print(f"[Companion] Loop error: {e}")

            time.sleep(0.4)

        # ITGmania has exited — safe to delete all deferred unfavorited/old rotation folders now!
        try:
            process_pending_deletes()
            paths, names = get_favorited_song_names()
            sync_favorites(paths, names, allow_delete=True)
        except Exception as e:
            print(f"[Companion] Exit cleanup error: {e}")

        with self.lock:
            self.status["service_alive"] = False
            self.status["state"] = "idle"
            self.status["progress_text"] = "Offline"
        self._write_status()
        print("[Companion] ITGmania exited; companion bridge stopped cleanly.")

def watch_favorites_while_running(proc=None):
    """Starts the single-instance in-game companion bridge & favorites watcher."""
    mutex = _acquire_companion_mutex()
    if mutex is None:
        print("[Companion] Companion bridge is already running in another process.")
        if proc is not None:
            proc.wait()
        return
    try:
        bridge = InGameCompanionBridge()
        bridge.run_loop(proc=proc)
    finally:
        if isinstance(mutex, int) and mutex > 1:
            try:
                ctypes.windll.kernel32.CloseHandle(mutex)
            except Exception:
                pass

_LAST_UPDATE_INFO = None

def _run_startup_self_update():
    """Checks for fork updates before launching ITGmania; restarts self if launcher changed."""
    global _LAST_UPDATE_INFO
    for arg in sys.argv[1:]:
        if arg.startswith("--updated-sha="):
            _LAST_UPDATE_INFO = {"updated": True, "new_sha": arg.split("=", 1)[1]}
    if "--no-update" in sys.argv or "--post-update" in sys.argv:
        return
    try:
        script_dir = str(Path(__file__).resolve().parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import fork_self_updater
        info = fork_self_updater.check_and_apply_update(itg_root=ITG_ROOT)
        _LAST_UPDATE_INFO = info
        if info.get("updated") and info.get("launcher_changed"):
            print("[Updater] Launcher script updated; restarting with latest version...")
            sha_arg = f"--updated-sha={info.get('new_sha', '')}"
            new_args = [sys.executable, str(Path(__file__).resolve())] + sys.argv[1:] + ["--post-update", sha_arg]
            subprocess.Popen(new_args, cwd=str(DATA_DIR))
            sys.exit(0)
    except SystemExit:
        raise
    except Exception as exc:
        print(f"[Updater] Self-update hook skipped: {exc}")

if __name__ == "__main__":
    if "--daemon" in sys.argv:
        watch_favorites_while_running(proc=None)
    elif "--gui" in sys.argv:
        run()
    else:
        if "--launch" in sys.argv:
            _run_startup_self_update()
        run()
        if "--launch" in sys.argv:
            if EXE_PATH.exists():
                print(f"Starting ITGmania: {EXE_PATH}")
                proc = subprocess.Popen([str(EXE_PATH)], cwd=str(PROGRAM_DIR))
                watch_favorites_while_running(proc)
            else:
                print(f"Error: {EXE_PATH} not found.")
