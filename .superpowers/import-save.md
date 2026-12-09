# Import image / Save as (0.1.13 work, uncommitted)

2026-10-30 user request: add image import into a session and save-as, in both CLI and TUI; built-in TUI file picker must work on Windows.

## Scope

- `application/transfer_service.py`: `import_image` (stat cap, ArtifactStore validation, `artifact_links` role=output, source untouched) and `save_artifact_copy` (sha256 re-check, O_EXCL, no overwrite), `parent_of` root guard.
- CLI: `session import-image <session> <path>`, `asset save <artifact> <path>`; registry schemas, parser, container routing.
- TUI: `FilePickerScreen` (directories + image files, editable path, backspace up, Windows drive roots), `i` import, `S` save-as, Deps wrappers, keybar/help text.
- Docs: README en/zh rows and commands; bundled `imagen-assets` guide 1.3.0 -> 1.4.0.

## Verification

- tests/unit/test_import_and_save.py: 14 passed (import success/missing/unknown/non-image/oversize, save copy/no-overwrite/missing-parent/directory target, CLI statuses, parser, picker listing/save dismissal, parent root cases incl. PureWindowsPath, TUI actions headless).
- End-to-end isolated workspace: import -> session show artifact -> save copy identical bytes -> second save returns conflict exit 5; source bytes unchanged.
- Headless screenshots at 80x24 and 100x30 (/tmp/imagen-picker-*.svg/png) show the picker layout fits.
- ruff, mypy, check_contract_docs, generated docs check passed in the final tree (full suite rerun tracked separately).

## Known limits

- Imported images are link-owned session artifacts; `session export` does not include link-only artifacts (pre-existing behavior for local transforms too).
- Save-as never overwrites; users pick another name.
- The picker filters common raster extensions; the CLI accepts any image Pillow can read.

## Integration (2026-10-30)

- Commit a0e3457f39665538c06e049dff2d219663f5dcd2 on feat/import-save-picker, GPG-signed, no AI attribution; local full suite 1787 passed before commit.
- Remote CI run 40944480561: all nine jobs passed. Fast-forwarded main and pushed; HEAD, origin/main and GitHub API all a0e3457.
- uv tool reinstalled from the local merged source (non-editable) with tui/postprocess/ai-onnx and runtime constraints. Module bytes match the repo; PATH imagen 0.1.12; installed TUI help lists i/S; installed CLI import -> save -> conflict exit 5 verified in /tmp/imagen-installed-import-ZWMw; original bytes unchanged.
- Version remains 0.1.12; no release was made for this commit. .superpowers/ stays untracked.

## 0.1.13 release (2026-10-30)

- Release commit 372f6ad9b8e32411065e4ca92215cceeb09f531a (version files only, signed). Built wheel/sdist inspected; wheel install with extras passed import/save smoke; local release-tree CI passed 1786 tests, 3 skipped, 4 deselected (third skip is the optional real x2 weights).
- User declined waiting for release-branch CI (it was still queued). Merged to main, signed tag v0.1.13, GitHub Release and PyPI published; GitHub/PyPI hashes match the inspected files. Code identical to a0e3457, which passed nine CI jobs.
- Local uv reinstalled from PyPI 0.1.13 (receipt uses ==0.1.13, extras preserved); PATH import/save verified.
- Deleted eight merged remote branches and fourteen merged local branches. Kept unmerged docs/bilingual-readme-screenshots and fix/postprocess-plain-wording, plus worktree-agent-* branches attached to live worktrees.
