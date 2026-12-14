# Bunkr Downloader Portable GUI

This project is a fork of the original [BunkrDownloader by Lysagxra](https://github.com/Lysagxra/BunkrDownloader). Huge thanks to her for creating and maintaining the powerful core of this application!

This version focuses on providing an user-friendly **Graphical User Interface (GUI)** and includes other features to make downloading as simple as possible. It was originally built for Windows, and now also runs — CLI and GUI — on **Linux** (see the [Linux section](#-linux-usage) below).

### Screenshots
*Download tab: paste a URL or load a URL list, watch live progress in the log.*

![Download tab](screenshots/screenshot-download-tab.png)

*Settings tab: save folder, concurrent downloads, retries, filters, and advanced toggles.*

![Settings tab](screenshots/screenshot-settings-tab.png)

## ✨ Features

This fork includes all the powerful core features from the original, plus:

*   **Dual Download Modes:** Easily switch between downloading a single URL and a batch queue of many URLs using a simple toggle.
*   **Graphical User Interface (GUI):** A simple and intuitive interface for downloading. No command line needed!
*   **Portable Executable:** Download and run the application directly without needing to install Python or any dependencies (Windows `.exe`, Linux binary).
*   **Easy URL Pasting:** A convenient "Paste" button to quickly insert a Bunkr URL from your clipboard.
*   **File Browser:** A "Browse" button to add an existing URL list file to the queue when in "Batch from file" mode.
*   **URL Queue:** Paste as many URLs as you like directly into the queue (one per line) — no `.txt` required. The queue is written to `settings.json` on exit and restored on the next start, and every URL leaves the queue as soon as it has finished downloading.
*   **Settings Tab:** Tweak the save folder, max concurrent downloads, min image height, retries, and include/exclude filters without touching the command line.
*   **Stop Button:** Cancel a batch mid-run — the current URL finishes, the rest are skipped.
*   **Detailed CLI Window (optional):** Toggle in Settings to spawn each download in its own console for the full Rich progress bars.
*   **Automatic Folder Opening:** Once your download is complete, the folder containing the files will automatically open.
*   **Build & Setup Scripts:** Comes with `.bat` scripts for Windows and `.sh` scripts for Linux/macOS to easily set up the environment and build the executable from source.
*   **Automatic Build Updates:** Before packaging, the build scripts check upstream for a newer backend and GUI, merge your local changes, and build with the newest versions.

### Core Features

- Downloads multiple files from an album concurrently.
- Supports batch downloading via a list of URLs.
- Supports selective file downloading based on filename criteria.
- Provides progress indication during downloads.
- Automatically creates a directory structure for organized storage.
- Logs URLs that encounter errors for troubleshooting.

## 💻 How to Use (Easy Way)

1.  Go to the [**Releases**](https://github.com/ZeroHackz/BunkrDownloader-Portable/releases) page.
2.  Download the latest `BunkrDownloader-portable-GUI.exe` file.
3.  Run the application.
4.  **Choose your download mode:**
    *   **For a single link:** Leave it on "Single URL", paste your Bunkr URL, and click **Download**.
    *   **For multiple links:** Select "Batch from file", paste your URLs into the queue (one per line) — or click **Browse** to load them from a `.txt` file — and then click **Download**. Each finished URL is removed from the queue automatically.
5.  That's it!

## 🛠️ For Developers (Building from Source)

If you want to build the application yourself:

1.  Clone this repository:
    ```bash
    git clone https://github.com/ZeroHackz/BunkrDownloader-Portable.git
    ```
2.  Navigate to the project directory:
    ```bash
    cd BunkrDownloader-Portable
    ```
3.  Run the setup script. This will create a virtual environment and install the required dependencies.
    ```bat
    setup_launcher.bat
    ```
4.  To build the executable, run the build script:
    ```bat
    build.bat
    ```
    The `.exe` will be available in the `dist` folder.

### Automatic update checks

`build.bat` checks both upstream projects before packaging:

*   `update_backend.py` merges the newest backend release.
*   `update_gui.py` merges the newest GUI release (`GUIv*` tag).

Both use a three-way merge against the last synced release (`.backend_base.json` and `.gui_base.json`) and keep the fork's changes. The GUI updater syncs the GUI code, new source modules, `requirements.txt` and the MSI version; local icons, screenshots, build scripts and the PyInstaller spec stay untouched. If a merge conflicts, nothing is overwritten, a backup is kept under `Backups/`, and the build continues with the current version. Run the script directly to see the files that need a manual merge; after resolving them, set the matching version in the state file. Set `SKIP_UPDATE_CHECK=1` to skip the checks; the Linux release workflow does this so the artifact matches the pushed tag. `build.sh` runs the same checks on Linux.

## 🐧 Linux Usage

Both the CLI and the GUI run natively on Linux (and should work the same way on macOS).

### System dependencies

The core CLI has no OS-specific dependencies beyond Python 3.10+. The GUI additionally needs:

*   **Tk** — usually already installed alongside Python; if `python3 -c "import tkinter"` fails, install your distro's Tk package (e.g. `sudo apt install python3-tk` on Debian/Ubuntu, `sudo dnf install python3-tkinter` on Fedora).
*   **xdg-utils** — used by the "Open folder" button (`xdg-open`); installed by default on most desktop distros.
*   **A terminal emulator** (`xterm`, `gnome-terminal`, `konsole`, or `xfce4-terminal`) — only needed for the optional "detailed CLI window" setting; the GUI falls back to running without a detached console if none is found.

### Running from source

```bash
git clone https://github.com/ZeroHackz/BunkrDownloader-Portable.git
cd BunkrDownloader-Portable

./setup_launcher.sh     # creates venv/ and installs dependencies
./launch_cli.sh <url>   # run the CLI (prompts for a URL if omitted)
./launch_gui.sh         # run the GUI
```

### Building a portable AppImage

```bash
./build.sh
```

This produces a single portable file, `dist/BunkrDownloader-x86_64.AppImage`, with both interfaces in it:

```bash
./BunkrDownloader-x86_64.AppImage                     # GUI
./BunkrDownloader-x86_64.AppImage --cli <bunkr_url>   # CLI
```

No Python installation is required to run it. Like the Windows `.exe`, the GUI keeps `Downloads/` and `settings.json` next to the `.AppImage` file. It runs on distros with the same or a newer glibc than the machine it was built on. The first build downloads [appimagetool](https://github.com/AppImage/appimagetool) into `build/tools/`.

**Optional CI build:** `.github/workflows/appimage.yml.example` is a GitHub Actions workflow that builds the AppImage on Ubuntu 22.04, so it also runs on older distros, and attaches it to the release when a `GUIv*` tag is pushed. To enable it, rename the file to `appimage.yml`.

## CLI Usage

The original command-line interface is still available and fully functional.

### Single Download

```bash
python downloader.py <bunkr_url>      # Windows
python3 downloader.py <bunkr_url>     # Linux/macOS
```

### Selective & Batch Downloads

All the original flags like `--ignore`, `--include`, and batch downloading via `URLs.txt` are still supported, along with `--custom-path`, `--no-download-folder`, `--no-album-folder`, `--clean-name`, `--max-retries`, `--connections`, `--rate-limit`, `--min-image-height`, `--dry-run`, `--disable-disk-check`, and `--version`.
 
For more details, please refer to the [Lysagxra README](https://github.com/Lysagxra/BunkrDownloader/blob/main/README.md).

## Logging

The application logs any issues encountered during the download process in a file named `session.log`. Check this file for any URLs that may have been blocked or had errors.
