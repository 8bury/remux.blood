#!/usr/bin/env bash
# usage: scripts/clips.sh DIR
# Makes the synthetic clips the checks use. Needs ffmpeg with libx264, libx265, SVT-AV1, libvpx,
# libopus, libvorbis and libmp3lame. Clips that already exist are kept.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1"; cd "$1"
v=(-f lavfi -i "testsrc2=size=320x180:rate=24")
a=(-f lavfi -i "sine=frequency=440:sample_rate=48000")
b=(-f lavfi -i "sine=frequency=880:sample_rate=44100")
x=(-c:v libx264 -preset veryfast -threads 2 -pix_fmt yuv420p)
export SVT_LOG=1
jobs=0
make() {
    local out=$1; shift
    [ -s "$out" ] && return
    (ffmpeg -nostdin -hide_banner -loglevel error -y "$@" "part-$out" && mv "part-$out" "$out" || echo "could not make $out" >&2) &
    jobs=$((jobs + 1))
    if [ $((jobs % 4)) = 0 ]; then wait; fi
}

printf '1\n00:00:01,000 --> 00:00:02,500\nHello <i>there</i>\n\n2\n00:00:03,000 --> 00:00:04,000\nTwo\nlines: ação\n\n3\n00:00:06,200 --> 00:00:07,000\nLast\n' > captions.srt
printf ';FFMETADATA1\ntitle=A test film\nartist=Nobody\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=4000\ntitle=Opening\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=4000\nEND=8000\ntitle=Ending é\n' > chapters.txt
printf 'not really a font, but some bytes: \001\002\003\377' > font.ttf

# Matroska and WebM
make h264-aac.mkv "${v[@]}" "${a[@]}" -t 13 "${x[@]}" -bf 3 -g 48 -c:a aac
make h264-main.mkv "${v[@]}" "${b[@]}" -t 9 "${x[@]}" -profile:v main -g 30 -c:a aac -ac 2
make tracks.mkv "${v[@]}" "${a[@]}" "${b[@]}" "${a[@]}" -map 0:v -map 1:a -map 2:a -map 3:a -t 9 "${x[@]}" -g 48 -c:a:0 ac3 -c:a:1 aac -c:a:2 aac -metadata:s:a:1 language=por -metadata:s:a:1 "title=Português" -metadata:s:a:2 language=eng -disposition:a:0 0 -disposition:a:2 default
make hevc-opus.mkv "${v[@]}" "${a[@]}" -t 9 -c:v libx265 -preset ultrafast -x265-params log-level=error:pools=2 -g 48 -c:a libopus
make vp9-opus.mkv "${v[@]}" "${a[@]}" -t 6 -c:v libvpx-vp9 -deadline realtime -cpu-used 8 -b:v 300k -g 48 -c:a libopus
make av1-mp3.mkv "${v[@]}" "${b[@]}" -t 6 -c:v libsvtav1 -preset 12 -g 48 -c:a libmp3lame
make silent.mkv "${v[@]}" -t 9 "${x[@]}" -profile:v baseline -g 24
make ac3-only.mkv "${v[@]}" "${a[@]}" -t 5 "${x[@]}" -c:a ac3
make ten-bit.mkv "${v[@]}" -t 3 -c:v libx264 -preset veryfast -threads 2 -pix_fmt yuv420p10le
make mpeg4.mkv "${v[@]}" -t 3 -c:v mpeg4
make audio-only.mkv "${a[@]}" -t 11 -c:a aac
make live.mkv "${v[@]}" "${a[@]}" -t 13 "${x[@]}" -g 48 -c:a aac -f matroska -live 1
make late.mkv -itsoffset 2 "${v[@]}" "${a[@]}" -t 11 "${x[@]}" -bf 2 -g 48 -c:a aac
make late-audio.mkv "${v[@]}" -itsoffset 1.5 "${a[@]}" -t 9 "${x[@]}" -bf 2 -g 48 -c:a aac
make open-gop.mkv "${v[@]}" "${a[@]}" -t 9 "${x[@]}" -bf 3 -g 36 -x264-params open-gop=1:scenecut=0 -c:a libmp3lame
make vp8-vorbis.webm "${v[@]}" "${a[@]}" -t 5 -c:v libvpx -deadline realtime -cpu-used 8 -b:v 300k -g 48 -c:a libvorbis
make vp9-ten-bit.webm "${v[@]}" "${a[@]}" -t 5 -c:v libvpx-vp9 -deadline realtime -cpu-used 8 -b:v 300k -g 48 -pix_fmt yuv420p10le -c:a libopus
make surround.mkv "${v[@]}" "${a[@]}" -t 6 "${x[@]}" -g 48 -af "pan=5.1|c0=c0|c1=c0|c2=c0|c3=c0|c4=c0|c5=c0" -c:a libopus
make eac3-flac.mkv "${v[@]}" "${a[@]}" "${b[@]}" -map 0 -map 1 -map 2 -t 7 "${x[@]}" -g 48 -c:a:0 eac3 -ac:a:0 2 -c:a:1 flac
make lossless.mkv "${a[@]}" "${b[@]}" "${a[@]}" "${b[@]}" "${b[@]}" -map 0 -map 1 -map 2 -map 3 -map 4 -t 5 -strict -2 -c:a:0 truehd -c:a:1 alac -c:a:2 dca -ac:a:2 2 -c:a:3 pcm_s16le -c:a:4 flac
make wide.mkv "${v[@]}" "${a[@]}" -t 4 -vf setsar=4/3 -color_primaries bt709 -color_trc bt709 -colorspace bt709 "${x[@]}" -g 24 -c:a aac
make rates.mkv -f lavfi -i "testsrc2=size=160x90:rate=30000/1001" -f lavfi -i "sine=sample_rate=22050" -t 8 "${x[@]}" -g 60 -c:a aac
make variable.mkv "${v[@]}" -t 8 -vf "select='not(mod(n,5))+lt(n,60)',setpts=N/(24*TB)+gt(N\,60)*(N-60)/(6*TB)" -fps_mode vfr "${x[@]}" -bf 2 -g 24
make all.mkv "${v[@]}" "${a[@]}" "${b[@]}" -i captions.srt -i chapters.txt -map 0:v -map 0:v -map 1:a -map 2:a -map 3:s -map 3:s -map 3:s -map_metadata 4 -map_chapters 4 -t 8 -c:v:0 libx264 -preset veryfast -threads 2 -pix_fmt yuv420p -g 48 -c:v:1 mpeg4 -s:v:1 160x90 -c:a:0 aac -c:a:1 libvorbis -c:s:0 srt -c:s:1 ass -c:s:2 webvtt -metadata:s:a:0 language=por -metadata:s:a:0 "title=Som é" -metadata:s:s:0 language=eng -disposition:s:0 forced -attach font.ttf -metadata:s:t:0 mimetype=font/ttf

# MP4 and MOV
make plain.mp4 "${v[@]}" "${a[@]}" -t 9 "${x[@]}" -bf 3 -g 48 -c:a aac
make fast.mp4 "${v[@]}" -t 9 "${x[@]}" -bf 0 -g 24 -movflags +faststart
make every.mp4 "${v[@]}" -t 3 "${x[@]}" -g 1
make late.mp4 -itsoffset 1.5 "${v[@]}" "${a[@]}" -t 7 "${x[@]}" -bf 2 -g 48 -c:a aac
make fragmented.mp4 "${v[@]}" -t 5 "${x[@]}" -movflags +frag_keyframe+empty_moov
make fragmented-av.mp4 "${v[@]}" "${a[@]}" -t 7 "${x[@]}" -bf 3 -g 48 -c:a aac -movflags +frag_keyframe+empty_moov+default_base_moof
make fragmented-old.mp4 "${v[@]}" "${a[@]}" -t 7 "${x[@]}" -bf 2 -g 48 -c:a aac -movflags +frag_keyframe+separate_moof+omit_tfhd_offset
make fragmented-delay.mp4 "${v[@]}" "${a[@]}" -t 7 "${x[@]}" -bf 2 -g 48 -c:a aac -movflags +frag_keyframe+delay_moov
make fragmented-half.mp4 "${v[@]}" "${a[@]}" -t 7 "${x[@]}" -bf 2 -g 48 -c:a aac -movflags +frag_keyframe
make cmaf.mp4 "${v[@]}" -t 6 "${x[@]}" -bf 2 -g 48 -movflags +cmaf+frag_keyframe+empty_moov+negative_cts_offsets
make hevc.mp4 "${v[@]}" "${a[@]}" -t 6 -c:v libx265 -preset ultrafast -x265-params log-level=error:pools=2 -g 48 -c:a ac3
make hvc1.mov "${v[@]}" "${a[@]}" -t 6 -c:v libx265 -preset ultrafast -x265-params log-level=error:pools=2 -tag:v hvc1 -g 48 -c:a aac
make av1-opus.mp4 "${v[@]}" "${a[@]}" -t 6 -c:v libsvtav1 -preset 12 -g 48 -c:a libopus
make vp9-flac.mp4 "${v[@]}" "${a[@]}" -t 5 -c:v libvpx-vp9 -deadline realtime -cpu-used 8 -b:v 300k -g 48 -c:a flac -strict -2
make sounds.mp4 "${v[@]}" "${a[@]}" "${b[@]}" "${a[@]}" -i captions.srt -map 0 -map 1 -map 2 -map 3 -map 4 -t 7 "${x[@]}" -g 48 -c:a:0 eac3 -c:a:1 libmp3lame -c:a:2 aac -c:s mov_text -metadata:s:a:0 language=por -metadata:s:a:2 language=eng -disposition:a:0 0 -disposition:a:2 default
make alac.m4a "${b[@]}" -t 6 -c:a alac
make mpeg4.mp4 "${v[@]}" -t 4 -c:v mpeg4 -g 24
make pcm.mov "${v[@]}" "${a[@]}" -t 5 "${x[@]}" -bf 0 -g 48 -c:a pcm_s16le
make wide.mov "${v[@]}" "${b[@]}" -t 4 -vf setsar=4/3 -color_primaries bt709 -color_trc bt709 -colorspace bt709 "${x[@]}" -g 24 -c:a pcm_s24le
wait

# Matroska features ffmpeg does not write: lacing and compressed tracks
for kind in 1 2 3; do
    [ -s "lace-mp3-$kind.mkv" ] || python3 "$here/craft.py" lace av1-mp3.mkv "lace-mp3-$kind.mkv" "$kind" 4
    [ -s "lace-aac-$kind.mkv" ] || python3 "$here/craft.py" lace h264-main.mkv "lace-aac-$kind.mkv" "$kind" 8
done
[ -s zlib.mkv ] || python3 "$here/craft.py" zlib all.mkv zlib.mkv
[ -s stripped.mkv ] || python3 "$here/craft.py" strip ac3-only.mkv stripped.mkv
