# Image export

Choose one source: `--file PATH` or `--artifact ARTIFACT_ID`. Prefer `--to FILE`. Its extension sets the format and must match any explicit `--format`. For images, `--file photo.png --format webp` creates `photo.imagen.webp` beside the input. Check installed encoders for PNG, JPEG, WebP, AVIF, BMP, TIFF, GIF, APNG, TGA, QOI, JP2, PPM, PCX, ICO and PDF. Limit ICO dimensions to 256 pixels each.

For an explicit library request, replace `--to` with `--store --session SESSION_ID --format FMT`. Use the existing current session ID. Check `data.stored`, `data.session` and `data.artifact.id`. Directory exports, PDF and QOI require `--to`.

## Fit a delivery limit

```bash
imagen image export --file photo.png --to web.jpg --width 1200 --quality 90 --max-bytes 200000 --background '#eeeeee' --agent
imagen image export --file logo.png --to icon.webp --lossless --width 512 --height 512 --fit pad --agent
```

For lossy JPEG, WebP or AVIF, `--quality` sets encoder quality (1 to 100, default 85), not a percentage of file size. Choose `--max-percent 40` for at most 40% of each input's bytes or `--max-bytes` for an absolute cap. Both lower quality only. Check `input_bytes`, `bytes` and `saved_percent`. If compression fails, ask whether to relax the limit or reduce dimensions. Use `--lossless` for WebP or `--png-compression` (0 to 9) for PNG instead of quality and size controls.

JPEG and BMP flatten transparency onto white by default. `--background '#RRGGBB'` flattens any output. Omit it for transparent PNG or WebP. GIF has binary transparency.

## Alpha and animation

```bash
imagen image export --file logo.png --alpha extract --to alpha.png --agent
imagen image export --file clip.gif --animated --to clip.webp --loop 0 --agent
imagen image export --file clip.gif --frame 0 --to first.png --agent
```

`--alpha extract` writes transparency as grayscale. `keep` preserves alpha, `invert` reverses it and `remove` sets all pixels opaque. Map `red`, `green`, `blue` or `luma` to alpha, or use `--alpha mask --alpha-mask mask.png` with a luminance mask matching the oriented input before resizing. `--opacity 50` halves the resulting alpha.

For animated GIF, WebP or APNG, choose all frames or one zero-based index. Only `--animated` accepts `--duration-ms` and `--loop` (0 repeats forever). Keep animations within 300 frames and 32 million total pixels for both input and output.

## Choose one sizing mode

* `--percent 50` halves each dimension. Use `--enlarge` for enlargement, such as `--percent 150 --enlarge`.
* `--max-edge 1600` only shrinks. Never combine it with `--enlarge`.
* Set `--width` or `--height` alone for proportional sizing. With both, `--fit contain` fits inside the box by default. `cover` crops centrally, `pad` adds margins and `stretch` can distort the image. Resampling defaults to `lanczos`.

## Recover a directory export

Use `--directory DIR --to OTHER_DIR --format FMT`. Keep the trees separate. `--recursive` mirrors subdirectories. Existing files and conflicting names such as `cat.png` and `cat.jpg` targeting `cat.webp` fail without overwriting. Inspect `data.succeeded`, `data.failed` and each failed item's `source`, `path` and `error`. Retry with `--file` and distinct new paths. For a single `conflict`, change `--to`.

## Video export

Use `video export` for one file or video artifact up to 1 GiB. The same source and destination choices apply, but local output always needs `--to`. Requires `ffmpeg` and `ffprobe` with `fd:` support and the selected encoders. In the TUI use **More → Export video / GIF**.

```bash
imagen schema video export --agent
imagen video export --file clip.mp4 --to preview.gif --start 0.25 --duration 1 --max-edge 480 --fps 10 --agent
imagen video export --file clip.mp4 --to small.webm --percent 50 --crf 32 --mute --agent
imagen video export --file clip.mp4 --to smooth.mp4 --temporal-denoise --deflicker --interpolate --fps 30 --agent
imagen video export --file clip.mp4 --store --session SESSION_ID --format mp4 --agent
imagen video export --artifact ARTIFACT_ID --to sample.gif --agent
```

Start and duration are seconds. Use `--percent`, `--max-edge` or a width/height box; output preserves proportions with even dimensions. MP4, M4V, MOV and MKV use H.264/AAC; WebM uses VP9/Opus. Lower CRF means higher quality (0–51). The first audio track is included if present unless muted. GIF has no audio or CRF and defaults to 12 fps. Check `ok`, `status`, `error`, `data.path`, dimensions and bytes; diagnose missing codecs locally rather than uploading the file.
