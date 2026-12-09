# 0.1.12 Release

User authorized release, push and local uv update on 2026-10-29. No AI co-author attribution; no paid provider requests, real model downloads or inference. Private tooling/evidence/credentials excluded from uploads.

- Release commit: 62078afe4d37fd81962de2e939ba88b4bc92bf89, signed; only pyproject.toml and uv.lock versions changed.
- Precommit locked Python 3.13 CI: 1772 passed, 3 skipped, 4 deselected; ruff/mypy/CLI JSON passed.
- Generated documentation checks passed.
- Remote CI run 40872018156: all nine Linux/macOS/Windows × Python 3.12/3.13/3.14 jobs succeeded for release SHA.
- Wheel TUI/CPU ONNX installation and local lifecycle/job/progress/artifact/original-byte smoke passed in /tmp. Python 3.12 base wheel and Python 3.14 sdist installs passed.
- Archive members inspected; no private paths or credential-shaped strings. Current Twine validation passed. Old Twine 6.2.0 rejected Metadata 2.5; no package changes made to accommodate the stale validator.
- wheel SHA256: 707190239b96889f0e794ec2c4fe81f523e46a0fdf76f6b70696b9d16bbad535
- sdist SHA256: 2248e0c1c536ddf37b625f0f4c8573a58ba03e53781f55c47d5cdac9ef51feb2
- Files and logs: /tmp/imagen-release-0.1.12-WmLOZHgC/.
- Main fast-forwarded; merged-tree locked CI passed 1772 tests, 3 skipped, 4 deselected, plus ruff/mypy/CLI JSON. Main and signed tag v0.1.12 pushed, all pointing to release SHA.
- Published bilingual GitHub Release with wheel, sdist and SHA256SUMS: https://github.com/NekoCCN/ImagenCli/releases/tag/v0.1.12.
- Published PyPI 0.1.12 using private token via environment only, never displayed: https://pypi.org/project/imagen-cli/0.1.12/. GitHub and PyPI hashes match inspected distributions.
- Initial uv install encountered stale simple-index lookup and left old installation intact. Live simple-index read confirmed both files; no-cache PyPI install succeeded. Receipt now uses registry specifier ==0.1.12 rather than local source, extras tui/postprocess/ai-onnx preserved, runtime versions unchanged.
- Installed dependency check and actual installed-interpreter lifecycle/CLI smoke passed in /tmp/imagen-lifecycle-installed-e3c5vkxi. PATH imagen --version reports 0.1.12. Main local/origin/GitHub API and peeled release tag all match 62078afe4d37fd81962de2e939ba88b4bc92bf89; all referenced histories free of AI attribution. Only .superpowers/ remains untracked. No paid calls, weight downloads or real inference; no private tooling uploaded.
- Newly triggered main/tag CI runs were not watched; verified release-branch nine-job CI is for the identical release SHA.
