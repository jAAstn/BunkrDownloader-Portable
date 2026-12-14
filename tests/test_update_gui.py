"""Offline coverage for the build-time GUI updater."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import update_gui  # noqa: E402

BASE_GUI = (
    'GUI_VERSION = "2026.12.11"\n'
    'UPSTREAM_OLD = True\n'
    'KEEP = 1\n'
    'END = 0\n'
)
PERSONAL_GUI = (
    'GUI_VERSION = "2026.12.11"\n'
    'UPSTREAM_OLD = True\n'
    'KEEP = 1\n'
    "PERSONAL = (\n"
    '    "url_box",\n'
    '    "_queue_lines",\n'
    '    "_expand_queue",\n'
    '    "_remove_queue_url",\n'
    '    "url_list",\n'
    '    "min_image_height",\n'
    '    "--min-image-height",\n'
    '    "remove_from_queue",\n'
    '    "_url_failed",\n'
    ")\n"
    'END = 0\n'
)
TARGET_GUI = (
    'GUI_VERSION = "2026.12.25"\n'
    'UPSTREAM_NEW = True\n'
    'KEEP = 1\n'
    'END = 0\n'
    'NEW = True\n'
)
WXS = (
    '<Wix xmlns="http://wixtoolset.org/schemas/v4/wxs">\n'
    '  <Package Name="Test" Version="26.12.11" />\n'
    "</Wix>\n"
)


def write_tree(root: Path, files: dict[str, str]) -> None:
    """Write a small source tree."""
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class GuiUpdaterTests(unittest.TestCase):
    """Exercise merges without touching GitHub."""

    def setUp(self) -> None:
        """Create isolated local, base and target trees."""
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

        self.local = self.root / "local"
        self.base = self.root / "base"
        self.target = self.root / "target"

        write_tree(
            self.local,
            {
                "gui.py": PERSONAL_GUI,
                "src/gui_theme.py": "COLOR = 1\n",
                "BunkrDownloaderPortableGUI.wxs": WXS,
            },
        )
        write_tree(
            self.base,
            {
                "gui.py": BASE_GUI,
                "src/gui_theme.py": "COLOR = 1\n",
                "BunkrDownloaderPortableGUI.wxs": WXS,
            },
        )
        write_tree(
            self.target,
            {
                "gui.py": TARGET_GUI,
                "src/gui_theme.py": "COLOR = 2\n",
                "BunkrDownloaderPortableGUI.wxs": WXS,
            },
        )

    def test_version_and_tag_parsing(self) -> None:
        """Date versions compare and round-trip."""
        self.assertEqual(
            update_gui.parse_gui_tag("GUIv2026.12.11"), (2026, 12, 11)
        )
        self.assertEqual(
            update_gui.parse_gui_version("2026.12.11"), (2026, 12, 11)
        )
        self.assertEqual(update_gui.format_version((2026, 12, 11)), "2026.12.11")

    def test_merge_keeps_personal_features(self) -> None:
        """Upstream changes merge, versions advance and markers survive."""
        updates, added, removed, tracked = update_gui.build_updates(
            self.local, self.base, self.target, (2026, 12, 25)
        )

        merged = updates["gui.py"]
        self.assertIn("NEW = True", merged)
        self.assertIn('GUI_VERSION = "2026.12.25"', merged)
        self.assertEqual(update_gui.missing_personal_markers(merged), [])
        self.assertIn('Version="26.12.25"', updates["BunkrDownloaderPortableGUI.wxs"])
        self.assertEqual(added, [])
        self.assertEqual(removed, [])
        self.assertEqual(tracked, [])

    def test_new_imported_module_is_fetched(self) -> None:
        """A new source module from the target is added for the GUI."""
        write_tree(
            self.target,
            {"src/theme_helpers.py": "HELPER = 1\n"},
        )
        gui_path = self.target / "gui.py"
        gui_path.write_text(
            TARGET_GUI + "from src import theme_helpers\n", encoding="utf-8"
        )

        updates, added, _removed, tracked = update_gui.build_updates(
            self.local, self.base, self.target, (2026, 12, 25)
        )

        self.assertIn("src/theme_helpers.py", updates)
        self.assertIn("src/theme_helpers.py", added)
        self.assertIn("src/theme_helpers.py", tracked)

    def test_tracked_module_is_merged_on_later_updates(self) -> None:
        """A module added by an earlier update is merged again later."""
        first_target = self.root / "first_target"
        shutil.copytree(self.target, first_target)
        write_tree(first_target, {"src/theme_helpers.py": "VALUE = 1\n"})
        (first_target / "gui.py").write_text(
            TARGET_GUI + "from src import theme_helpers\n", encoding="utf-8"
        )

        _updates, _added, _removed, tracked = update_gui.build_updates(
            self.local, self.base, first_target, (2026, 12, 25)
        )
        self.assertIn("src/theme_helpers.py", tracked)

        write_tree(self.local, {"src/theme_helpers.py": "VALUE = 1\n"})
        later_target = self.root / "later_target"
        shutil.copytree(first_target, later_target)
        write_tree(later_target, {"src/theme_helpers.py": "VALUE = 2\n"})

        updates, _added, _removed, tracked = update_gui.build_updates(
            self.local, first_target, later_target, (2026, 12, 25), tracked
        )
        self.assertEqual(updates["src/theme_helpers.py"], "VALUE = 2\n")
        self.assertIn("src/theme_helpers.py", tracked)

    def test_target_without_gui_is_rejected(self) -> None:
        """A malformed target must not advance the GUI state."""
        (self.target / "gui.py").unlink()

        with self.assertRaises(update_gui.UpdateError):
            update_gui.build_updates(
                self.local, self.base, self.target, (2026, 12, 25)
            )

    def test_conflict_is_rejected(self) -> None:
        """Overlapping edits stop the update instead of guessing."""
        write_tree(
            self.local,
            {"gui.py": PERSONAL_GUI.replace("KEEP = 1", "KEEP = 3")},
        )
        (self.target / "gui.py").write_text(
            TARGET_GUI.replace("KEEP = 1", "KEEP = 2"), encoding="utf-8"
        )

        with self.assertRaises(update_gui.UpdateError):
            update_gui.build_updates(
                self.local, self.base, self.target, (2026, 12, 25)
            )

    def test_missing_personal_marker_is_rejected(self) -> None:
        """A merge that drops a personal feature is rejected."""
        write_tree(
            self.local,
            {"gui.py": PERSONAL_GUI.replace("url_box", "removed_box")},
        )

        with self.assertRaises(update_gui.UpdateError):
            update_gui.build_updates(
                self.local, self.base, self.target, (2026, 12, 25)
            )

    def test_wxs_without_package_version_fails(self) -> None:
        """A stale MSI version must not be reported as a clean update."""
        with self.assertRaises(update_gui.UpdateError):
            update_gui.with_target_wxs_version("<Wix />", (2026, 12, 25))

    def test_state_round_trip(self) -> None:
        """The base version and tracked GUI files survive a save/load."""
        update_gui.save_state(
            self.local, (2026, 12, 25), ["src/theme_helpers.py"]
        )

        version, tracked = update_gui.load_state(self.local)
        self.assertEqual(version, (2026, 12, 25))
        self.assertEqual(tracked, ["src/theme_helpers.py"])

    def test_apply_updates_keeps_line_endings_and_backup(self) -> None:
        """Applying an update keeps CRLF files and writes a backup."""
        gui_path = self.local / "gui.py"
        gui_path.write_bytes(b"A\r\nB\r\n")

        backup = update_gui.apply_updates(
            self.local,
            {"gui.py": "A\nC\n"},
            (2026, 12, 11),
            (2026, 12, 25),
        )

        self.assertEqual(gui_path.read_bytes(), b"A\r\nC\r\n")
        self.assertTrue((backup / "gui.py").is_file())

    def test_http_404_is_an_update_error(self) -> None:
        """A missing tag is not silently treated as a network outage."""
        error = HTTPError("https://example.invalid", 404, "Not Found", {}, None)
        with patch("update_gui.urllib.request.urlopen", side_effect=error):
            with self.assertRaises(update_gui.UpdateError) as raised:
                update_gui.fetch("https://example.invalid")

        self.assertNotIsInstance(raised.exception, update_gui.NetworkError)

    def test_merge_text(self) -> None:
        """Clean merges apply and overlapping edits report a conflict."""
        merged, conflicted = update_gui.merge_text(
            "a\nbase\nc\n", "a\nbase\nc\n", "a\ntheirs\nc\n"
        )
        self.assertFalse(conflicted)
        self.assertEqual(merged, "a\ntheirs\nc\n")

        merged, conflicted = update_gui.merge_text(
            "a\nours\nc\n", "a\nbase\nc\n", "a\ntheirs\nc\n"
        )
        self.assertTrue(conflicted)
        self.assertIn("<<<<<<<", merged)


if __name__ == "__main__":
    unittest.main()
