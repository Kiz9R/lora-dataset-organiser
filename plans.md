# LoRA Dataset Organiser — Improvement Plan

Created: 2026-09-28  
Status: Phases 1 and 2 and the Windows packaging milestone are implemented as of 2026-12-29. Phases 3–5 remain planned.

This document records the project review, known reliability gaps, proposed features, and recommended implementation order. `developmentInfo.md` remains the reference for the implemented architecture and must be updated when implementation changes. Unchecked items below are planned work, not existing capabilities.

## Review baseline

The application is a local Python/PySide6 desktop and CLI tool using Pillow and SQLite. Existing capabilities include persistent workspaces, image browsing, caption autosave, batch caption editing, duplicate checks, background tasks, recoverable trash services, and versioned exports.

- The existing automated suite passed: **26 tests**, run during the review on 2026-09-28.
- Additional checks used temporary datasets and offscreen Qt objects to reproduce the reliability issues below.
- Those original tests did not cover all of these failure scenarios.
- The review did not include a complete interactive visual audit or a large-dataset performance benchmark.
- The initial review recorded failures before implementation began.

## Recommended roadmap

| Phase | Focus | Completion target |
|---|---|---|
| 1 | Data preservation and workspace isolation | Reproduced reliability failures fixed and covered by regression tests |
| 2 | Undo, history, and operational reliability | Recoverable edits, understandable outcomes, and coordinated background work |
| 3 | Captioning, curation, and browsing | Faster manual preparation with persistent review state |
| 4 | Crop/bucket preparation and trainer exports | Reproducible exports suited to a selected training workflow |
| 5 | Optional AI assistance | Reviewable caption suggestions with resumable processing |

Performance, maintainability, testing, and packaging improvements should accompany the relevant phases rather than wait until the end.

## Phase 1 — Reliability fixes

Completed 2026-12-29. All 27 checklist items are covered by the implementation and regression suite. The observations below describe the original failures. See `tests/test_phase_one.py` for 37 new regression cases and `developmentInfo.md` for recovery instructions and limitations. The full suite passed 76 tests.

### R1. Preserve pending captions — Critical

**Observed:** Switching workspaces clears pending drafts. Closing before the 750 ms autosave timer fires can accept the close while a draft is still unsaved.

**Relevant code:** `lora_organiser/ui/app.py`: `WorkspacePage.set_data`, caption draft handling, and `MainWindow.closeEvent`.

- [x] Flush pending edits before switching workspaces, changing caption locations, or closing.
- [x] Wait for save completion or retain a recoverable draft when saving fails.
- [x] Persist drafts for recovery after an interrupted application session.
- [x] Add regression tests for immediate close, workspace switching, failed saves, and restart recovery.

**Acceptance:** A typed caption is either saved to its originating image or retained as an explicitly recoverable draft; transitions never silently discard it.

### R2. Isolate asynchronous results by workspace — Critical

**Observed:** `_scan_finished` applies its results to the currently open project without checking the originating project. Supplying project A's completed scan while project B is active displays A's items in B's workspace and attempts to persist using B's project context.

**Relevant code:** `lora_organiser/ui/app.py`: `_start_scan`, `_scan_finished`, `_open_project`, and export selection state.

- [x] Carry the originating project ID and scan revision through completion callbacks.
- [x] Persist results only against their originating project and reject mismatched item ownership.
- [x] Ignore stale scan generations when refreshing the active UI.
- [x] Reset or explicitly scope export selections when switching workspaces.
- [x] Test A-to-B switching during a scan, overlapping rescans, and folder reassignment.

**Acceptance:** Results from one workspace never populate or mutate another workspace's index or selection.

### R3. Prevent ambiguous caption pairing — High

**Observed:** With `a/same.png`, `b/same.png`, and only `a/same.txt`, the scanner associates both images with `a/same.txt` through filename fallback.

**Relevant code:** `lora_organiser/indexer.py`: `scan_project`; downstream caption, rename, and trash operations.

- [x] Prefer exact image-relative-path matching.
- [x] Permit filename-only fallback only when the pairing is unambiguous.
- [x] Report ambiguous or shared caption associations as actionable validation issues.
- [x] Test repeated stems, nested separate-caption folders, and images sharing a stem across extensions.

**Acceptance:** Editing or removing one image cannot affect another image's caption because of an ambiguous automatic match.

### R4. Repair rename undo — High

**Observed:** A successful sequential rename produces a journal mapping whose direction does not match `restore_operation`; restoring the operation fails with an existing-path error.

**Relevant code:** `lora_organiser/operations.py`: `execute_rename`, `restore_operation`; `lora_organiser/storage.py`: operation journals.

- [x] Define a consistent journal format for original and current paths.
- [x] Restore rename operations with collision-safe staging, including overlapping name mappings.
- [x] Review rollback behavior after partial commit and journal-write failure.
- [x] Test rename/restore round trips, destination conflicts, partial failures, and repeat restore attempts.

**Acceptance:** Images and captions return to their original paths without overwriting unrelated files.

### R5. Protect newer caption contents during batch edits — High

**Observed:** Batch edits use cached `DatasetItem.caption_text`. A caption changed externally after scanning is overwritten using the old text.

**Relevant code:** `lora_organiser/operations.py`: `batch_update_captions`; batch editing UI and task scheduling.

- [x] Read current file contents before applying an edit.
- [x] Detect changes between preview and commit using a content fingerprint or equivalent revision check.
- [x] Report conflicts and preserve newer contents until resolved.
- [x] Coordinate batch edits with pending individual autosaves.
- [x] Test external edits, queued edits, partial failures, and cancellation.

**Acceptance:** A batch operation never silently replaces newer caption contents with an edit based on stale text.

### R6. Make cancellation reflect actual outcomes — Medium

**Observed:** Setting cancellation in the final image's export progress callback still allows the export folder to be committed. The worker also chooses a cancelled status based on the event even when an operation has returned a committed result.

**Relevant code:** `lora_organiser/operations.py`: `export_dataset`; `lora_organiser/tasks.py`: `TaskWorker.run`.

- [x] Check cancellation immediately before the export commit boundary.
- [x] Define the point after which an operation is committed and no longer cancellable.
- [x] Preserve committed/skipped/error details when cancellation occurs.
- [x] Distinguish cancellation before commit, partial completion, and completion before a late cancellation request.
- [x] Test cancellation before processing, during processing, after the final item, and around commit.

**Acceptance:** The Task Center accurately reports whether output exists and what changed.

## Phase 2 — Undo, history, and operational reliability

Completed 2026-12-29. All seven items are implemented. The 29 new cases in `tests/test_phase_two.py` bring the passing suite to 105. The Windows build passed isolated startup, history schema, database integrity and exit checks. See `developmentInfo.md` for workflows, retry eligibility and limitations.

- [x] **Visible Trash/Undo history:** Browse recoverable operations, inspect affected pairs, and restore selected operations after conflict preflight.
- [x] **Caption history:** Retain prior contents for single and batch edits; expose understandable before/after differences and undo.
- [x] **Real batch previews:** Display actual affected captions, replacement results, changed-file counts, and exclusions.
- [x] **Background coordination:** Prevent scans from racing with rename/trash operations; validate stale results and serialize conflicting operations.
- [x] **External change detection:** Detect nested-folder and caption-content changes, coalesce notifications, and retain an explicit reconciliation path.
- [x] **Task actions:** Add open-output-folder, view-log, and retry-failed-files actions, with accurate changed/skipped/failed counts. Retry only work that is safe to repeat.
- [x] **CLI parity:** Reuse pair-aware services. Offer recoverable pair deletion and shared fit/crop/pad behavior.

## Before Phase 3 — Windows distribution

- [x] Build a per-user Windows x64 installer with a Start menu entry, optional desktop shortcut, launch option and uninstaller.
- [x] Package the standalone executable and SHA-256 checksums alongside the installer.
- [x] Verify clean installation, simulated upgrade, startup, removal and workspace database preservation locally.
- [x] Add a manual GitHub Actions rehearsal and tag-triggered draft release with verified assets.
- [ ] Confirm a hosted workflow run and review the first draft before publishing. The local workflow passed static validation. Builds are unsigned.

## Phase 3 — Captioning, curation, and browsing

### Caption editor

- [ ] Add tag chips alongside plain-text editing.
- [ ] Autocomplete from captions already present in the dataset.
- [ ] Add configurable trigger-word checks and duplicate-tag cleanup.
- [ ] Support reusable caption templates.
- [ ] Add save-and-next and efficient keyboard navigation.
- [ ] Preserve user text and tag order unless the user explicitly applies a transformation.

### Review workflow

- [ ] Add persistent keep/reject/needs-review states, ratings, and notes.
- [ ] Support keyboard-driven review without immediately deleting files.
- [ ] Make review state survive rescans and planned renames.
- [ ] Add saved filters and combined queries, such as missing trigger word plus portrait orientation plus unreviewed.

### Browsing and preferences

- [ ] Sort by filename, dimensions, file size, and review state.
- [ ] Add adjustable thumbnail sizes and folder navigation.
- [ ] Add full-resolution zoom and pan.
- [ ] Persist theme, motion preference, window layout, thumbnail size, filters, and export choices at the appropriate app/workspace scope.

### Quality and duplicate review

- [ ] Open a filtered workspace directly from an issue such as missing captions.
- [ ] List actual orphan-caption paths and provide relevant review actions.
- [ ] Allow intentional warnings to be acknowledged and remembered, invalidating the acknowledgement when relevant files change.
- [ ] Browse every image in a duplicate group; the current comparison shows only the first two.
- [ ] Compare resolution, captions, and full-size details; select a keeper and review removal candidates.
- [ ] Allow intentional duplicates to be dismissed without deleting them.

## Phase 4 — Image preparation and reproducible exports

### Crop and bucket preparation

- [ ] Add adjustable crop position and per-image overrides.
- [ ] Preview crop loss before export.
- [ ] Group images by aspect ratio and preview proposed training buckets.
- [ ] Add an explicit no-upscale option.
- [ ] Apply EXIF orientation consistently across indexing, preview, and transforms.
- [ ] Make color-mode conversion, transparency handling, output format, and compression explicit.

### Export preflight

- [ ] Show the complete source-to-output filename mapping before copying.
- [ ] Detect collisions and missing captions before processing begins.
- [ ] Preview expected output dimensions and estimate disk requirements.
- [ ] Check available disk space and report actionable failures.
- [ ] Offer preservation of nested source paths.
- [ ] Validate manifest entries against files actually produced.

### Trainer-specific exports

- [ ] Choose the first integration based on the trainer actually used with this project.
- [ ] Add named export presets with compatible caption metadata and dataset configuration.
- [ ] For a Kohya integration, support the relevant subset, repeat, resolution, and bucket settings.
- [ ] For a Diffusers integration, produce a compatible image dataset and caption metadata layout.
- [ ] Record the supported trainer/configuration version and verify a sample export with that workflow.

Trainer export support does not imply implementing training execution.

### Dataset snapshots

- [ ] Add named dataset versions and export comparisons.
- [ ] Record source/output checksums and preparation settings.
- [ ] Include caption revisions in snapshots.
- [ ] Define whether a snapshot stores copies or references; make reproducibility limits explicit when source files can change.
- [ ] Support reproducing the dataset used for an earlier training run.

## Phase 5 — Optional AI captioning

- [ ] Introduce a provider interface for local models and optional API services.
- [ ] Add configurable caption prompts and missing-only generation.
- [ ] Keep generated suggestions separate from accepted captions until reviewed.
- [ ] Provide accept/edit/reject actions in a review queue.
- [ ] Support resumable batches, cancellation, and per-item failures.
- [ ] Record provider/model and prompt settings used for generated suggestions.
- [ ] Preserve existing captions unless the user explicitly chooses to replace them.

Specific providers and models remain undecided. Implement this after draft preservation, conflict handling, and caption history are reliable.

## Engineering improvements across phases

| Area | Current observation | Planned improvement |
|---|---|---|
| Scanning | Every scan decodes and hashes images again; thumbnail creation is the main cached step | Reuse unchanged metadata/hashes and process changed captions independently |
| Validation | Validation runs synchronously during state refresh and caption-save completion | Move expensive checks off the UI thread and invalidate only relevant results |
| Database writes | Saving one caption replaces the whole project's item index | Add targeted item updates and transactional batch updates |
| Project counts | Counts load and deserialize item records | Use direct database count queries |
| UI organization | `ui/app.py` exceeds 2,000 lines | Separate workspace, caption editor, quality, export, and application coordination modules |
| CLI services | Numbered trash and resize now share desktop services | Share operation services while preserving documented compatibility contracts |
| Benchmarks | No automated large-dataset baseline was established in the review | Measure initial scan, unchanged rescan, caption-save latency, UI responsiveness, and memory on representative datasets |
| Packaging | Windows installers, versioned assets and automated installation and upgrade checks exist | Verify the first hosted build and consider code signing |
| Documentation | README.md covers setup, first use, backup, recovery and troubleshooting | Keep the user guide and development reference aligned with the application |

- [ ] Implement incremental scanning and targeted persistence.
- [ ] Move expensive validation to background work with revision-aware results.
- [ ] Refactor the UI incrementally while preserving behavior.
- [ ] Add repeatable benchmarks, including a representative 10,000-image workspace; record hardware and dataset characteristics rather than assuming a performance target has been met.
- [x] Add automated regression checks and packaging verification.
- [x] Add the user README and maintain `developmentInfo.md` as implementation progresses.

## Validation and completion rules

- Add regression tests for R1–R6 before considering those fixes complete.
- Test interrupted operations, external edits, overlapping tasks, filename collisions, and partial failures using temporary datasets.
- Verify source images and captions remain intact when operations fail or are cancelled.
- Test UI transitions as well as service functions; service tests alone did not expose the draft and workspace-isolation issues.
- Run the existing suite and relevant new tests for each implementation phase.
- Benchmark performance changes against recorded baselines.
- Mark a plan item complete only after implementation and relevant verification; note material limitations.
- Update `developmentInfo.md` alongside code changes so proposed features are not described as already implemented.

## Architectural constraints

- Preserve the local-first Python/PySide6 architecture and authoritative dataset files.
- Keep non-destructive defaults, explicit conflict handling, and reviewable file operations.
- Do not introduce access-control logic, role checks, permission checks, or access wrappers.
- The supplied React/Next.js `ui-tag` convention does not apply to current Qt widgets. If React/Next.js UI is introduced later, follow the hierarchical tagging instructions for those components.
- Cloud sync, accounts, telemetry, and training execution are outside this improvement roadmap unless separately requested.

## References

- Current implementation and architecture: `developmentInfo.md`.
- Documentation maintenance requirements: `pageRules.md`.
- [Kohya dataset configuration](https://github.com/kohya-ss/sd-scripts/blob/main/docs/config_README-en.md): configuration reference for subsets, repeats, resolutions, and bucketing.
- [Diffusers DreamBooth training documentation](https://github.com/huggingface/diffusers/blob/main/examples/dreambooth/README.md): image dataset and caption-column workflow reference.

External references were consulted during the 2026-09-28 review. Verify the selected trainer's requirements again when implementing its export preset.
