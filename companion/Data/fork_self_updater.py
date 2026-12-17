"""
Self-Updater for Simply-Love-SM5 Fork & Companion Tools
=======================================================
Automatically checks VictorBaezM/Simply-Love-SM5 (branch: itgmania-release)
before ITGmania launches:
  - Uses GitHub ETag caching (~0.2s when up to date, zero API rate-limit usage).
  - Silently skips when offline or if ITGmania.exe is already running.
  - Atomically downloads, validates, and swaps Themes/Simply Love + companion
    scripts in Data/ and root without touching Songs/, Save/, or rotation state.
  - Checks itgmania/itgmania latest release at most once per day to surface a
    non-blocking notice when a newer official ITGmania binary is available.
"""

import ctypes
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

FORK_REPO = "VictorBaezM/Simply-Love-SM5"
FORK_BRANCH = "itgmania-release"
ITGMANIA_REPO = "itgmania/itgmania"

ITG_ROOT = Path(r"C:\Games\ITGmania")
DATA_DIR = ITG_ROOT / "Data"
PROGRAM_DIR = ITG_ROOT / "Program"
EXE_PATH = PROGRAM_DIR / "ITGmania.exe"
THEME_DEST = ITG_ROOT / "Themes" / "Simply Love"
STAGING_DIR = DATA_DIR / "_staging"
STATE_FILE = DATA_DIR / "fork_update_state.json"

EXCLUDE_THEME_DIRS = {".git", ".github", "companion", "launcher"}
EXCLUDE_THEME_FILES = {
    ".gitignore",
    ".gitattributes",
    "install.ps1",
    "CUSTOM_README.md",
}

REQUIRED_ARCHIVE_MARKERS = (
    "ThemeInfo.ini",
    "BGAnimations/ScreenSelectMusic overlay/TopSearchBar.lua",
    "BGAnimations/ScreenSelectMusic overlay/RotationManagerOverlay.lua",
    "companion/Data/itgmania_rotation_launcher.py",
)

API_HEADERS = {
    "User-Agent": "ITGmania-SimplyLove-SelfUpdater/1.0",
    "Accept": "application/vnd.github+json",
}


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_update_state(state_file=STATE_FILE):
    default_state = {
        "auto_update": True,
        "installed_sha": "",
        "etag": "",
        "last_checked": "",
        "last_updated": "",
        "commit_message": "",
        "last_itgmania_check_date": "",
        "itgmania_latest_version": "",
        "itgmania_release_url": "",
    }
    if state_file.exists():
        try:
            raw = json.loads(state_file.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                default_state.update(raw)
        except Exception:
            pass
    return default_state


def save_update_state(state, state_file=STATE_FILE):
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        os.replace(str(tmp), str(state_file))
    except Exception as exc:
        print(f"[Updater] Failed saving state: {exc}")


def _sha256_file(path):
    if not path.exists() or not path.is_file():
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_itgmania_running():
    if os.name != "nt":
        return False
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq ITGmania.exe", "/NH"],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=creationflags,
        )
        return "itgmania.exe" in (res.stdout or "").lower()
    except Exception:
        return False


def _parse_version(ver_str):
    if not ver_str:
        return ()
    nums = re.findall(r"\d+", str(ver_str))
    return tuple(int(n) for n in nums[:4])


def get_installed_itgmania_version(exe_path=EXE_PATH):
    """Reads the Windows PE FileVersion from ITGmania.exe via Win32 version.dll."""
    if os.name != "nt" or not exe_path.exists():
        return None
    try:
        path_str = str(exe_path)
        size = ctypes.windll.version.GetFileVersionInfoSizeW(path_str, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ctypes.windll.version.GetFileVersionInfoW(path_str, 0, size, buf):
            return None

        class VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [
                ("dwSignature", ctypes.c_uint32),
                ("dwStrucVersion", ctypes.c_uint32),
                ("dwFileVersionMS", ctypes.c_uint32),
                ("dwFileVersionLS", ctypes.c_uint32),
                ("dwProductVersionMS", ctypes.c_uint32),
                ("dwProductVersionLS", ctypes.c_uint32),
                ("dwFileFlagsMask", ctypes.c_uint32),
                ("dwFileFlags", ctypes.c_uint32),
                ("dwFileOS", ctypes.c_uint32),
                ("dwFileType", ctypes.c_uint32),
                ("dwFileSubtype", ctypes.c_uint32),
                ("dwFileDateMS", ctypes.c_uint32),
                ("dwFileDateLS", ctypes.c_uint32),
            ]

        ptr = ctypes.c_void_p()
        length = ctypes.c_uint(0)
        if not ctypes.windll.version.VerQueryValueW(
            buf, "\\", ctypes.byref(ptr), ctypes.byref(length)
        ):
            return None
        info = ctypes.cast(ptr, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
        major = (info.dwFileVersionMS >> 16) & 0xFFFF
        minor = info.dwFileVersionMS & 0xFFFF
        patch = (info.dwFileVersionLS >> 16) & 0xFFFF
        return f"{major}.{minor}.{patch}"
    except Exception:
        return None


def _check_itgmania_engine_release(state, exe_path=EXE_PATH, timeout=4):
    """Checks at most once per day if a newer official ITGmania release exists."""
    today = date.today().isoformat()
    installed_ver = get_installed_itgmania_version(exe_path)

    if state.get("last_itgmania_check_date") != today:
        url = f"https://api.github.com/repos/{ITGMANIA_REPO}/releases/latest"
        req = urllib.request.Request(url, headers=API_HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            tag = str(data.get("tag_name") or "").strip()
            html_url = str(data.get("html_url") or "").strip()
            if tag:
                state["itgmania_latest_version"] = tag
                state["itgmania_release_url"] = html_url
                state["last_itgmania_check_date"] = today
        except Exception:
            pass

    latest_tag = state.get("itgmania_latest_version", "")
    if installed_ver and latest_tag:
        if _parse_version(latest_tag) > _parse_version(installed_ver):
            return (
                f"ITGmania {latest_tag} available (installed: v{installed_ver}). "
                f"Download from github.com/{ITGMANIA_REPO}/releases"
            )
    return None


def _safe_extract_zip(zip_bytes, dest_dir):
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for member in zf.infolist():
            name = member.filename
            if not name or name.startswith("/") or name.startswith("\\"):
                continue
            target = (dest_dir / name).resolve()
            if not str(target).startswith(str(dest_resolved)):
                raise ValueError(f"Unsafe zip member path: {name}")
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)


def _locate_archive_root(extract_dir):
    entries = [p for p in extract_dir.iterdir() if p.is_dir()]
    if len(entries) == 1:
        return entries[0]
    return extract_dir


def _validate_archive_root(root_dir):
    for rel in REQUIRED_ARCHIVE_MARKERS:
        if not (root_dir / rel).exists():
            return False, f"Missing expected file in archive: {rel}"
    return True, ""


def _apply_extracted_update(archive_root, itg_root=ITG_ROOT, theme_dest=THEME_DEST):
    """Atomically swaps Themes/Simply Love and updates companion scripts."""
    data_dest = itg_root / "Data"
    staging_parent = data_dest / "_staging"
    staging_parent.mkdir(parents=True, exist_ok=True)

    run_tag = f"swap_{int(time.time() * 1000)}"
    staged_theme = staging_parent / f"{run_tag}_theme"
    prev_theme_backup = staging_parent / f"{run_tag}_prev_theme"

    launcher_path = data_dest / "itgmania_rotation_launcher.py"
    old_launcher_hash = _sha256_file(launcher_path)

    try:
        # 1. Assemble clean Simply Love theme folder in staging
        staged_theme.mkdir(parents=True, exist_ok=True)
        for item in archive_root.iterdir():
            if item.is_dir():
                if item.name in EXCLUDE_THEME_DIRS:
                    continue
                shutil.copytree(item, staged_theme / item.name)
            else:
                if item.name in EXCLUDE_THEME_FILES:
                    continue
                shutil.copy2(item, staged_theme / item.name)

        # 2. Swap Themes/Simply Love with rollback protection
        theme_dest.parent.mkdir(parents=True, exist_ok=True)
        moved_old = False
        try:
            if theme_dest.exists():
                shutil.move(str(theme_dest), str(prev_theme_backup))
                moved_old = True
            shutil.move(str(staged_theme), str(theme_dest))
        except Exception:
            if moved_old and prev_theme_backup.exists() and not theme_dest.exists():
                try:
                    shutil.move(str(prev_theme_backup), str(theme_dest))
                except Exception:
                    pass
            raise

        if prev_theme_backup.exists():
            shutil.rmtree(prev_theme_backup, ignore_errors=True)

        # 3. Deploy companion Data/*.py and root Launch_*.{bat,vbs}
        comp_root = archive_root / "companion"
        comp_data = comp_root / "Data"
        if comp_data.is_dir():
            data_dest.mkdir(parents=True, exist_ok=True)
            for src_file in comp_data.iterdir():
                if src_file.is_file():
                    tmp_dest = data_dest / f".{src_file.name}.updating"
                    shutil.copy2(src_file, tmp_dest)
                    os.replace(str(tmp_dest), str(data_dest / src_file.name))

        if comp_root.is_dir():
            for src_file in comp_root.iterdir():
                if src_file.is_file():
                    tmp_dest = itg_root / f".{src_file.name}.updating"
                    shutil.copy2(src_file, tmp_dest)
                    os.replace(str(tmp_dest), str(itg_root / src_file.name))

        new_launcher_hash = _sha256_file(launcher_path)
        return old_launcher_hash != new_launcher_hash
    finally:
        if staged_theme.exists():
            shutil.rmtree(staged_theme, ignore_errors=True)


def check_and_apply_update(
    itg_root=ITG_ROOT,
    state_file=STATE_FILE,
    check_only=False,
    force=False,
    timeout=4,
    log_cb=None,
):
    """
    Checks GitHub for new commits on FORK_REPO/FORK_BRANCH and applies updates.
    Returns a dict:
      {
        "updated": bool,
        "launcher_changed": bool,
        "new_sha": str,
        "commit_message": str,
        "itgmania_update_notice": str | None,
        "skipped_reason": str,
      }
    """
    def emit(msg):
        if log_cb:
            log_cb(msg)
        else:
            print(msg)

    result = {
        "updated": False,
        "launcher_changed": False,
        "new_sha": "",
        "commit_message": "",
        "itgmania_update_notice": None,
        "skipped_reason": "",
    }

    state = load_update_state(state_file)
    if not force and not state.get("auto_update", True):
        result["skipped_reason"] = "disabled_in_state"
        return result

    if not check_only and is_itgmania_running():
        result["skipped_reason"] = "itgmania_running"
        emit("[Updater] ITGmania is already running; skipping self-update.")
        return result

    exe_path = Path(itg_root) / "Program" / "ITGmania.exe"
    theme_dest = Path(itg_root) / "Themes" / "Simply Love"
    staging_dir = Path(itg_root) / "Data" / "_staging"

    # Optional once-per-day official ITGmania release check
    notice = _check_itgmania_engine_release(state, exe_path=exe_path, timeout=timeout)
    result["itgmania_update_notice"] = notice
    if notice:
        emit(f"[Updater] {notice}")

    # Query latest commit on fork branch using ETag caching
    api_url = f"https://api.github.com/repos/{FORK_REPO}/commits/{FORK_BRANCH}"
    headers = dict(API_HEADERS)
    if not force and state.get("etag") and state.get("installed_sha"):
        headers["If-None-Match"] = state["etag"]

    req = urllib.request.Request(api_url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            new_etag = resp.headers.get("ETag", "")
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
    except urllib.error.HTTPError as err:
        if err.code == 304:
            state["last_checked"] = _now_iso()
            save_update_state(state, state_file)
            result["skipped_reason"] = "up_to_date_304"
            return result
        emit(f"[Updater] GitHub check failed (HTTP {err.code}); continuing offline.")
        result["skipped_reason"] = f"http_{err.code}"
        save_update_state(state, state_file)
        return result
    except Exception as exc:
        emit(f"[Updater] Offline or GitHub unreachable ({exc}); skipping update.")
        result["skipped_reason"] = "network_error"
        save_update_state(state, state_file)
        return result

    remote_sha = str(payload.get("sha") or "").strip()
    commit_msg = str((payload.get("commit") or {}).get("message") or "").splitlines()[0].strip()
    state["last_checked"] = _now_iso()
    if new_etag:
        state["etag"] = new_etag

    if not remote_sha:
        result["skipped_reason"] = "empty_sha"
        save_update_state(state, state_file)
        return result

    if not force and remote_sha == state.get("installed_sha"):
        save_update_state(state, state_file)
        result["skipped_reason"] = "up_to_date"
        return result

    emit(f"[Updater] New fork update found: {remote_sha[:8]} - {commit_msg}")
    if check_only:
        result["new_sha"] = remote_sha
        result["commit_message"] = commit_msg
        result["skipped_reason"] = "check_only"
        save_update_state(state, state_file)
        return result

    # Download exact commit archive and apply atomically
    zip_url = f"https://github.com/{FORK_REPO}/archive/{remote_sha}.zip"
    extract_dir = staging_dir / f"fork_dl_{int(time.time() * 1000)}"
    try:
        dl_req = urllib.request.Request(zip_url, headers={"User-Agent": API_HEADERS["User-Agent"]})
        with urllib.request.urlopen(dl_req, timeout=30) as resp:
            zip_bytes = resp.read()

        extract_dir.mkdir(parents=True, exist_ok=True)
        _safe_extract_zip(zip_bytes, extract_dir)
        archive_root = _locate_archive_root(extract_dir)
        ok, err_msg = _validate_archive_root(archive_root)
        if not ok:
            emit(f"[Updater] Aborted update (validation failed): {err_msg}")
            result["skipped_reason"] = "validation_failed"
            return result

        launcher_changed = _apply_extracted_update(
            archive_root, itg_root=Path(itg_root), theme_dest=theme_dest
        )

        state["installed_sha"] = remote_sha
        state["commit_message"] = commit_msg
        state["last_updated"] = _now_iso()
        save_update_state(state, state_file)

        result["updated"] = True
        result["launcher_changed"] = launcher_changed
        result["new_sha"] = remote_sha
        result["commit_message"] = commit_msg
        emit(f"[Updater] Successfully updated Simply Love fork to {remote_sha[:8]}!")
        return result
    except Exception as exc:
        emit(f"[Updater] Update failed safely (existing files preserved): {exc}")
        result["skipped_reason"] = f"apply_error:{exc}"
        return result
    finally:
        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)


if __name__ == "__main__":
    is_check = "--check" in sys.argv
    is_force = "--force" in sys.argv
    res = check_and_apply_update(check_only=is_check, force=is_force)
    print(json.dumps(res, indent=2))
