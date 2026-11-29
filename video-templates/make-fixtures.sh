#!/bin/sh
# Generate replaceable synthetic input. No copyrighted clip, music, or voice.
set -eu
cd "$(dirname "$0")"
mkdir -p fixtures
ffmpeg -hide_banner -loglevel error -y -f lavfi -i 'smptebars=size=960x540:rate=24' -f lavfi -i 'sine=frequency=440:sample_rate=48000' -t 3 -c:v libx264 -pix_fmt yuv420p -c:a aac fixtures/demo.mp4
