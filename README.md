<p align="center">
  <img src="lora_organiser/ui/icons/brand.svg" width="72" height="72" alt="">
</p>

<h1 align="center">LoRA Dataset Organiser</h1>

<p align="center">
  Prepare image and caption datasets for LoRA training on your desktop.<br>
  Review duplicates, edit captions in batches and export a versioned copy.
</p>

<p align="center">
  <a href="https://github.com/Kiz9R/lora-dataset-organiser/releases"><strong>Download for Windows (x64)</strong></a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#prepare-your-first-dataset">First dataset</a> ·
  <a href="#backup-and-recovery">Recovery</a> ·
  <a href="#development">Development</a>
</p>

![The desktop workspace showing eight illustrated landscapes, caption status and the selected image’s caption editor](docs/images/workspace.png)

LoRA Dataset Organiser works directly with folders of images and plain-text captions. Your files stay on your computer. Once installed, the app runs offline without an account, API key or GPU. Use the exported dataset with your preferred training tool.

## Quick start

### Windows application

1. Open [Releases](https://github.com/Kiz9R/lora-dataset-organiser/releases) and expand **Assets** on the latest published Windows release.
2. Download the file with **Setup** in its name, such as `LoRA-Dataset-Organiser-Setup-2.0.0.exe`. Run it and choose **Install**. The desktop shortcut is optional.
3. Select **Finish** to open the app, or find **LoRA Dataset Organiser** in the Start menu.

The installer includes Python and the app dependencies. It installs for your Windows account. To update, close the app and run the newer installer. Removing the app through Windows **Installed apps** keeps your datasets and [workspace data](#backup-and-recovery).

For a standalone download, choose the **Portable** executable and double-click it. Both downloads use the same workspace data on your computer. The **Source code** archives are for developers.

Windows builds are unsigned and may trigger a SmartScreen warning. Download only from a release you trust. Each release includes `SHA256SUMS.txt` for checking the downloads.

### Run from source

Install **Python 3.10 or newer**. Open a terminal in the folder containing `pyproject.toml`. The commands below create a virtual environment and install the app with PySide6 and Pillow. On Windows, use `py -3` in the first command if your Python installation uses the Python launcher instead of `python`.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -m lora_organiser
```

**macOS or Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/python -m lora_organiser
```

Run the last command again to reopen the app. With the virtual environment activated, you can also use `lora-dataset-organiser`.

## Prepare your first dataset

1. **Create a workspace.** In **Projects**, choose **New project**, give it a name and select your images folder. Choose where captions belong, then select **Create workspace**.
2. **Check the scan.** Open **Quality** to find unreadable images, missing or empty captions, ambiguous matches and possible duplicates. Open a duplicate group to compare images side by side.
3. **Edit captions.** In **Workspace**, select an image and type in the inspector. Changes autosave to the matching `.txt` file. Press **Ctrl+S** to save immediately or **Ctrl+F** to search filenames and captions.
4. **Preview bulk changes.** Select several images and choose **Batch captions**. Add text at the beginning or end, or use **Find and replace**. Inspect the before-and-after text and any excluded files before applying.
5. **Export a copy.** Open **Export**, choose the dataset or current selection, and pick a destination outside your source folders. Preview the framing and select **Review and export**.

> [!IMPORTANT]
> Caption edits, **Rename all** and **Move to trash** change files in your source folders. **Rename all** affects the entire indexed dataset, even when only a few images are selected. For numbered copies without changing the originals, choose **Sequential names** in Export.

<details>
<summary>See the batch caption preview</summary>

![Find and replace preview highlighting the changed words and showing the number of captions affected](docs/images/batch-preview.png)

</details>

### Image and caption layout

The app scans nested folders for **PNG, JPG, JPEG, WebP and BMP** images. Store captions as UTF-8 text files with the same base name as the image.

| Layout | Image | Caption |
| --- | --- | --- |
| Beside the image | `images/alpine/glow.png` | `images/alpine/glow.txt` |
| Separate caption folder | `images/alpine/glow.png` | `captions/alpine/glow.txt` |

For separate folders, select `images/` and `captions/` as the two roots. Mirror the subfolders when filenames repeat. The app checks relative paths first and uses a filename alone only when the match is unique. If `glow.png` and `glow.jpg` would share `glow.txt`, give the images distinct names and rescan.

### Export options

Keep images and captions together or split them into `images/` and `captions/`. Preserve source names or assign sequential names to avoid collisions when different subfolders contain the same filename.

| Transform | Result |
| --- | --- |
| **Keep originals** | Copies the source image without resizing. |
| **Fit inside target** | Preserves the full image and aspect ratio. One dimension may be smaller than the target. |
| **Crop to fill target** | Fills the requested dimensions by trimming the edges. |
| **Pad to target** | Keeps the full image and adds borders to reach the requested dimensions. |

Each export includes `export-manifest.json` with the source and output paths, plus `EXPORT-SUMMARY.md` with the settings and warning count. If the destination exists, the app creates a new folder such as `mountains-v2`. Open **Tasks → Open folder** to inspect the result.

## Backup and recovery

| Situation | What to do |
| --- | --- |
| A caption edit went wrong | Open **History & Trash**, select the edit, compare the versions and choose **Review undo**. A batch is undone as one operation. |
| Files were renamed or moved to trash | Choose the operation in **History & Trash** and select **Review restore**. Resolve reported conflicts before confirming. |
| A session ended before saving | Reopen the workspace and choose **Review recovered captions**. Review the draft in the editor or save a disconnected draft as a new file. |
| Files changed in another program | Choose **Rescan now** and review the latest contents before retrying the edit. |
| A background task failed | Open **Tasks → View log**. **Retry failed** is available for eligible caption files that have not changed since the failure. |

**Back up both the dataset and the app data.** Close the application first. Keep the original images, captions and any `.lora-organiser-trash/` folders together with a copy of the application data directory. The local `projects.db` stores workspace settings, drafts, caption history and undo records. Restore the original folder paths where possible.

| Location | Default application data directory |
| --- | --- |
| Windows | `%LOCALAPPDATA%\LoRADatasetOrganiser\` |
| macOS and Linux | `~/.lora-dataset-organiser/` |

Set `LORA_ORGANISER_DATA_DIR` before launching to use a different directory. The app stores caption history and drafts in plaintext. Logs and export manifests can include local file paths. Review these files before sharing them.

Deleting a workspace removes its application records, including its undo history. The source images, captions, exported copies and files already in project trash remain on disk.

## Command line

From the source folder, run `python main.py` with the virtual environment activated. The interactive menu supports caption creation, sequential renaming, splitting and collecting files, numbered extraction, recoverable removal and resizing.

Use **option 5** to move numbered image and caption pairs to trash. Keep the printed token and use **option 8** to review and restore the operation. Finish desktop operations before changing the same files from the CLI.

## Troubleshooting

- **The Windows application will not open.** Check `%LOCALAPPDATA%\LoRADatasetOrganiser\startup-error.log`. For a source install, run the launch command in PowerShell to see the full error.
- **A folder is unavailable.** Reconnect the drive or open **Workspace → Settings** to update the image and caption locations.
- **The caption editor is missing.** On narrow windows, select **Inspector**. If editing is disabled, check the caption location, active tasks and any ambiguous matches in **Quality**.
- **An export reports duplicate names.** Choose **Sequential names** or give the conflicting files unique names before exporting.

## Development

Run these commands from the source folder with your virtual environment activated.

```bash
python -m pip install -e ".[dev]"
python -B -m pytest
```

### Build the Windows executable

Close any running copy of the executable. In a Windows Python environment, run the following from the project root.

```powershell
python -m pip install ".[windows-build]"
python build_windows.py
```

The build writes `LoRA Dataset Organiser.exe` to the project root. Rebuild it after changing the source. Generated executables and their backups are excluded from Git.

### Build and release the Windows installer

From the project root in PowerShell 7 with x64 Python, run the following to build the installer and portable app locally.

```powershell
python -m pip install ".[dev,windows-build]"
python -B -m pytest
.\windows\get-inno.ps1
python -B build_windows.py --release
```

The script verifies and unpacks a portable Inno Setup compiler under `build/`. Release files go to `dist/windows/<version>/`. The standalone executable in the project root stays untouched.

To rehearse a release on GitHub, select **Actions → Windows release → Run workflow**. The run tests the app, builds and checks the installer, and uploads a downloadable `windows-x64` artifact. A manual run never creates a release.

For a release, set the same numeric version in `pyproject.toml` and `lora_organiser/__init__.py`. Commit and push the reviewed changes, including the workflow. Then tag that commit, for example with these commands for version 2.0.0.

```powershell
git tag v2.0.0
git push origin v2.0.0
```

After the tag build passes, open **Releases** and review the draft. Check both executables and the checksum file, add release notes and select **Publish release** when ready. The [workflow](.github/workflows/windows-release.yml) uses the built-in GitHub token. See the [development guide](developmentInfo.md#release-verification) for installer checks.

### Project resources

- [Development guide](developmentInfo.md) covers architecture, storage, file operations and testing.
- [Roadmap](plans.md) tracks completed work and planned improvements.
- [Test suite](tests/) contains service and desktop interaction tests.

Keep personal datasets and exports outside the checkout. The [ignore rules](.gitignore) cover the default local folders, but custom paths can still contain private files. Check `git status` before committing.
