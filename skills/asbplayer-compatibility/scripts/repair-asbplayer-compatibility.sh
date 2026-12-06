#!/usr/bin/env bash
#
# repair-asbplayer-compatibility.sh
#
# Sequential, resource-gentle batch re-encode to ASBPlayer-playable MP4.
#
#   Container MP4 | H.264 Constrained Baseline | level 3.0 | yuv420p | avc1
#   audio AAC LC 160k | subtitles mov_text | -movflags +faststart
#   no chapter track, no attachments, no stray data streams
#
# Per-file guarantees:
#   * one file at a time, FOREGROUND, `nice`, thread-capped, `-nostdin`
#   * encode to `<out>.partial.<pid>`, `mv` to final ONLY after validation
#   * skip if a complete, well-formed output already exists
#   * validate: exit 0 + duration match + profile/level/pixfmt/tag + full decode
#   * report FAIL per file; continue; exit non-zero if ANY file failed
#
# Usage:
#   repair-asbplayer-compatibility.sh <src_dir> [out_dir]
#
# Env knobs:
#   ENCODER=libx264|h264_nvenc   (default libx264; nvenc if available)
#   NICE=15            NVENC_PRESET=p5   CQ=22        (nvenc)
#   X264_PRESET=veryfast CRF=22                        (libx264)
#   THREADS=3          TOLERANCE=1.5
#
set -uo pipefail          # NOT set -e: collect per-file failures, then fail at end
shopt -s nullglob

# ---------- args / paths ------------------------------------------------------

SRC_DIR=${1:?"usage: repair-asbplayer-compatibility.sh <src_dir> [out_dir]"}
OUT_DIR=${2:-"$SRC_DIR/ASBPlayer Fixed"}

SRC_DIR=${SRC_DIR%/}
OUT_DIR=${OUT_DIR%/}
mkdir -p -- "$OUT_DIR"

# ---------- tunables ----------------------------------------------------------

ENCODER=${ENCODER:-libx264}
NICE=${NICE:-15}
THREADS=${THREADS:-3}
TOLERANCE=${TOLERANCE:-1.5}
NVENC_PRESET=${NVENC_PRESET:-p5}
CQ=${CQ:-22}
X264_PRESET=${X264_PRESET:-veryfast}
CRF=${CRF:-22}

LOG=${LOG:-"$OUT_DIR/encode.log"}
ERR=${ERR:-"$OUT_DIR/encode.err"}
: >>"$LOG"
: >>"$ERR"

# ---------- preflight ---------------------------------------------------------

for tool in ffmpeg ffprobe awk nice; do
    command -v "$tool" >/dev/null 2>&1 || { printf 'required tool not found: %s\n' "$tool" >&2; exit 127; }
done

if [ "$ENCODER" = h264_nvenc ]; then
    ffmpeg -hide_banner -encoders 2>/dev/null | grep -q h264_nvenc \
        || { printf 'h264_nvenc not available; falling back to libx264\n' >&2; ENCODER=libx264; }
fi

# ---------- helpers -----------------------------------------------------------

# duration FILE -> seconds on stdout (empty if unreadable); uses container duration
duration() {
    ffprobe -v error -show_entries format=duration -of csv=p=0 -- "$1" 2>/dev/null
}

# prop FILE STREAM_SELECTOR KEY
prop() {
    ffprobe -v error -select_streams "$2" -show_entries "stream=$3" -of csv=p=0 -- "$1" 2>/dev/null
}

# complete_match OUT SRC TOL -> 0 if OUT non-empty, readable, duration within TOL of SRC
complete_match() {
    local out=$1 src=$2 tol=${3:-1.5} o s
    [ -s "$out" ] || return 1
    o=$(duration "$out"); s=$(duration "$src")
    [ -n "$o" ] && [ -n "$s" ] || return 1
    awk -v a="$s" -v b="$o" -v t="$tol" 'BEGIN{ d=a-b; if(d<0) d=-d; exit (d<=t)?0:1 }'
}

# wellformed FILE -> 0 if Constrained Baseline 3.0 yuv420p avc1 h264, audio aac, no stray data tracks
wellformed() {
    local f=$1
    [ "$(prop "$f" v:0 codec_name)"        = "h264" ]                 || return 1
    [ "$(prop "$f" v:0 profile)"           = "Constrained Baseline" ] || return 1
    [ "$(prop "$f" v:0 level)"             = "30" ]                   || return 1
    [ "$(prop "$f" v:0 pix_fmt)"           = "yuv420p" ]              || return 1
    [ "$(prop "$f" v:0 codec_tag_string)"  = "avc1" ]                 || return 1
    [ "$(prop "$f" a:0 codec_name)"        = "aac" ]                  || return 1
    # no data/attachment streams
    ! ffprobe -v error -show_entries stream=codec_type -of csv=p=0 -- "$f" 2>/dev/null \
        | grep -qE '(^|,)(data|attachment)(,|$)'
}

# full_decode FILE -> 0 if full video+audio decode with no errors
full_decode() {
    ffmpeg -nostdin -v error -xerror -i "$1" -map 0:v:0 -map 0:a:0 -f null - 2>>"$ERR"
}

# ---------- per-file encode ---------------------------------------------------

encode_one() {
    local in=$1
    local base=${in##*/}
    local stem=${base%.*}
    local out="$OUT_DIR/$stem ASBPlayer Fixed.mp4"
    local tmp="$out.$$.partial.mp4"

    # skip if a complete, well-formed output already exists
    if complete_match "$out" "$in" "$TOLERANCE" && wellformed "$out"; then
        printf 'SKIP  %s\n' "$out" | tee -a "$LOG"
        return 0
    fi

    local -a vargs
    if [ "$ENCODER" = h264_nvenc ]; then
        vargs=( -c:v h264_nvenc -preset "$NVENC_PRESET" -rc vbr -cq "$CQ" -b:v 0 -threads "$THREADS" )
    else
        vargs=( -c:v libx264 -preset "$X264_PRESET" -crf "$CRF" -threads "$THREADS" )
    fi

    nice -n "$NICE" ffmpeg -nostdin -y -i "$in" \
        -map 0:v:0 -map 0:a:0 -map '0:s?' -map_chapters -1 \
        "${vargs[@]}" \
        -profile:v baseline -level:v 3.0 -pix_fmt yuv420p \
        -c:a aac -b:a 160k -ar 48000 -ac 2 \
        -c:s mov_text \
        -movflags +faststart \
        -f mp4 \
        "$tmp" >>"$ERR" 2>&1 || { printf 'FAIL  encode   %s\n' "$in" | tee -a "$LOG"; rm -f "$tmp"; return 1; }

    if ! complete_match "$tmp" "$in" "$TOLERANCE"; then
        printf 'FAIL  duration %s\n' "$in" | tee -a "$LOG"; rm -f "$tmp"; return 1
    fi
    if ! wellformed "$tmp"; then
        printf 'FAIL  profile  %s\n' "$in" | tee -a "$LOG"; rm -f "$tmp"; return 1
    fi
    if ! full_decode "$tmp"; then
        printf 'FAIL  decode   %s\n' "$in" | tee -a "$LOG"; rm -f "$tmp"; return 1
    fi

    mv -f "$tmp" "$out"
    printf 'OK    %s\n' "$out" | tee -a "$LOG"
    return 0
}

# ---------- main --------------------------------------------------------------

inputs=(
    "$SRC_DIR"/*.mkv  "$SRC_DIR"/*.webm "$SRC_DIR"/*.avi
    "$SRC_DIR"/*.mov  "$SRC_DIR"/*.m4v  "$SRC_DIR"/*.mp4
    "$SRC_DIR"/*.MKV  "$SRC_DIR"/*.WEBM "$SRC_DIR"/*.AVI
    "$SRC_DIR"/*.MOV  "$SRC_DIR"/*.M4V  "$SRC_DIR"/*.MP4
)

failures=0
processed=0

for in in "${inputs[@]}"; do
    [ -e "$in" ] || continue
    case "$in" in *.partial.*|*"ASBPlayer Fixed"*) continue;; esac
    processed=$((processed + 1))
    encode_one "$in" || failures=$((failures + 1))
done

printf '%s processed=%d failures=%d out=%s\n' '----' "$processed" "$failures" "$OUT_DIR" | tee -a "$LOG"
[ "$failures" -eq 0 ]
