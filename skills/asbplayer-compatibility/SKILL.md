---
name: asbplayer-compatibility
description: Repair or produce video files so they play reliably in ASBPlayer (and other strict H.264 players). Use when a video is "not playing", "won't open", "has no subtitles", or plays wrong in ASBPlayer, when converting MKV/WebM/AVI to ASBPlayer-playable MP4, when hardening a batch of videos for a low-end Android device, or when an encoded output is silently truncated, has no subtitle track, wrong H.264 profile, or no faststart. Covers the Constrained Baseline 3.0 + AAC + mov_text + faststart invariants, CPU libx264 and GPU NVENC variants, gentle resource use (nice, sequential, capped threads, atomic output), duration/profile/decode verification, and safe batching. Known-good ffmpeg reference included.
---

# ASBPlayer compatibility

Turn arbitrary video into an MP4 that a strict player on a low-end device will open, play fully, and show timed-text subtitles on. The bar is **verified output**, not a command that exited quietly.

ASBPlayer is ground truth, but **no public spec guarantees a given file**. Treat the invariants below as "safe superset", and confirm on-device. A known-good command you have run once is better evidence than any invariant list.

## What "playable" means (the invariant set)

Hold all of these. Each has a reason.

| Invariant | Value | Why |
|---|---|---|
| Container | **MP4** (`.mp4`), not MKV/WebM/AVI | ASBPlayer/Android read MP4 reliably |
| Video codec | **H.264** | universal hardware decode |
| Video profile | **Constrained Baseline** | widest decoder support; no B-frames/CABAC requirement. `profile` in ffprobe says `Constrained Baseline`, even when you passed `-profile:v baseline`. Console text saying `Baseline` is not proof — verify with ffprobe. |
| Video level | **3.0** (`level=30`) | 640x480 @29.97 fits; conservative for old devices. Level must fit actual resolution/fps. |
| Pixel format | **yuv420p** | 8-bit 4:2:0; anything else is rejected by many Android decoders |
| Video tag | **avc1** | correct MP4 codec tag |
| Audio | **AAC LC** (`mp4a`, stereo, 48 kHz, ~160k) | universal; `-map 0:a:0` |
| Subtitles | **mov_text** timed-text tracks (`tx3g`), **not burned in**, `-map '0:s?'` | selectable subtitles; optional `?` so sources without subs don't fail |
| Faststart | `-movflags +faststart` | `moov` atom moved to front; starts streaming without full download; runs a second pass, so the file must be fully written first |
| No stray tracks | `-map_chapters -1`, map only `v`/`a`/`s`, **do not** copy `attachment` | an MP4 source with **chapters** makes ffmpeg emit an extra `text`/`bin_data` data track; MKV `ttf` attachments must not leak in |
| Streaming-safe write | encode to `out.partial`, then atomic `mv` to final name on success | a killed encode leaves a short file that still `ffprobe`s; final name must only ever point at a complete file |

### Subtitle caveats (honest limits)

- Converting `.ass`/`.ssa` -> `mov_text` **strips all styling** (fonts, colors, `\a6`, `\N`, `<font...>`, karaoke). This is normally fine — ASBPlayer renders subtitles itself. It is not a "perfect" subtitle port.
- Converting `.srt` -> `mov_text` keeps text and timing, drops most markup.
- A `.ass` file sitting **beside** the video is not inside the container; `-map 0:s` won't see it. `-i file.ass` to add it.
- `mov_text` cannot carry attachments (fonts). If styled ASS rendering is required, that's outside "ASBPlayer-playable MP4" — keep a separate `.ass`.
- Source may have **multiple audio** and **multiple subtitle** streams. `-map 0:a:0` = first audio; `-map '0:s?'` = **all** subtitle streams -> multiple `mov_text` tracks. Choose tracks deliberately for non-trivial sources.
- A source with **no subtitle** stream is fine; `0:s?` is optional. Don't treat absence as failure.

## Resource discipline — do not burn the machine

Non-negotiable, especially for batches. The user asked for "don't burn my pc"; honor it by default.

- **Check capacity first.** `nproc`, `free -h`. Swap already full / memory nearly exhausted is why a previous run died.
- **`nice -n 15`** (or `-n 19`) so encoding yields to everything else.
- **One file at a time. Sequential. FOREGROUND.** Not `&`, not `xargs -P`, not `parallel`, not backgrounded shell jobs. A process killed at session/turn end leaves a truncated output. If output must be detached, `setsid nohup ... &` **and poll for completion and non-zero exit before reading any output**; still prefer foreground.
- **Cap threads.** `-threads 3` (libx264 + NVENC). At small resolutions extra threads add memory buffering and CPU for no speed. NVENC offloads to GPU; the decode side is still CPU.
- **`-nostdin`.** Otherwise ffmpeg can consume the loop's stdin.
- **Atomic output.** `out.partial.<pid>` then `mv`. Remove partial on any failure.
- **Skip already-complete.** Re-runnable; don't redo finished files.
- **Nothing still writing.** Confirm no `ffmpeg` process is running before reading results.
- **Small resolution = small work.** Downscale only if it doesn't break compatibility; don't upscale.

### GPU (NVENC) vs CPU (libx264)

Use **GPU NVENC** when an NVIDIA driver + GPU exist and CPU gentleness matters. It is ~5-10x faster and near-zero CPU.

- Flag differences. NVENC uses `-preset p1..p7`, **not** `veryfast`. Quality is `-rc vbr -cq N -b:v 0`, **not `-crf`** (`-crf` is ignored on NVENC). 
- `-c:v h264_nvenc`, `-profile:v baseline`, `-level:v 3.0`, `-pix_fmt yuv420p`.
- `B-frames are not supported by H.264 Baseline profile, disabling` is **harmless**; output is still Constrained Baseline.
- NVENC at same `cq` is **more generous with bitrate** than `libx264 -crf`; outputs are larger. That's fine for compatibility; adjust `cq` if size matters.
- Fallback to `libx264` if no NVENC. Output invariants are identical; NVENC is not a compatibility risk once `profile`/`level`/`pix_fmt` are verified.

## Known-good command

### CPU (libx264) — exactly the verified pattern

```bash
nice -n 15 ffmpeg -nostdin -y -i INPUT \
  -map 0:v:0 -map 0:a:0 -map '0:s?' -map_chapters -1 \
  -c:v libx264 -preset veryfast -crf 22 \
  -profile:v baseline -level:v 3.0 -pix_fmt yuv420p \
  -c:a aac -b:a 160k -ar 48000 -ac 2 \
  -c:s mov_text \
  -movflags +faststart \
  OUTPUT.mp4
```

### GPU (NVENC)

```bash
nice -n 15 ffmpeg -nostdin -y -i INPUT \
  -map 0:v:0 -map 0:a:0 -map '0:s?' -map_chapters -1 \
  -c:v h264_nvenc -preset p5 -rc vbr -cq 22 -b:v 0 -threads 3 \
  -profile:v baseline -level:v 3.0 -pix_fmt yuv420p \
  -c:a aac -b:a 160k -ar 48000 -ac 2 \
  -c:s mov_text \
  -movflags +faststart \
  OUTPUT.mp4
```

`-ar 48000 -ac 2` is optional; sources are usually already 48k stereo. Add `-nostats` and `-loglevel error` to reduce noise; capture stderr to a log rather than piping through `tail` (see gotcha).

## Procedure

1. **Inspect the source.** Don't assume. 
   ```bash
   ffprobe -v error -show_entries stream=index,codec_type,codec_name,profile,level,pix_fmt,width,height,r_frame_rate,codec_tag_string:stream_tags=language -of default=nw=1 INPUT
   ffprobe -v error -show_entries format=duration,format_name -of default=nw=1 INPUT
   ffprobe -v error -show_chapters -of json INPUT            # chapters -> extra text track in mp4 unless -map_chapters -1
   ```
   Record: container, video codec + current profile, resolution, fps, pix_fmt, **count of audio streams**, **count of subtitle streams** and their codecs, attachments, chapters, duration. 
   **Completion:** source shape is known; you know whether remux is viable and which tracks to map.

2. **Choose remux vs re-encode.** 
   - If source is already MP4 + Constrained Baseline 3.0 + yuv420p + avc1 + AAC LC + (mov_text subs or no subs) + no stray tracks, **stream-copy video/audio** (`-c:v copy -c:a copy`) and convert subs only (`-c:s mov_text`); add `-movflags +faststart`, `-map_chapters -1`. Video re-encode is unnecessary. **Still verify output.**
   - Otherwise **re-encode** with the known-good command. Re-encoding a known-good source is harmless; under-verifying is not.
   - **Completion:** method chosen; invariants will hold.

3. **Pick encoder.** NVENC if available and CPU-gentleness matters; else libx264. (`command -v`, `nvidia-smi`, `ffmpeg -hide_banner -encoders | grep nvenc`.) **Completion:** flag set chosen; no `-crf` on NVENC, no `-cq`-as-`-crf` confusion.

4. **Apply resource discipline.** `nice`, one-at-a-time, sequential, foreground, `-threads`, `-nostdin`, atomic `.partial` + `mv`, `set -o pipefail`. **Completion:** no background/parallel; nothing orphaned.

5. **Verify — this is the actual definition of done.** Do not claim success from a quiet exit. (see checklist). **Completion:** every check green; anything you couldn't check is stated.

## Verification checklist (concrete; run, don't assume)

```bash
OUT=output.mp4
ffprobe -v error -select_streams v:0 \
  -show_entries stream=codec_name,profile,level,pix_fmt,codec_tag_string,width,height,r_frame_rate \
  -of default=nw=1 "$OUT"
# expect: codec_name=h264 profile=Constrained Baseline level=30 pix_fmt=yuv420p codec_tag_string=avc1

ffprobe -v error -select_streams s -show_entries stream=index,codec_name -of csv=p=0 "$OUT"
# expect: mov_text (tx3g) count matches source; 0 acceptable if source had none

ffprobe -v error -show_entries stream=codec_type -of csv=p=0 "$OUT" | sort -u
# expect only: video audio subtitle   (no `data`, no `attachment`, no `bin_data`/`text`)

SRC_DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 INPUT)
OUT_DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT")
# require |OUT_DUR - SRC_DUR| <= ~1-2s. (use format=duration, not per-stream; check muxing overhead)
awk -v a="$SRC_DUR" -v b="$OUT_DUR" 'BEGIN{d=a-b; if(d<0)d=-d; printf "delta=%.3fs\n", d; exit (d<=2)?0:1}'

ffmpeg -nostdin -v error -xerror -i "$OUT" -f null -        # full decode; require exit code 0
# or map streams: -map 0:v:0 -map 0:a:0 -map '0:s?' -f null -

ffmpeg -nostdin -v error -i "$OUT" -map 0:s:0 -c:s srt -f srt - | head   # subtitle sanity: real cues, sensible timing
```

`+faststart`: applied flag + verify `moov` precedes `mdat`. (No one-flag ffprobe check; re-run with `+faststart`, or inspect first bytes.) 

### GOTCHA: `cmd 2>&1 | tail && echo OK` always prints OK

`&&`/`||` test the **last command in the pipe** (`tail`), which exits 0. **Never** gate success on `... | tail && echo OK`. Use `set -o pipefail`, capture `${PIPESTATUS[0]}` (bash), or check the output artifact (exit code + duration + profile + full decode). This exact bug silently produced a "DECODE OK" on failed runs here.

## The core lesson: truncated output still looks like a file

A short mp4 exists, `ffprobe`s, has correct profile, and may even start playing. **"File exists" / "ffmpeg exited" / "it plays a bit" are not evidence.** The earlier failure mode: several encodes silently stopped partway; sizes/durations looked plausible. 

Required proof of completeness:
1. **Non-zero exit code** from ffmpeg (`set -o pipefail`, no `| tail` gate).
2. **Duration match**: output `format=duration` ≈ source within ~1-2s.
3. **Full decode** with `-xerror -v error ... -f null -` returns 0.
4. **Atomic rename**: write `.partial`, `mv` to final only after 1-3 pass.
5. **No orphaned process**: no `ffmpeg` still writing.
6. **Still-stream count**: no `killed`/`error` in stderr log; `frame=N Lsize=...` final line corresponds to full duration.

If a prior agent produced outputs, **re-verify every one** (profile + duration + full decode) before trusting it; don't assume "it was done".

## Batch: safe sequential re-encode

Use `scripts/repair-asbplayer-compatibility.sh`. It is sequential, `nice`, thread-capped, `nostdin`, atomic-output, per-file validated, skip-if-complete, exit-nonzero-on-any-failure, `pipefail`. Re-read this section's invariants; the script encodes them. Keep scratch/logs out of the source and output folders.

**Naming.** Precise, don't drop information. Output `<original-stem> ASBPlayer Fixed.mp4`, **preserve** source suffixes incl. `[HASH]`, `(remux)`, `_h264`, etc. Keep one canonical form; **avoid name collisions**; don't silently `mv` over an existing file (`mv -n`, check first). 
**Folder.** Write outputs to a separate `ASBPlayer Fixed/` subdirectory; don't re-ingest outputs. 
**Tidy is separate from encode.** Don't auto-delete. Move truncated/duplicate/dead attempts aside **reversibly** (e.g. `_superseded/`), verify the keeper, prefer `mv` over `rm`, and confirm before irreversible deletion. Keep it consistent.
**Shell quoting / zsh.** Quote every path. `[HASH]` and `(remux)` in filenames are **glob characters**: escape `\[`, `\(`, quote strings, set `nullglob`, `shopt -s nullglob`, avoid `ls` parsing. Unmatched glob in zsh errors (`no match`) — guard it.
**Dedupe by verification, not recency.** When two outputs claim the same episode, pick the keeper by the verification checklist, not "newest" or "largest"; the smaller verified-complete file can win. Don't rename/drop distinguishing suffixes when merging.

## Failure triage

| Symptom | Cause / fix |
|---|---|
| File exists but short / stops partway | killed/truncated encode; re-encode; **duration-match + full decode**; check swap + no orphan `ffmpeg`; atomic `.partial`+`mv`. (Original session's root cause.) |
| `profile` not `Constrained Baseline`, or `level` != 30 | re-encode; `-profile:v baseline -level:v 3.0`; on NVENC verify with ffprobe, console `Baseline` != `Constrained Baseline`. |
| `pix_fmt` not yuv420p | `-pix_fmt yuv420p`. |
| `codec_tag` not avc1 | re-encode to h264 mp4; not `hev1`/`hvc1`. |
| No subtitle track | source had none; `0:s?` optional, not a failure. If you expected subs, source didn't embed them; check sidecar `.ass`/`.srt` -> `-i`. |
| Extra `text` / `bin_data` / `data` track | `-map_chapters -1`; map only v/a/s; don't copy attachments. |
| No `mov_text` / subs rejected | `-c:s mov_text`, re-encode subs; `.ass` styling is lost; not burned-in. |
| No audio or wrong audio | `-map 0:a:0`, `-c:a aac -b:a 160k`; multi-audio source -> pick track. |
| `B-frames not supported by H.264 Baseline profile, disabling` | harmless NVENC; output still Constrained Baseline. |
| `-crf` has no effect on NVENC | use `-rc vbr -cq N -b:v 0`, `-preset pN`. |
| Success check prints OK on failure | `cmd | tail && echo OK` bug; `pipefail` + `${PIPESTATUS[0]}` + verify artifact. |
| Starts playing then breaks / won't seek | missing `+faststart`, or truncated; re-encode + verify. |
| `no match` / glob error (zsh) | quote; escape `\[`; `nullglob`. |
| MKV fonts/attachments | not needed; don't map `attachment`. |
| Frame rate / level mismatch | `-level 3.0` valid only if res+fps fit; check. |
| Out of memory / swap thrash / killed | `nice`, `-threads`, one-at-a-time, check `free -h`, not parallel. |

## Honesty in reporting

State what was **verified** vs **assumed**. You can verify container/profile/level/pixfmt/tag/audio/subs/duration/full-decode/no-stray-tracks/faststart from the artifact. You **cannot** verify on-device playback in ASBPlayer without the device; say so and ask the user to test. Do not claim "works in ASBPlayer" from ffprobe alone; claim "matches the known-good invariants and full-decodes". Do not invent ASBPlayer version requirements. Subtitle **styling loss** when converting ASS is real; say it. Source metadata you didn't inspect, say it.

## Reference

- `scripts/repair-asbplayer-compatibility.sh` — production sequential batch encoder implementing everything above. `shellcheck` recommended; not guaranteed installed — verify with `command -v shellcheck`, fall back to `bash -n`. POSIX shell is not assumed; `#!/usr/bin/env bash`.
- `ffmpeg`, `ffprobe` required. `nice`, `awk`, `stat` standard. `nvidia-smi` + NVENC optional. No Python; no network.
- Known-good ground truth: any command you have empirically confirmed opens in the target player. This skill generalizes the invariants; re-confirm with your own test file on the actual device.
