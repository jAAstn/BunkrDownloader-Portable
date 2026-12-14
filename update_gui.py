#!/usr/bin/env python3
"""Sync the Bunkr Downloader GUI with a newer upstream release.

The fork carries its own GUI changes (editable URL queue, minimum image height
filter, per-URL failure tracking, ...). Copying upstream ``gui.py`` over the
local file would throw those away, so this script performs a three-way merge
per file:

    base   = the upstream GUI release the fork was last synced with
    ours   = the GUI files in this repository
    theirs = the new upstream GUI release

``git merge-file`` does the merge. If anything conflicts, or the merged GUI
does not compile, nothing is written and the current GUI stays untouched.

The last synced GUI release is tracked in ``.gui_base.json``. If the file does
not exist yet, the version in ``gui.py`` is used as the baseline.

Usage:
    python update_gui.py     # check and update the GUI
    build.bat                # calls this automatically before packaging
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
UPSTREAM_REPO = "ZeroHackz/BunkrDownloader-Portable"
STATE_FILE_NAME = ".gui_base.json"
BACKUP_FOLDER = "Backups"

# GUI files that come from upstream and are merged. Build scripts, the
# PyInstaller spec and the update scripts themselves are fork-owned and stay
# local.
ROOT_FILES = (
    "gui.py",
    "requirements.txt",
    "BunkrDownloaderPortableGUI.wxs",
)

# Upstream GUI modules live below src/ (today only src/gui_theme.py). Any
# Python file with a "gui*" path component is picked up, so new helper modules
# ship with the next update instead of breaking the build.
GUI_SOURCE_DIR = "src"

# Personal fork features that must still be present after a merge. If a merge
# silently drops one of them, the update is rejected instead of shipping a GUI
# without the user's changes.
PERSONAL_MARKERS = (
    "url_box",
    "_queue_lines",
    "_expand_queue",
    "_remove_queue_url",
    "url_list",
    "min_image_height",
    "--min-image-height",
    "remove_from_queue",
    "_url_failed",
)

_GUI_TAG_RE = re.compile(r"^GUIv(\d{4})\.(\d{2})\.(\d{2})$")
_GUI_DATE_RE = re.compile(r"^(\d{4})\.(\d{2})\.(\d{2})$")
_GUI_VERSION_VALUE_RE = re.compile(
    r'^GUI_VERSION\s*=\s*"([^"]+)"', re.MULTILINE
)
_GUI_VERSION_LINE_RE = re.compile(
    r'^GUI_VERSION\s*=\s*"[^"]*"', re.MULTILINE
)
_WXS_PACKAGE_VERSION_RE = re.compile(
    r'(<Package\b[^>]*\bVersion=")([^"]+)(")'
)

Version = tuple[int, int, int]


class UpdateError(Exception):
    """The update could not be applied; the local GUI was not modified."""


class NetworkError(UpdateError):
    """Upstream could not be reached; the build may continue unchanged."""


def format_version(version: Version) -> str:
    """Return ``2026.12.11`` for a ``(2026, 12, 11)`` tuple."""
    return f"{version[0]:04d}.{version[1]:02d}.{version[2]:02d}"


def parse_gui_version(text: str) -> Version:
    """Parse ``2026.12.11`` into a comparable tuple."""
    match = _GUI_DATE_RE.match(text.strip())
    if match is None:
        raise UpdateError(f"Unrecognised GUI version: {text!r}")
    year, month, day = (int(part) for part in match.groups())
    return year, month, day


def parse_gui_tag(tag: str) -> Version:
    """Parse a ``GUIv2026.12.11`` release tag."""
    match = _GUI_TAG_RE.match(tag.strip())
    if match is None:
        raise UpdateError(f"Unrecognised GUI tag: {tag!r}")
    year, month, day = (int(part) for part in match.groups())
    return year, month, day


def read_local_version(root: Path) -> Version:
    """Read ``GUI_VERSION`` from ``gui.py``."""
    text = (root / "gui.py").read_text("utf-8")
    match = _GUI_VERSION_VALUE_RE.search(text)
    if match is None:
        raise UpdateError("Could not read GUI_VERSION from gui.py.")
    return parse_gui_version(match.group(1))


def state_file(root: Path) -> Path:
    """Return the sync-state path for the given repository root."""
    return root / STATE_FILE_NAME


def load_state(root: Path) -> tuple[Version, list[str]]:
    """Return the upstream GUI release and extra GUI files the fork uses."""
    path = state_file(root)
    if not path.exists():
        base = read_local_version(root)
        save_state(root, base, [])
        print(
            f"[gui-update] No sync state found; baseline set to "
            f"{format_version(base)}."
        )
        return base, []

    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        raise UpdateError(f"Could not read {STATE_FILE_NAME}: {err}") from err

    if data.get("repo") != UPSTREAM_REPO:
        raise UpdateError(
            f"{STATE_FILE_NAME} tracks {data.get('repo')!r}, expected "
            f"{UPSTREAM_REPO!r}."
        )

    extra = data.get("gui_files", [])
    if not isinstance(extra, list) or not all(
        isinstance(item, str) for item in extra
    ):
        raise UpdateError(f"{STATE_FILE_NAME} has an invalid gui_files list.")

    safe_extra: list[str] = []
    for item in extra:
        relative = Path(item)
        if relative.is_absolute() or ".." in relative.parts:
            raise UpdateError(
                f"{STATE_FILE_NAME} contains an unsafe GUI file path: {item!r}."
            )
        safe_extra.append(relative.as_posix())

    version = parse_gui_version(str(data.get("base_version", "")))
    return version, safe_extra


def save_state(
    root: Path,
    version: Version,
    extra_files: list[str] | tuple[str, ...] = (),
) -> None:
    """Persist the synced release and GUI-only source files."""
    state_file(root).write_text(
        json.dumps(
            {
                "repo": UPSTREAM_REPO,
                "base_version": format_version(version),
                "gui_files": sorted(set(extra_files)),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def fetch(url: str) -> bytes:
    """Download ``url``, raising :class:`NetworkError` on transport problems."""
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "BunkrDownloader-Portable-updater",
            "Accept": "application/vnd.github+json",
        },
    )
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        request.add_header("Authorization", f"Bearer {token}")

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()

    except urllib.error.HTTPError as err:
        if err.code == 404:
            raise UpdateError(
                f"GitHub could not find {url}. Check the tag in "
                f"{STATE_FILE_NAME} or the upstream releases."
            ) from err
        raise NetworkError(f"GitHub returned HTTP {err.code} for {url}.") from err
    except urllib.error.URLError as err:
        raise NetworkError(f"Could not reach GitHub: {err.reason}") from err
    except TimeoutError as err:
        raise NetworkError("The GitHub request timed out.") from err


def fetch_latest_release() -> tuple[Version, str]:
    """Return ``(version, tag)`` of the newest upstream GUI release."""
    payload = fetch(
        f"https://api.github.com/repos/{UPSTREAM_REPO}/tags?per_page=100"
    )
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as err:
        raise UpdateError("GitHub returned an invalid tag list.") from err

    if not isinstance(data, list):
        raise UpdateError("GitHub returned an invalid tag list.")

    releases: list[tuple[Version, str]] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        tag = str(entry.get("name", ""))
        try:
            releases.append((parse_gui_tag(tag), tag))
        except UpdateError:
            continue

    if not releases:
        raise UpdateError("No GUIv* tags were found in the upstream repository.")
    return max(releases)


def download_release(version: Version, destination: Path) -> Path:
    """Download and extract an upstream GUI release; return its source tree."""
    tag = f"GUIv{format_version(version)}"
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / f"{tag}.tar.gz"
    archive.write_bytes(
        fetch(f"https://api.github.com/repos/{UPSTREAM_REPO}/tarball/{tag}")
    )

    extract_root = destination / "source"
    extract_root.mkdir()
    with tarfile.open(archive, "r:gz") as tar:
        try:
            tar.extractall(extract_root, filter="data")
        except TypeError:  # Python < 3.12 has no extraction filter argument.
            tar.extractall(extract_root)

    roots = [path for path in extract_root.iterdir() if path.is_dir()]
    if len(roots) != 1:
        raise UpdateError(f"Unexpected archive layout for {tag}.")
    return roots[0]


def is_gui_source(relative_path: str) -> bool:
    """True for GUI Python modules below ``src/``."""
    parts = relative_path.split("/")
    return (
        parts[0] == GUI_SOURCE_DIR
        and relative_path.endswith(".py")
        and any(part.lower().startswith("gui") for part in parts[1:])
    )


def collect_gui_files(tree: Path) -> dict[str, str]:
    """Return the updatable GUI files of ``tree`` keyed by relative path."""
    files: dict[str, str] = {}

    for name in ROOT_FILES:
        path = tree / name
        if path.is_file():
            files[name] = path.read_text("utf-8")

    source_root = tree / GUI_SOURCE_DIR
    if source_root.is_dir():
        for path in sorted(source_root.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            relative = path.relative_to(tree).as_posix()
            if is_gui_source(relative):
                files[relative] = path.read_text("utf-8")

    return files


def add_missing_source_modules(
    root: Path,
    target_tree: Path,
    updates: dict[str, str],
    added: list[str],
) -> None:
    """Copy new upstream source modules that the local tree does not have.

    A GUI release is a full repository snapshot. A newer GUI can add helper
    modules under ``src/`` that ``gui.py`` imports. Existing files are never
    touched (the backend updater owns those), but missing ones are added so a
    merged GUI cannot reference a module that was not fetched.
    """
    source_root = target_tree / GUI_SOURCE_DIR
    if not source_root.is_dir():
        return

    for path in sorted(source_root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        relative = path.relative_to(target_tree).as_posix()
        if (root / relative).exists() or relative in updates:
            continue
        updates[relative] = path.read_text("utf-8")
        added.append(relative)


def merge_text(ours: str, base: str, theirs: str) -> tuple[str, bool]:
    """Three-way merge one file; the flag reports unresolved conflicts."""
    if ours == theirs:
        return ours, False
    if ours == base:
        return theirs, False
    if theirs == base:
        return ours, False

    if shutil.which("git") is None:
        raise UpdateError(
            "git is required to merge upstream changes but was not found on PATH."
        )

    with tempfile.TemporaryDirectory(prefix="bunkr-gui-merge-") as tmp:
        holder = Path(tmp)
        for name, text in (("ours", ours), ("base", base), ("theirs", theirs)):
            with (holder / name).open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)

        result = subprocess.run(  # noqa: S603 - fixed argv, no shell.
            [
                "git",
                "merge-file",
                "-p",
                "--diff3",
                str(holder / "ours"),
                str(holder / "base"),
                str(holder / "theirs"),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    if result.returncode == 0:
        return result.stdout, False
    if 0 < result.returncode < 128:
        return result.stdout, True
    raise UpdateError(f"git merge-file failed: {result.stderr.strip()}")


def with_target_gui_version(text: str, version: Version) -> str:
    """Force ``GUI_VERSION`` in gui.py to report ``version``."""
    replacement = f'GUI_VERSION = "{format_version(version)}"'
    updated, count = _GUI_VERSION_LINE_RE.subn(replacement, text, count=1)
    if count != 1:
        raise UpdateError("Could not update GUI_VERSION in gui.py.")
    return updated


def with_target_wxs_version(text: str, version: Version) -> str:
    """Force the MSI package version to match the GUI release.

    MSI versions only allow a major part below 256, so 2026.12.11 becomes
    26.12.11, matching upstream's own convention.
    """
    msi_version = f"{version[0] % 100}.{version[1]}.{version[2]}"
    updated, count = _WXS_PACKAGE_VERSION_RE.subn(
        lambda match: f"{match.group(1)}{msi_version}{match.group(3)}",
        text,
        count=1,
    )
    if count != 1:
        raise UpdateError(
            "Could not update the Package version in "
            "BunkrDownloaderPortableGUI.wxs."
        )
    return updated


def missing_personal_markers(text: str) -> list[str]:
    """Return personal feature markers that are absent from ``text``."""
    return [marker for marker in PERSONAL_MARKERS if marker not in text]


def build_updates(
    root: Path,
    base_tree: Path,
    target_tree: Path,
    target_version: Version,
    extra_files: list[str] | tuple[str, ...] = (),
) -> tuple[dict[str, str], list[str], list[str], list[str]]:
    """Merge the new release into the local GUI.

    Returns the files to write, newly added files, files upstream dropped and
    GUI source files that must be tracked on the next update.
    Raises :class:`UpdateError` when the result is unusable.
    """
    base_files = collect_gui_files(base_tree)
    target_files = collect_gui_files(target_tree)
    local_files = collect_gui_files(root)

    if "gui.py" not in target_files:
        raise UpdateError(
            "The upstream release does not contain gui.py; refusing to update."
        )
    if "gui.py" not in local_files:
        raise UpdateError("gui.py is missing from the repository.")

    # Files discovered during earlier updates are GUI-owned even when their
    # names do not start with "gui" (for example src/theme_helpers.py).
    for extra in extra_files:
        for tree, files in (
            (base_tree, base_files),
            (target_tree, target_files),
            (root, local_files),
        ):
            path = tree / extra
            if path.is_file():
                files[extra] = path.read_text("utf-8")

    updates: dict[str, str] = {}
    added: list[str] = []
    conflicts: list[str] = []
    removed: list[str] = []

    for relative, theirs in target_files.items():
        ours = local_files.get(relative)
        base = base_files.get(relative)

        if ours is None:
            updates[relative] = theirs
            added.append(relative)
            continue

        if base is None:
            # Upstream did not ship this path in the tracked release, so there
            # is no common ancestor to merge against.
            if ours != theirs:
                conflicts.append(relative)
            continue

        merged, conflicted = merge_text(ours, base, theirs)
        if conflicted:
            conflicts.append(relative)
        elif merged != ours:
            updates[relative] = merged

    for relative in base_files:
        if relative not in target_files and relative in local_files:
            removed.append(relative)

    if conflicts:
        listing = "\n".join(f"  - {relative}" for relative in sorted(conflicts))
        raise UpdateError(
            "The new upstream GUI conflicts with local changes:\n"
            f"{listing}\n"
            "Nothing was changed. Merge these files by hand, then set "
            f'"base_version" in {STATE_FILE_NAME} to '
            f"{format_version(target_version)} and run the updater again."
        )

    add_missing_source_modules(root, target_tree, updates, added)

    tracked = set(extra_files)
    tracked.update(
        relative
        for relative in added
        if relative.startswith(f"{GUI_SOURCE_DIR}/") and relative.endswith(".py")
    )
    tracked.difference_update(removed)

    gui_text = updates.get("gui.py", local_files["gui.py"])
    updates["gui.py"] = with_target_gui_version(gui_text, target_version)

    missing = missing_personal_markers(updates["gui.py"])
    if missing:
        raise UpdateError(
            "The merged GUI lost personal feature(s): "
            + ", ".join(missing)
            + "\nNothing was changed. Make the merge keep these features, or "
            "update PERSONAL_MARKERS in update_gui.py."
        )

    wxs_name = "BunkrDownloaderPortableGUI.wxs"
    if wxs_name in local_files:
        wxs_text = updates.get(wxs_name, local_files[wxs_name])
        updates[wxs_name] = with_target_wxs_version(wxs_text, target_version)

    problem = compile_check(updates)
    if problem:
        raise UpdateError("The merged GUI does not compile:\n" + problem)

    return updates, added, removed, sorted(tracked)


def compile_check(files: dict[str, str]) -> str | None:
    """Syntax-check the merged files in a throwaway tree."""
    with tempfile.TemporaryDirectory(prefix="bunkr-gui-compile-") as tmp:
        root = Path(tmp)
        for relative, text in files.items():
            if not relative.endswith(".py"):
                continue
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)

        result = subprocess.run(  # noqa: S603 - fixed argv, no shell.
            [sys.executable, "-m", "compileall", "-q", str(root)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

    if result.returncode:
        return (result.stdout + result.stderr).strip()
    return None


def requirements_notice(base_tree: Path, target_tree: Path) -> str | None:
    """Warn when upstream changed dependencies the fork has to install."""

    def entries(tree: Path) -> set[str]:
        path = tree / "requirements.txt"
        if not path.is_file():
            return set()
        return {
            line.strip()
            for line in path.read_text("utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        }

    base = entries(base_tree)
    target = entries(target_tree)
    added = sorted(target - base)
    removed = sorted(base - target)
    if not added and not removed:
        return None

    lines = ["Upstream changed requirements.txt since the last GUI sync:"]
    lines += [f"  + {entry}" for entry in added]
    lines += [f"  - {entry}" for entry in removed]
    lines.append(
        "build.bat and build.sh install requirements.txt before packaging."
    )
    return "\n".join(lines)


def apply_updates(
    root: Path,
    updates: dict[str, str],
    old_version: Version,
    new_version: Version,
) -> Path:
    """Write merged files, keeping each file's line endings and a backup."""
    backup_root = (
        root
        / BACKUP_FOLDER
        / f"gui_v{format_version(old_version)}_to_v{format_version(new_version)}"
    )

    for relative, text in updates.items():
        destination = root / relative
        if destination.exists():
            existing = destination.read_bytes()
            line_ending = "\r\n" if b"\r\n" in existing else "\n"
            backup = backup_root / relative
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(destination, backup)
        else:
            line_ending = "\r\n"

        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(text.replace("\n", line_ending).encode("utf-8"))

    return backup_root


def run_update(root: Path = ROOT) -> int:
    """Check upstream and apply a newer GUI release."""
    local_version = read_local_version(root)
    print(f"[gui-update] Local GUI: {format_version(local_version)}")

    base_version, extra_files = load_state(root)
    if base_version != local_version:
        raise UpdateError(
            f"{STATE_FILE_NAME} says the fork is synced with "
            f"{format_version(base_version)}, but gui.py reports "
            f"{format_version(local_version)}. Correct the baseline in "
            f"{STATE_FILE_NAME} first."
        )

    latest_version, tag = fetch_latest_release()
    print(f"[gui-update] Latest upstream GUI: {tag}")

    if latest_version <= local_version:
        print("[gui-update] Already up to date.")
        return 0

    print(
        f"[gui-update] Syncing GUI {format_version(local_version)} -> "
        f"{format_version(latest_version)}"
    )

    with tempfile.TemporaryDirectory(prefix="bunkr-gui-update-") as tmp:
        work = Path(tmp)
        print("[gui-update] Downloading upstream snapshots...")
        base_tree = download_release(base_version, work / "base")
        target_tree = download_release(latest_version, work / "target")

        print("[gui-update] Merging GUI files (fork changes kept)...")
        updates, added, removed, extra_files = build_updates(
            root, base_tree, target_tree, latest_version, extra_files
        )

        notice = requirements_notice(base_tree, target_tree)
        backup_root = apply_updates(root, updates, local_version, latest_version)
        save_state(root, latest_version, extra_files)

    print(f"[gui-update] Updated {len(updates)} file(s).")
    if added:
        print("[gui-update] New file(s): " + ", ".join(sorted(added)))
    if removed:
        print(
            "[gui-update] Upstream no longer ships: "
            + ", ".join(sorted(removed))
            + " (kept locally)"
        )
    print("[gui-update] Backup: " + str(backup_root.relative_to(root)))
    if notice:
        print("[gui-update] " + notice)
    print("[gui-update] Done. Run build.bat to create the new executable.")
    return 0


def main() -> int:
    """Entry point used by the CLI and by build.bat."""
    try:
        return run_update()
    except NetworkError as err:
        print(f"[gui-update] {err}")
        print(
            "[gui-update] Skipping the update check; the build can continue "
            "with the current GUI."
        )
        return 0
    except UpdateError as err:
        print(f"[gui-update] Update failed: {err}")
        print("[gui-update] The current GUI was left unchanged.")
        return 1
    except KeyboardInterrupt:
        print("\n[gui-update] Cancelled.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
