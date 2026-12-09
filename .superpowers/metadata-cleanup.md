# Metadata Cleanup

2026-10-30: user scoped the request to metadata only; visible watermark removal (LaMa) is not implemented.

## Implemented

- `media_ops.strip_metadata`: applies EXIF orientation, clears EXIF/XMP/text info, keeps ICC. The existing re-encode path writes only the ICC profile, so C2PA/JUMBF, IPTC, XMP and PNG text chunks are not copied.
- Catalog operator `strip_metadata` ("元数据提纯 (Metadata Cleanup)"), new utility category, single-step preset `元数据提纯`; CLI `--op strip_metadata` and `--preset 元数据提纯`, TUI transform page under 实用工具 / Utility.
- README (both variants) and DESIGN.md document the boundary; source artifact is untouched.

## Evidence

- RED first: 4 new tests failed on unknown operator/missing preset.
- `tests/unit/test_metadata_strip.py`: PNG tEXt/iTXt/eXIf/caBX markers removed with identical pixels; JPEG EXIF+XMP removed; EXIF orientation applied; preset/category listed.
- Full offline suite: 1820 passed, 2 skipped, 4 deselected.
- ruff and mypy clean.
- Isolated CLI e2e in /tmp: import 32x24 PNG with marker -> `transform --preset 元数据提纯` -> `asset save`; saved copy has no marker/caBX/EXIF, identical pixels; source artifact still contains the marker.

Not done: pixel-level invisible watermarks (SynthID etc.), visible watermark inpainting, automatic corner-mark detection.
