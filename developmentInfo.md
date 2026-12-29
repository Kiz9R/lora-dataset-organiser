# Development Info

Single source of truth for the LoRA Dataset Organiser project. This document describes the current v2 implementation and must be updated with every code change as required by `pageRules.md`.

## Project Overview

LoRA Dataset Organiser is a local Python desktop and CLI application for preparing image/caption datasets used by LoRA training workflows. The desktop application presents a persistent, beginner-friendly workspace instead of disconnected filesystem commands.

The product currently supports:

- Persistent dataset workspaces with create, open, rename, edit, and record-only delete lifecycle management.
- Empty workspace creation with image and caption folders assignable or replaceable later.
- Combined, separate, and nested image/caption folder layouts.
- Incremental image scanning, metadata extraction, thumbnails, SHA-256 hashes, and perceptual difference hashes.
- A virtualized image grid, selection, preview, filtering, and inline caption editing.
- Direct per-image caption creation from the editor, safe bulk creation of missing captions, and atomic single/batch updates.
- Structural validation, exact and near-duplicate detection, image-size checks, caption checks, and explicit readiness states.
- Recoverable image/caption removal, collision-safe sequential rename, image transform previews, and non-destructive versioned export.
- History & Trash with conflict checks, caption versions, word-level comparisons and grouped undo.
- Background task state, cancellation, stage progress, persisted task history, and diagnostic logs.
- Supported legacy CLI workflows through compatibility functions in `modules/`.

### Technologies

- Python 3.10+
- PySide6 for the desktop application
- Pillow for image metadata, thumbnails, hashing inputs, and transforms
- SQLite through Python's standard `sqlite3` module
- pytest for automated tests; pytest-qt is an optional development dependency

There are no web services, cloud integrations, user accounts, telemetry, training execution, AI caption models, access-control rules, or databases containing authoritative dataset content.

## Project Structure

```text
Lora dataset organiser/
├── README.md                   # GitHub landing page, user guide and Python package description
├── .gitignore                  # Local data, Python tooling, build output and machine-specific files
├── .github/workflows/windows-release.yml # Manual build or tag-triggered draft release
├── windows/
│   ├── get-inno.ps1            # Verify and unpack the portable Inno Setup compiler
│   ├── installer.iss           # Per-user setup, shortcuts, upgrade identity and uninstall
│   └── test-install.ps1        # Windows installation, startup and upgrade smoke tests
├── docs/images/                # Workspace and batch preview screenshots using sample data
├── lora_organiser/
│   ├── __init__.py             # Public domain exports and application version
│   ├── __main__.py             # `python -m lora_organiser` GUI entry
│   ├── domain.py               # Immutable domain contracts and task models
│   ├── paths.py                # Application data/cache/log locations
│   ├── storage.py              # SQLite repositories and schema
│   ├── indexer.py              # Layout discovery, scanning, hashes, thumbnails
│   ├── validation.py           # Issues, duplicate analysis, readiness, term counts
│   ├── history.py              # Caption transformations, batch preview and restore preflight
│   ├── operations.py           # Atomic captions, trash/restore, rename, export/transforms
│   ├── tasks.py                # QThreadPool execution, cancellation, task signals/history
│   └── ui/
│       ├── app.py              # Main window and all primary workspaces
│       ├── history.py          # HistoryPage and shared Comparison widget
│       ├── monitor.py          # Debounced filesystem watches and background probes
│       ├── dialogs.py          # Project import and batch-caption dialogs
│       ├── models.py           # Virtualized asset and issue Qt models
│       ├── widgets.py          # Context, statistics, previews, and Task Center
│       ├── theme.py            # Semantic dark/light/system QSS design tokens
│       ├── accents.py          # Theme-aware headings, icons, measured rings and segmented selector
│       ├── motion.py           # Qt transitions, accessible controls and progress feedback
│       ├── views.py            # Animated project covers, thumbnail cards, issue badges and grid placeholders
│       └── icons/              # Navigation, branding, empty state and control SVGs
├── modules/                    # CLI compatibility adapters
│   ├── constants.py
│   ├── captions.py
│   ├── dataset.py
│   ├── collector.py
│   ├── extractor.py
│   └── resizer.py
├── gui/
│   ├── __init__.py             # Compatibility export of the PySide6 run function
│   ├── __main__.py             # `python -m gui` compatibility entry
│   └── app.py                  # Compatibility aliases for MainWindow/LoRAApp
├── tests/
│   ├── test_windows_release.py # Version, release assets, checksums and compilation failure
│   ├── test_phase_two.py       # History, previews, coordination, monitoring, retries and CLI tests
│   ├── test_phase_one.py       # Temporary-dataset and offscreen regression tests for R1–R6
│   ├── test_launchers.py
│   ├── conftest.py
│   ├── test_caption_editor.py
│   ├── test_indexing_validation.py
│   ├── test_operations.py
│   ├── test_storage_ui.py
│   ├── test_ui_motion.py       # Offscreen interaction, scan, motion and safety tests
│   └── test_workspace_lifecycle.py
├── main.py                     # Interactive CLI menu
├── generate_captions.py        # Deprecated shim to main.py; no duplicated logic
├── build_windows.py            # Standalone Windows build and versioned release packaging
├── LoRA Dataset Organiser.exe # Generated Windows application
├── launch_gui.pyw              # GUI bootstrap with startup logging and visible errors
├── launch.bat                  # Visible Windows diagnostic launcher
├── pyproject.toml              # Package metadata, dependencies, scripts, test settings
├── plans.md                    # Proposed improvements and outstanding reliability issues
├── pageRules.md                # Documentation maintenance requirements
└── developmentInfo.md          # This file
```

The former CustomTkinter dashboard implementation and its widget/dialog utility modules were removed after the PySide6 entry point and core workflows received automated parity and UI smoke coverage. Python bytecode directories are generated artifacts and are not part of the architecture.

## System Architecture

The application follows a layered, local-first architecture:

```text
PySide6 UI / interactive CLI
          │
          ▼
Task manager and operation services
          │
          ▼
Domain contracts and validation rules
          │
          ▼
Filesystem (authoritative files) + SQLite/cache (rebuildable state)
```

### Domain layer

`domain.py` defines projects, indexed items, validation issues, operation plans/results, task stages, and readiness/status enums. These types provide the structured contract that replaces print-only success reporting.

### Service layer

- `indexer.py` discovers layouts and scans supported images recursively.
- `validation.py` derives explainable issues and readiness from indexed evidence.
- `operations.py` performs source-changing or export operations with atomic/staged behavior.
- `history.py` shares transform_caption between preview and commit. batch_exclusions checks disk contents, preview_batch calculates proposed changes and restore_conflicts checks an entire selected operation.
- `tasks.py` runs services through `QThreadPool` and communicates via Qt signals.

### Infrastructure layer

- `storage.py` owns the SQLite schema and repository operations.
- `paths.py` resolves application data using `LORA_ORGANISER_DATA_DIR` when set, Windows Local AppData by default, or a cross-platform user-data fallback.
- Dataset files remain authoritative. Dataset index rows, thumbnails and hashes can be rebuilt. Preserve the database for workspace settings, unsaved drafts and undo journals.

### UI layer

`lora_organiser/ui/app.py` provides five primary workspaces plus a global Task Center:

1. Projects
2. Dataset Workspace
3. Quality & Readiness
4. Export
5. History & Trash

The Tasks button opens a panel over the current page. Close or Escape returns focus to the trigger. History stays available across pages.

The application shell keeps project identity, path, indexed image count, readiness, and active processing visible in the dataset context bar.

## State and Data Management

### Project configuration

`ProjectConfig` stores a stable UUID, unique name, optional image/caption roots, explicit caption-location mode, default output root, timestamps, and `PreparationProfile`. Workspaces do not require dataset folders at creation. `CaptionLocationMode` distinguishes unassigned captions, captions beside images, and a separate caption folder; `resolved_caption_root()` is the only supported way for services to resolve that location. The default profile is General 1024, requires captions, and uses a near-duplicate Hamming-distance threshold of five.

### Dataset index

Each `DatasetItem` records:

- Stable ID derived from project ID and relative image path
- Absolute and relative image/caption paths
- Stem, extension, size, and modification timestamp
- Dimensions and readability
- Caption existence, emptiness, cached text, raw UTF-8 content digest and ambiguous pairing status
- SHA-256 and 64-bit difference hash
- Thumbnail cache path and user flag state

Scanning is recursive and ignores `.lora-organiser-trash`. It enumerates files, pairs captions, decodes image metadata, creates bounded-size thumbnails, and optionally calculates hashes. Progress reports the current file and analysis stage. Exact relative paths take priority. A filename-only fallback requires a unique image and caption stem. Shared targets, including two extensions with one stem in the same folder, are marked ambiguous and have no writable caption association. Older unverified cached pairs are ignored until rescan.

MainWindow binds each scan to its originating project, folder configuration and increasing revision. Only the latest matching result may replace that project’s index. AppRepository.replace_items rejects mixed ownership before deleting rows. Switching projects clears export selection. Rescans rebind remaining selections by ID, and path-changing operations invalidate the old index before refresh.

### SQLite

The database contains:

- `projects`
- `dataset_items`
- `caption_drafts` for recovery, keyed by workspace, original image and caption target
- `caption_history` for previous and replacement caption text grouped by operation token, with a restored flag
- `task_history`
- `operation_journal`

Schema version 2 adds `caption_mode` and migrates existing matching image/caption roots to `alongside_images`; distinct roots migrate to `separate`. Empty image roots map to `None` in the domain layer while remaining compatible with the original non-null database column.

The additive caption_drafts and caption_history tables are created on startup for existing v2 databases. AppRepository.save_draft stores the latest text on each edit. list_drafts supplies recovery and clear_draft removes only a matching path and text after a successful save. Drafts are stored locally in plaintext.

Workspace names are case-insensitively unique. Deleting a workspace transactionally removes its project row, indexed items, caption versions, task history, journals, and application thumbnail cache. It never deletes source images, captions, project trash, or exports.

### Tasks

`TaskManager` owns `TaskSnapshot` records and uses `QThreadPool` workers. The dispatcher queues tasks in submission order when they share a workspace or overlapping image or caption roots. Queued work can be cancelled before it enters the pool. Unrelated roots can run concurrently. Completion callbacks run before the next conflicting task starts. Progress is throttled to approximately ten UI events per second.

Statuses are queued, preparing, running, waiting for input, cancelling, completed, completed with warnings, failed, and cancelled. Stages use queued, active, completed, skipped, failed, and cancelled.

TaskWorker respects OperationResult.cancelled for file operations and uses the cancellation signal for work stopped before execution or interrupted scans. Task Center distinguishes cancellation before commit, partial changes and a completed operation with a late cancellation request. Result summaries include committed, skipped and failed counts and the export location on success. Detailed file lists remain in the diagnostic log.

Task history persists across launches. Task Center shows changed, skipped and failed counts. Open folder uses the local export path and View log displays read-only diagnostics. Retry failed is available for file access errors during caption creation or batch editing. The original workspace, item paths and content revision must still match. Successful files and content conflicts are never automatically retried. Retry metadata is kept locally with the task and omitted from diagnostic logs. Work interrupted by a prior application exit is recovered as failed with an explanatory result. Each task has a text/JSON diagnostic log under the application log directory.

## User Workflows

### Create and open a project

1. Select New project.
2. Enter a unique workspace name; image, caption, and export folders are optional.
3. When folders are supplied, choose captions unassigned, beside images, or in a separate folder and review the layout preflight.
4. Create the workspace; it opens immediately even when no folders are assigned.
5. Empty or unavailable workspaces show setup actions for adding images, configuring captions, and editing settings.
6. Once an accessible image root exists, a background scan incrementally supplies thumbnails, metadata, hashes, issues, and readiness.

The first-run screen explains how to start with a name and connect folders later. Recent workspaces show indexed counts and folder availability. Selecting a project displays up to three cached thumbnails, its location, and caption progress. Projects without thumbnails show the collection illustration. Open the selected project with the main action, Enter or a double-click. The selection also offers Rename, Settings and Delete. Settings also opens from the active workspace. The folder setup action opens the same editor. The separate caption folder field appears only for that location mode. To remove workspace records, review the consequences and hold the delete control for 1.3 seconds with a pointer or Space. Releasing early or leaving the control cancels the hold. Cancel and Escape dismiss the dialog. Deleting the workspace requires completing the hold. Moving image pairs to recoverable trash retains its separate confirmation. Folder changes preserve the workspace ID, clear only stale index data, update filesystem watchers, and start a fresh scan. Name/profile-only changes reuse the current index. Edits that could race with active tasks are blocked until those tasks settle.

### Curate and caption

- Search filenames and caption text. Ctrl+F focuses the visible search field. Escape collapses it without clearing the query. The clear button removes the query.
- Use the sliding Images and Captions selector to switch between larger thumbnails and caption excerpts. Grid thumbnails fill their frames. The inspector preserves the full framing. A check mark identifies selected files and text badges distinguish ready, missing, empty and unreadable states.
- Filter all, missing-caption, empty-caption, or unreadable images.
- Select items visually with standard extended-selection keyboard behavior.
- Inspect thumbnails, dimensions, file size, format, and caption state.
- Select any image and edit its caption inline. When no caption file exists, typing and autosaving—or choosing Create caption—creates the matching `.txt` file in the configured caption location without a separate setup step.
- A 750 ms debounce autosaves through an atomic temporary-file replacement; Ctrl+S saves immediately. Pending drafts are bound to their originating image, flushed when selection changes, and serialized per image so delayed saves cannot target the wrong image or overwrite newer text.
- Missing-caption selections explain that typing will create a caption. Save failures retain the draft and expose inline Retry and Edit workspace actions.
- Closing, switching workspaces, rescanning or editing folder settings flushes pending saves and waits asynchronously for queued revisions. When saving fails, a persisted recovery copy allows navigation. If neither copy can be saved, the transition is blocked.
- On reopening, use Review recovered captions and Open in editor to inspect a draft. Selecting another image leaves the recovery copy intact. A disconnected draft can be saved under a new filename. Review outstanding drafts before deleting a workspace.
- Create only missing caption files. Existing captions are preserved.
- Batch prepend, append, or find/replace selected captions. The app checks the selected files on disk before opening the editor. The live preview lists changes first, then exclusions with reasons. It shows the actual before and after text, highlights differing words and disables Apply when no file would change.
- Move selected image/caption pairs to project-local recoverable trash.
- Rename all indexed pairs after collision preflight. The Rename all control applies to the dataset regardless of selection.

DatasetMonitor watches nested directories and caption files using QFileSystemWatcher. It coalesces notifications over 320 ms, reattaches replaced files and compares background snapshots against the index. A 15-second poll covers missed notifications. The monitor suppresses expected app writes and rejects results from earlier workspace revisions. Choose Rescan now on the reconciliation banner to refresh.

### History & Trash

Select a workspace and open History & Trash. Pick a move or caption edit and use the file selector to inspect each pair’s paths or compare the previous and new text. Review restore or Review undo checks the whole operation before confirmation. The worker checks it again before applying changes. Resolve conflicts or undo newer changes first.

AppRepository.list_history merges recoverable move journals with caption versions. history_entry loads the selected files. record_caption stores original and replacement text locally before a write. Failed writes drop their pending version. Each batch shares a token for committed files. Undo checks the exact saved bytes and rolls back already restored captions on error or cancellation. Undoing a newly created caption moves it to private trash. Completed caption undos remain visible as Undone. Successful move restores consume the undo journal.

### Quality and readiness

Validation reports:

- No images
- Unreadable images
- Missing and empty required captions
- Ambiguous caption associations with affected images and repair guidance
- Orphan captions
- Exact duplicates using SHA-256
- Near-duplicate candidates using a complete BK-tree Hamming-distance search over 64-bit difference hashes
- Images below the configured target resolution
- Repeated stems that may become ambiguous when flattened

Readiness states are Blocked, Needs review, Ready with warnings, and Ready. There is no opaque score. The overview shows measured caption coverage, severity labels, common terms and an all-clear message when a nonempty dataset has no issues. Double-click a row or press Enter to review it. Each issue supplies a plain-language explanation, recommendation, affected count, and item review. Duplicate issues open a side-by-side image/caption comparison and never delete automatically.

Caption “balance” is limited to observable frequent terms. The application does not claim semantic dataset balance without a model-backed analyzer.

### Export

Export supports all indexed items or the current selection, combined or split folder layouts, preserved or sequential names, and optional fit/crop/pad image transforms.

The export page separates destination and naming options from framing settings and explains the selected transform. Its pinned summary counts missing or empty captions in the chosen scope. The before/after divider previews the selected content. Target dimensions become available when a transform is selected. Export writes into a unique staging folder, verifies generated names, creates `export-manifest.json` and `EXPORT-SUMMARY.md`, and atomically commits a versioned output folder. Existing destinations are never silently overwritten. The last cancellation check runs after both reports and immediately before the staging directory is published. Earlier cancellation cleans up staging. After publication, the output remains and the task reports completion.

## File-Operation Safety Rules

- Caption edits use temporary files, flush/fsync and atomic publication. New captions use exclusive creation. Batch edits wait for inline saves, read raw file contents and compare the indexed digest both before editing and immediately before replacement. Changed files are reported individually for review and rescan. Conflicts leave the newer files intact. The editor is disabled during bulk writes and index refresh.
- Direct editor saves preserve the image-relative path under separate caption roots, create required parent directories, and update the in-memory and SQLite index after success without requiring a rescan.
- Missing-caption creation uses exclusive creation and skips existing files.
- Rename and restore validate one-to-one mappings and stage all sources before moving them into unoccupied destinations. A failure during publication or journaling returns published files to staging before restoring sources. Version 2 journal payloads store original and current paths in that order. Legacy reversed rename records are normalized on read. restore_operation consumes a token only after success. Failed restores remain retryable after resolving conflicts.
- Rename and trash recheck indexed source metadata and caption contents in the worker. New move journals record file identities to detect replacement before restore. Trash moves image/caption pairs to `.lora-organiser-trash/<operation-id>` and records restore paths.
- Export and transforms are non-destructive and staged.
- CLI split, collect, caption, and resize adapters do not overwrite existing destination files.
- Validation failures and exceptions return unsuccessful `OperationResult` values; they cannot be reported as success by the task layer.
- Closing with active work keeps the application open. Users may request safe cancellation and close again after tasks settle.

## UI and Design System

The UI uses semantic QSS tokens and supports dark, light, and system theme choices. Dark is the startup default. System theme follows Qt color-scheme changes. The navigation rail uses bundled SVG icons and collapses to icons with tooltips and accessible names below 1090 logical pixels. The workspace keeps filters above the grid and selection actions below it. Dataset files, task processing and persistence use the existing services.

### Motion and feedback

- `ui/accents.py` supplies `Emblem`, `Heading`, `Segments` and theme-aware button icons. Caption rings use indexed counts. The Task Center ring follows the selected task when its total is known. The Images and Captions control uses mutually exclusive, keyboard-focusable Qt buttons.
- `ui/views.py` supplies `ProjectCover`, which animates the selected project’s cached thumbnails into a fan. `ProjectsPage` uses the same repository reads as the project list and refreshes its caption summary after an inline save.
- `ui/dialogs.py` uses `ActionDialog` for workspace renaming, confirmations, notices and errors. Confirmation buttons state the action. Cancel or Keep open is the default for file operations and task cancellation. The workspace deletion dialog remains separate and requires a hold. The batch editor reveals replacement text only in Find and replace mode. Native operating system folder pickers remain in use.

- `ui/motion.py` defines timing constants and `Tween`, a parent-owned QVariantAnimation that can reverse from the current value. `Rail` moves the two edges of the active indicator at different speeds. `Fade` briefly paints the previous page above the live page without intercepting input.
- `Combo` uses Qt popup placement and keyboard handling. The popup opens toward its native position. A brief closing snapshot is used only inside the host window. Native file dialogs, text context menus and system alerts retain their platform behavior.
- `Button`, `Search`, `Switch` and `HoldButton` retain Qt input semantics. The hold timer measures deliberate confirmation even with reduced motion enabled. The button fills and a ring around the bin shows elapsed hold time. `DeleteIndicator` raises the lid during the hold when motion is enabled. Releasing early reverses the feedback and resets the timer.
- `ActionButton` keeps its size and tracks availability separately from busy state. MainWindow tracks task IDs and associates progress with actions for the current project. It displays a percentage only when the worker supplies a positive total. Otherwise a working label and an indeterminate indicator appear. Caption feedback follows the selected draft. Task Center retains cancellation and history.
- `ui/views.py` provides `CardDelegate` and `AssetGrid`. Grid placeholders appear after 180 ms on scans with no cached images, pulse only while visible and fade out over 220 ms. Rescans leave indexed images visible. The grid paints visible cells and reserves scrollbar space before loading.
- Windows client-area animation preference is checked at startup and on window activation. Other platforms use the Qt style animation hint. The Motion switch can further reduce motion during the session. Disabling motion settles transitions and stops pulsing and indeterminate timers. Neither the theme nor motion override persists between launches.

Interaction standards:

- Minimum 40 px control height
- Tinted selection, keyboard focus markers and subtle field fills without bright outline changes
- Navigation, image grid and inspector visible at 1280 px and above
- Inspector toggle and narrower navigation below desktop breakpoints
- Minimum supported window size of 960×640
- Task Center opens in 240 ms and closes in 150 ms when motion is enabled
- Inline reconciliation messages, completion dialogs for significant outputs, Task Center history, and diagnostic logs
- Modal dialogs are reserved for destructive commits, project setup, batch edit choices, and export confirmation

The project is Python/PySide6, not React or Next.js, so the React-only `ui-tag` convention in the supplied workspace instructions does not apply. No access-control, role, permission, or wrapper logic exists.

## CLI and Compatibility

`main.py` retains the existing menu numbers and adds option 8 for restore. Functions in `modules/` keep their original positional arguments and now return structured `OperationResult` values in addition to concise print output.

Compatibility behavior includes:

- Missing-caption creation preserves existing text.
- Sequential rename uses the same safe plan/commit implementation as the desktop application.
- Split skips existing destination files.
- Collection continues numbering after existing numeric files.
- Option 5 moves numbered images and matching captions to recoverable trash. A unique matching workspace supplies its caption folder, or specify the folder explicitly. Ambiguous numbers are refused. Save the printed token and use option 8 to inspect and confirm restore. The CLI helper restore_by_token and the desktop both call restore_operation.
- Option 6 offers fit (default), crop, pad and stretch through the same transform_image function used by exports. The Python resize_images adapter defaults to stretch for compatibility with existing callers. It publishes only to unoccupied filenames.

`generate_captions.py` delegates to `main.py` for backward compatibility. `python -m gui` and `python -m lora_organiser` start PySide6 directly. On Windows, `launch.bat` runs the source with console Python so errors remain visible. The standalone executable uses `launch_gui.pyw`, which logs startup failures to `%LOCALAPPDATA%/LoRADatasetOrganiser/startup-error.log` and shows a Windows error dialog.

## Public Interfaces

Important domain contracts:

| Type | Purpose |
|---|---|
| `ProjectConfig` | Persistent dataset identity, roots, defaults, and preparation profile |
| `CaptionLocationMode` | Explicit unassigned, alongside-images, or separate-caption-folder semantics |
| `DatasetItem` | Indexed image/caption evidence and cache keys |
| `ValidationIssue` | Explainable severity, recommendation, and affected items |
| `OperationPlan` | Previewable writes, moves, conflicts, warnings, and estimates |
| `OperationResult` | Success, explicit cancellation, committed/skipped files, warnings/errors, timing, undo/output details |
| `TaskSnapshot` | Persisted status, stages, counts, output and log paths, and safe retry metadata |

There is no network API layer. Internal service functions are callable directly by the CLI, GUI task workers, and tests.

## Dependencies and Configuration

Runtime and development dependencies are declared in `pyproject.toml`.

| Dependency | Purpose |
|---|---|
| PySide6 | Desktop widgets, virtual models, threads, signals, filesystem watching, animation |
| Pillow | Image decoding, metadata, thumbnails, hashes, resize/crop/pad transforms |
| pytest | Unit, integration, compatibility, and offscreen UI smoke tests |
| pytest-qt | Optional richer Qt interaction tests for future development |
| PyInstaller | Optional Windows build tool for packaging the GUI and runtime |
| tomli | Reads the package version for release builds and tests on Python 3.10. Later versions use tomllib |
| Inno Setup 7 | Build-only compiler for the per-user Windows installer |
| PowerShell 7 | Prepares the compiler and runs Windows installer checks |

No environment variable is required. `LORA_ORGANISER_DATA_DIR` exists for tests, portable setups, and controlled storage overrides. Normal Windows storage uses `%LOCALAPPDATA%/LoRADatasetOrganiser`.

Startup commands:

```text
python -m gui
python -m lora_organiser
python main.py
```

Install from source with `pip install .`; install development tools with `pip install .[dev]`.

### Windows executable

Double-click `LoRA Dataset Organiser.exe` in the project root. The desktop shortcut on this machine points to that file. The executable includes Python, PySide6, Pillow, SQLite, the Qt Windows and SVG plugins, and all bundled artwork. It uses the same workspace database and startup diagnostics as the source launchers. Keep the executable at this path for the shortcut to work.

Close the executable before rebuilding it from the project root. Install the optional build tools once in a Windows Python environment and run the second command after each source change.

```powershell
python -m pip install ".[windows-build]"
python build_windows.py
```

The builder converts the existing SVG brand mark to an ICO and runs PyInstaller against `launch_gui.pyw` in a temporary build directory. It replaces the output only after packaging succeeds. The script does not create desktop shortcuts.

### Windows installer and release automation

In PowerShell 7, run `.\windows\get-inno.ps1` to download the pinned Inno Setup 7.1.1 x64 compiler, check its SHA-256 and install it in portable mode under ignored `build/inno/`. Keep the download version and digest in sync when updating the compiler. With x64 Python and the Windows build dependencies, `python -B build_windows.py --release` stages a fresh PyInstaller bundle without replacing the project-root executable. Optional `--tag vX.Y.Z` enforces a matching release tag. `release_version` checks the numeric version in pyproject.toml against the package version. `package_release` compiles the setup program using the same payload as the portable download. `write_checksums` produces a SHA-256 manifest with LF endings. All three files go under ignored `dist/windows/<version>/`.

`windows/installer.iss` installs just the bundled app and its uninstaller for the current user. The default location is `%LOCALAPPDATA%\Programs\LoRA Dataset Organiser\`. Keep the AppId `Kiz9R.LoRADatasetOrganiser` stable so upgrades find the previous installation. Setup registers the Start menu entry, offers a desktop shortcut and offers to launch on completion. Close the app before an upgrade. Uninstall leaves the separate default data directory, private trash and user datasets intact. The portable download shares the same data directory.

The Windows release workflow runs on manual dispatch or pushed `v*` tags. Its read-only Windows job checks the version, runs pytest, builds the installer, exercises it and uploads the windows-x64 artifact. Only a matching tag push can reach the Linux draft job. That job has contents write permission, checks the two downloads against the manifest and uses the built-in GitHub token and GitHub CLI to create a draft for the existing tag. It never publishes automatically. Review the notes and assets in Releases before publishing. See the [README](README.md#build-and-release-the-windows-installer) for release commands.

## Testing

The automated suite currently contains 110 passing tests covering:

- Windows release tag checks, installer and portable packaging, exact checksum contents and preservation of a prior release on compiler failure

- Phase 2 regression coverage for single and grouped undo, history UI and conflict preflight, preview-to-file parity, overlapping folder tasks, nested changes, task actions, safe retries and CLI recovery and transforms

- Phase 1 regression coverage for immediate close, draft recovery, switching and folder reassignment, overlapping scans, ambiguous matches, staged rename and restore failures, concurrent edits, partial results and export cancellation boundaries

- Layout discovery and recursive indexing
- Thumbnails and hashes
- Missing captions, unreadable images, and exact duplicates
- Safe caption creation and atomic saves
- Direct autosave creation from the image editor, nested separate-caption paths, selection-bound drafts, retry state, and stale-save protection
- Trash and restore journals
- Pair-safe sequential rename
- Versioned transformed exports and manifests
- Cancellation before export commit
- SQLite project round trips
- Offscreen PySide6 application construction
- Background task completion and persistence
- CLI compatibility adapters and non-overwrite behavior
- Empty workspace creation, persistence, and later folder assignment
- Explicit caption-location resolution and case-insensitive unique names
- Backward-compatible database migration to schema version 2
- Workspace record deletion while preserving all user dataset files
- Create/edit dialog behavior and empty-workspace UI states
- Bootstrap error logging, batch launcher checks, isolated installer startup and acknowledged Qt shutdown
- Navigation reversal, live motion changes, three themes, compact layouts, popup keyboard selection, query preservation, delayed placeholders, progress, disabled actions, interrupted holds, keyboard confirmation and short-click rejection in reduced motion
- A real temporary scan, keyboard grid selection and refresh with cached content

### Release verification

The runner passes `--installer-smoke-test` to each isolated launch. This mode requires `LORA_ORGANISER_DATA_DIR`. After finding a responsive main window and database, the runner creates `close.request` in that directory. A Qt timer in `run_gui` invokes the normal window close handler and renames the file to `close.accepted` on success. Each launch requires a fresh acknowledgement, Qt process termination and a zero launcher exit code within the shutdown deadline. A timeout reports which processes exited. Normal launches do not poll for files.

After building the release, run `.\windows\test-install.ps1 -Version 2.0.0` in PowerShell 7 with the actual release version. Use a clean Windows account. The script checks for existing registration and shortcuts, verifies checksums, runs silent setup in a unique build subdirectory and checks the Start menu target. It tests the installed and portable apps from a different working directory with an isolated `LORA_ORGANISER_DATA_DIR` and Python absent from PATH. It checks responsive windows and clean exits, upgrades a placeholder 0.0.0 installation and verifies the payload and registration. Database hashes must survive upgrading and uninstalling. Successful runs remove their temporary directories. CI also uses `-DesktopShortcut` to test creation and removal of the optional shortcut.

Additional UI tests exercise project selection and caption counts, compact preview spacing, segmented view switching, conditional fields, confirmation defaults and export scope. All 12 tests in `test_ui_motion.py` also passed at 150% Qt display scaling.

Run verification with:

```text
python -B -m pytest
```

The test configuration disables pytest's local cache because the source workspace may be read-only while temporary test directories remain writable.

## Known Limitations and Technical Debt

Phases 1 and 2 of `plans.md` are complete. File conflict detection is optimistic. Separate CLI processes, other app instances and external editors do not share the desktop task queue and can still race the final filesystem replacement. Rollback reports errors if a destination becomes occupied or storage becomes unavailable. Rename staging does not provide crash recovery from power loss. Offscreen tests do not establish native touch, screen reader or hardware performance results.

- The UI is desktop-first; there is no mobile layout.
- The Windows downloads are unsigned and may trigger SmartScreen. The automated checks cover silent setup and a simulated upgrade. Review the interactive installer and the hosted draft before publication.
- Initial full hash analysis is CPU/storage intensive for very large datasets, though it runs outside the GUI thread and reports progress.
- Thumbnail decoding for visible Qt icons still occurs lazily in the GUI process; the heavy thumbnail creation occurs in the worker.
- A manual rescan remains available if the OS misses an event and an external tool preserves the file metadata.
- Caption history starts with edits made by this build. Stored versions are plaintext and grow with usage. Older move journals lack the newer file identity checks. A sudden process interruption can leave a history entry requiring manual conflict review.
- The default preparation profile is general guidance, not a guarantee for every trainer or base model.
- AI caption generation, semantic image clustering, face detection, training execution, and trainer-specific configuration are intentionally outside the current release.
- Performance behavior is designed for incremental 10,000-image workspaces, but formal hardware-specific benchmark baselines are not yet automated in CI.

## Development Conventions

- Keep the [README](README.md) aligned with the user-visible workflow and launch commands. Use repository-relative links and sample data for screenshots. This file remains the reference for implementation details.
- Keep personal datasets, exports and application state outside the checkout. The root ignore rules protect the default CLI folders, local databases, logs, recoverable trash, temporary files and generated Windows builds. Review custom paths before committing.
- Snake case for Python functions/variables and upper case for constants.
- Type annotations on public domain and service contracts.
- Immutable dataclasses for project, item, issue, plan, and result values.
- Structured results rather than log-text parsing.
- Dataset files are authoritative; indexes and caches must remain rebuildable.
- Non-destructive defaults, preflight before mutation, staging before commit, and no silent overwrite.
- Worker threads communicate through Qt signals and never mutate widgets.
- User-facing messages explain what happened, why it matters, and what to do next.
- `developmentInfo.md` must be updated in the same change as architecture or behavior.

## Development History

| Date | Change | Details |
|---|---|---|
| Initial | Core CLI | Caption creation, sequential rename, split, and image collection |
| Later v1 | Utility expansion | Numeric extract/delete and Pillow resize workflows |
| Later v1 | CustomTkinter GUI | Dashboard cards, modal folder flows, progress, console, and activity feed |
| 2026-08-22 | v2 architecture | Added domain contracts, SQLite persistence, indexing, validation, safe operations, and structured tasks |
| 2026-08-22 | PySide6 workspace | Added Projects, Dataset Workspace, Quality & Readiness, Export, Task Center, responsive panels, themes, and reduced motion |
| 2026-08-22 | Dataset intelligence | Added metadata, thumbnails, caption states, SHA-256 exact duplicates, difference-hash near duplicates, orphan checks, and explicit readiness |
| 2026-08-22 | Safety overhaul | Added atomic captions, recoverable trash, staged rename/rollback, versioned export, manifests, and non-overwrite CLI behavior |
| 2026-08-22 | Cutover and tests | Switched standard launchers to PySide6, removed the CustomTkinter implementation, removed duplicated legacy script logic, and added 13 automated tests |
| 2026-08-22 | Workspace lifecycle and launcher fix | Added empty workspace creation, rename/edit/delete management, delayed folder assignment, caption-location modes, schema migration, setup states, robust VBS Python discovery, startup error logs, and expanded the suite to 21 tests |
| 2026-09-02 | Direct caption editor creation | Missing captions can now be created by typing in the selected image's editor; added per-image draft/revision tracking, serialized autosaves, inline retry/settings recovery, immediate readiness/export refresh, and expanded the suite to 26 tests |
| 2026-12-29 | Desktop interface and interaction refresh | Updated UI app, dialogs, theme, widgets and icons. Added motion.py, views.py and test_ui_motion.py for guided setup, responsive browsing, task feedback and accessible confirmation. No new dependencies, data migration or CLI changes. The suite now has 34 tests. |
| 2026-12-29 | Standalone Windows launcher | Added `build_windows.py` and an optional build dependency in `pyproject.toml`. Built the windowed executable, verified isolated startup and clean exit, then confirmed startup through the desktop shortcut. No database migration required. |
| 2026-12-29 | Workspace deletion confirmation | Refreshed the dialog in `ui/dialogs.py` and the timer feedback in `ui/motion.py`. The only actions are Cancel and Hold to delete. Updated `tests/test_ui_motion.py` to verify that brief presses cannot confirm. The record removal service and image trash flow are unchanged. |
| 2026-12-29 | Consistent desktop design | Added `ui/accents.py` and 15 SVG icons. Updated `ui/app.py`, `ui/dialogs.py`, `ui/theme.py`, `ui/views.py` and `ui/widgets.py` to extend the deletion dialog’s visual treatment to project previews, workspace feedback, quality, export, tasks and confirmations. Four more tests in `tests/test_ui_motion.py` bring the suite to 38. No storage, operation or dependency changes. |
| 2026-12-29 | Focus and selection styling | Removed bright focus and selection borders in theme.py, motion.py and views.py. Selected cards keep their tint and selection symbols. Keyboard focus uses a small marker on buttons, switches and cards. Added a keyboard-to-mouse regression test in `tests/test_ui_motion.py`. |
| 2026-12-29 | Phase 1 reliability | Added persistent caption recovery, workspace-scoped scan revisions, unambiguous pairing, staged rename undo, caption conflict detection and commit-aware task outcomes. Added 37 regression cases to tests/test_phase_one.py. No new dependencies. |
| 2026-12-29 | Phase 2 undo and reliability | Added History & Trash, caption versions, live previews, overlapping-folder task coordination, nested change monitoring, Task Center actions and CLI pair recovery and transforms. Added 29 regression cases. No new dependencies. |
| 2026-12-29 | GitHub documentation | Added the user README, two desktop screenshots and repository ignore rules. Pointed Python package metadata at README.md. No runtime, storage or dependency changes. |
| 2026-12-29 | Windows launcher cleanup | Removed `launch.vbs` and `Lora Dataset Organiser.vbs` because the desktop shortcut opens the standalone executable directly. Updated `tests/test_launchers.py` to cover the batch launcher. Custom shortcuts to either removed script should target `LoRA Dataset Organiser.exe`. |
| 2026-12-29 | Windows release packaging | Extended build_windows.py and pyproject.toml, added windows/ scripts, a tag-triggered draft workflow and three release tests. Verified local x64 installer and portable builds, clean install, upgrade fixture, Start menu, startup and uninstall with isolated data. Workflow passed actionlint. No app schema or runtime dependency changes. |
| 2026-12-30 | Installer shutdown verification | The first hosted build timed out waiting for the upgraded app to exit after a Windows close request. Updated windows/test-install.ps1 and ui/app.py to coordinate an acknowledged Qt close in isolated test mode. Added two regression tests in tests/test_launchers.py. No workspace or data migration. |

## Current Project Status

Phases 1 and 2 are complete. Phase 3 covers captioning, curation and browsing.

Completed:

- PySide6 application cutover and compatibility entry points
- Persistent project/index/task/journal storage
- Complete workspace create/open/rename/edit/delete lifecycle with optional delayed folder assignment
- Explicit unassigned/alongside/separate caption configuration and setup states
- Virtual image/caption workspace with filters, selection, inspector, and autosave
- Batch caption editing, safe trash, sequential rename, and selection export
- Quality/readiness workspace with duplicate comparison and actionable issues
- Guided combined/split versioned export with transforms, preview, summary, and manifest
- Background tasks, stages, cancellation, history, logs, safe close, themes, and reduced motion
- History & Trash, caption undo, live batch previews, nested monitoring and safe task retries
- Structured CLI adapters and automated test coverage
- Windows GUI bootstrap with startup logging and a batch launcher for source diagnostics
- Standalone Windows executable, per-user installer, versioned checksums and GitHub draft release workflow

Deliberately deferred:

- AI caption provider implementation
- Training execution or trainer-specific integrations
- Semantic dataset analysis that requires ML models
- Cloud sync, accounts, telemetry, and access control

---

Last synchronized with implementation: 2026-12-30, v2.0.0.
