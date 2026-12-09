# Model Download Test Synchronization

User asked to fix CI after the 0.1.13 release, then explicitly requested commit, push and a new CI run. Scope: tests/smoke/test_tui.py only; no merge or new release requested for this repair.

## Failure and root cause

- GitHub main run 40946936628 (372f6ad) failed Windows/Python 3.12 only, in test_local_model_chooser_offers_to_download_a_missing_model: expected 已下载, got 未下载. Same SHA tag/release branch runs passed.
- Screen.dismiss schedules the confirmation result callback. WorkerManager.wait_for_complete captures only current workers. Original test called wait without awaiting dismissal/processing callbacks; an instrumented local run showed an empty worker snapshot at that point.
- Deterministic probe /tmp/imagen-model-download-sync-probe.py holds the download thread until its registered worker is awaited. Original order fails because no model-download worker exists at wait time; corrected order passes. Five repeated controlled slow-download runs passed.
- Minimal change: await confirmation dismissal, drain pending messages with pilot.pause before worker wait; also await run confirmation dismissal. No sleeps, skips, suppression, product/CI configuration changes.
- Searched test worker-wait call sites: the existing foreground model test already follows this correct ordering.

## Verification

- Full TUI smoke and model page suite: 90 passed.
- ruff, mypy (119 source files), generated docs and contract docs checks passed.
- Three isolated locked Python 3.12/3.13/3.14 CI-equivalent checks all passed: each 1786 passed, 3 skipped, 4 deselected, plus ruff/mypy/help+schema JSON. Durations 184.52s / 179.52s / 196.16s. Skips: explicitly authorized provider test, Windows ACL APIs on Linux, missing optional onnxruntime in isolated environments. Results in /tmp/imagen-ci-download-sync-JlMKf4Tq/.
- Commit 30a842225c189cb071be2f9c885f1425c6f16bf6 on fix/model-download-test-sync, signed and free of AI attribution, contains only tests/smoke/test_tui.py (3 insertions, 2 deletions). Pushed the branch on user request; CI run 41050932962 completed successfully: all nine Linux/macOS/Windows × Python 3.12/3.13/3.14 jobs passed, including the originally failing Windows 3.12 case. User subsequently requested merge: main fast-forwarded and merged-tree full suite passed 1787 tests, 2 skipped, 4 deselected (156.56s), plus ruff/mypy/CLI JSON. Pushed main and verified HEAD/origin/main/GitHub API all match 30a8422. Release tag and local installed package unchanged. No real provider calls, model downloads or inference.
