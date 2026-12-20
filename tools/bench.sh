#!/bin/sh
# usage: bench.sh label file filter
s=$(date +%s.%N)
ffmpeg -hide_banner -v error -nostats -hwaccel cuda -hwaccel_output_format cuda -ss 600 -t 60 -i "$2" -map 0:v:0 -map 0:a:0 -vf "$3" -c:v h264_nvenc -preset p4 -b:v 8M -c:a aac -ac 2 -f null - 2>&1 | head -4
e=$(date +%s.%N); python3 -c "print('$1: %.1fx realtime'%(60/($e-$s)))"
