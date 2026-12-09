# TUI Input and Cleanup Flow

2026-10-30: user approved implementation of the discussed bounded TUI interaction repair and asked for TUI development conventions. No commit/push, release or local tool upgrade authorized for this new change.

## Implemented scope

- Workbench mouse entry points for Import, Save as and More. Under 140 columns, secondary image actions move into More; 110-column compact threshold for the sidebar is unchanged. More provides keyboard arrows/Tab and mouse buttons for existing actions, including cache, export, image deletion, commands, help, language and refresh; F10 opens it.
- ConfirmScreen uses actual focused buttons as its single state, defaults to No and supports arrows/Tab/Enter/Y/N/Esc; no duplicate Static choice.
- FormScreen, ChoiceForm, ParamEditScreen and model numeric inputs use Enter for next control instead of accidental whole-form submission. Ctrl+Enter and real submit buttons submit forms. Search and file dialogs retain explicit Enter navigation/selection semantics.
- Shared ChoiceForm initial focus skips hidden/disabled fields, including ProviderForm subclasses.
- CacheScreen replaces manual digest + typed purge with a single Yes/No over the displayed list; shared cache service still validates the captured digest transactionally. Empty/confirming states disable purge; No restores initiating focus; list drift refreshes and requires another confirmation; results and remaining failures stay on screen. CLI --plan/--yes unchanged.
- Delete/import/export/save callbacks freeze their original session/artifact, preventing background selection drift from changing the operation target.
- DESIGN.md now documents keyboard/mouse parity, responsive actions, focus, Enter contracts, one confirmation, frozen targets, cleanup feedback and async testing. English/Chinese README updated without changing headings, links, images or code fences.

## Evidence

- Initial interaction regressions: 7 expected failures for missing mouse actions, old purge flow and unintended Input Enter submission; 5 confirmation characterization tests passed.
- New form navigation regressions: 7 failed/3 passed before fix, 10 passed after.
- Additional RED/GREEN: parameter Enter submitted prematurely; original-session delete/save drift; menu arrow keys swallowed by scroll container; canceled cache confirmation returned focus to Refresh instead of Purge; model Input Enter did not advance.
- tests/unit/test_tui_interaction_flows.py: final 19 passed; tests/unit/test_tui_form_navigation.py: 10 passed.
- Initial full regression exposed 10 obsolete typed-purge/plain-Enter-submit tests; updated interaction events without dropping assertions. Later full suite: 1813 passed, 2 skipped, 4 deselected before final follow-up tests/focus changes. This is not final-tree proof.
- Final ruff/mypy and diff checks passed. Final three-version isolated locked CI running in /tmp/imagen-tui-interaction-ci-VJfm2xMP (*-final.log). Earlier matrix was deliberately stopped when a final model-input gap was found, so its partial results are not final evidence.
- Headless visual/geometry batches passed in English and zh-CN at 80x24, 100x30 and 140x40 for workbench, menu, cache, confirmation and form. Synthetic captures under /tmp/imagen-tui-interaction-visuals-AjAFJPJ4 (confirmation-pass is final visual pass). No live user data or credentials in captures; no real purge confirmed in visual checks.
- Destructive behavior tests run on actual temporary SQLite/artifact storage; test deletion failures inject only filesystem PermissionError. No real provider calls or weight downloads. No actual Windows terminal/manual interactive validation or remote CI yet.

Branch: fix/tui-input-and-cache-flow. Keep .superpowers/ and local tooling private.
