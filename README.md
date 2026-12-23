<p align="center">
  <img src="assets/logo.svg" alt="remux.blood" width="840">
</p>

<p align="center">
  <b>Blood transfusions for video files.</b><br>
  Reads, writes and converts MKV, WebM, MP4 and MOV in pure
  <a href="https://github.com/anomalyco/blood">Blood</a>. Nothing is decoded, no quality is lost,
  and the patient usually survives.
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#use">Use</a> ·
  <a href="#codecs">Codecs</a> ·
  <a href="#limits">Limits</a> ·
  <a href="#tests">Tests</a>
</p>

---

A video file is a bag. Inside are the video, the sound and the subtitles, already compressed. Often
the contents are fine and only the bag is wrong: a browser will not take an MKV, but it will happily
take the same video from an MP4. So this library moves the blood to another bag and leaves every cell
as it was.

- 🩸 **Demux (draw blood):** Matroska, WebM, MP4 and MOV, fragmented or not, through one interface.
  You get tracks, packets and seeking, and from Matroska also chapters, tags and attachments.
- 💉 **Mux (inject):** packets from any source into fragmented MP4.
- 🏥 **Remux (transfuse):** a whole file into fragmented MP4 segments, any of which can be made on its
  own, with an HLS playlist if you want one.

It is 100% pure Blood: no FFI, and no dependencies outside `std`. We tested for foreign bodies.

> [!WARNING]
> **Pre-alpha.** Blood itself is pre-alpha, and this package was written for Blood 0.0.20. Names may
> still change. Living on the bleeding edge involves some bleeding.

## Install

Add it to the `deps` of your `package.blood`, with the full id of a commit, and run `blood pkg lock`:

```blood
Package {
    name: "app"
    entry: "app.main"
    deps: [
        Dep {
            name: "remux"
            source: .Git { url: "https://github.com/8bury/remux.blood", rev: "COMMIT", path: "remux" }
        }
        Dep {
            name: "remux.file"
            source: .Git { url: "https://github.com/8bury/remux.blood", rev: "COMMIT", path: "file" }
            caps: [.Fs]
        }
    ]
}
```

`remux` needs no capabilities: it cannot touch your disk or your network, so it has a clean blood
test. `remux.file` is a small optional package that reads files from disk.

## Use

A complete transfusion. This program lists the tracks of a file, then writes it as one fragmented MP4 file:

```blood
namespace app

priv fn convert(path: str) needs { std.sys.Fs, std.sys.Stdio } fails { std.sys.IoError, remux.Error } {
    provide { remux.file.OnDisk(path) } {
        let media = remux.open()?
        for t in media.tracks { std.sys.Stdio.write_out("${t.index}: ${t.codec_id} ${t.language}\n")? }

        let remuxer = remux.Remuxer.new(move media, remux.RemuxOptions { target_duration: 6.0 })?
        let bytes = remuxer.init()
        for i in 0..remuxer.segments().len() { bytes.push_bytes(remuxer.segment(i)?) }
        std.sys.Fs.write("output.mp4", bytes)?
    }
}

pub fn main() -> u8 {
    provide { std.sys.Host } {
        try {
            convert("input.mkv")?
            0
        } catch {
            std.sys.IoError { path, kind } => {
                std.sys.Stdio.eprintln("$path: $kind")
                1
            }
            e => {
                std.sys.Stdio.eprintln(e.describe())
                1
            }
        }
    }
}
```

[`examples/main.blood`](examples/main.blood) does the conversion one segment at a time, so that long
files do not have to fit in memory:

```sh
blood run examples.main -- input.mkv output.mp4
```

### Where the bytes come from (finding a vein)

Everything that reads needs the service `remux.Source`, which has two functions: `size` and `read`.
`remux.file.OnDisk(path)` and `remux.Source.Memory(bytes)` are ready to use. Write your own layer to
read from anywhere else, such as HTTP range requests.

### Demuxing (drawing blood)

`remux.open()` returns a `Media` with the container, duration, tracks, chapters, tags and
attachments. Every track is listed, also when its codec is unknown.

```blood
let media = remux.open()?
let packets = media.packets()          // or media.packets_of([0, 2])
let _ = packets.seek(media, 0, 90_000)?      // the keyframe of track 0 at or before this time
while packets.next(media)? is .Some(packet) {
    // packet.track, .pts, .dts, .duration, .key, .data
}
```

Times are integers that count `Track.time_base`. Use `time_base.seconds(pts)` for seconds and
`time_base.convert(pts, other)` for another time base. Matroska does not store decode times, so
there `dts` is `.None`.

A wounded Matroska file does not bleed out: after damage, reading goes on at the next cluster.
`packets.truncated()` tells whether the file ended early or something was damaged.

### Muxing your own packets (bring your own blood)

```blood
let video = remux.MuxTrack {
    kind: .Video, codec: .H264, codec_private: avcc, timescale: 90_000, width: 1280, height: 720
}
let muxer = remux.Muxer.new([move video], 0.0)?
let init = muxer.init()
let first = muxer.fragment(1, packets)?      // [remux.Packet], times in 1/90000 s
```

- `codec_private` is what Matroska calls CodecPrivate: an `avcC`, `hvcC` or `av1C` record, an
  AudioSpecificConfig, an `OpusHead` and so on.
- H.264 and HEVC packets must have length prefixes, not Annex B start codes. AAC packets must be
  raw, without ADTS headers. The muxer does not check this.
- VP9, AC-3 and E-AC-3 from Matroska usually have no `codec_private`. `track.learn(first_packet.data)`
  works it out.
- With B-frames, either set `dts` on every packet, or set `reorder` and `lead`.

### Remuxing (the transfusion)

`RemuxOptions` chooses the tracks (at most one video track and any number of audio tracks) and how
long segments last. Segments start at keyframes. Without a choice of tracks you get the first video
track and all audio tracks that MP4 can hold. `Remuxer.mime` gives the string for
`MediaSource.isTypeSupported` and `addSourceBuffer`, and `Remuxer.codecs` the one for HLS playlists.
Whether a certain browser plays a codec is not checked. Browsers play only one audio track at a time,
so give them one:

```blood
let page = remuxer.init_of([0, 2])?          // the video and the second sound
let part = remuxer.segment_of(7, [0, 2])?    // the same times and segments as for [0, 1]
```

The segments are the same whatever tracks are taken, so a player can change its sound at any segment
without losing its place.

The output starts with the earliest track. If the picture comes much later than the sound, browsers
wait at the start: `start_at_video` begins with the first picture instead and drops the sound before it.

## Codecs

Check the blood type before you start:

| Codec | Read | Write to MP4 |
| --- | --- | --- |
| H.264, HEVC, AV1, VP9 | yes | yes |
| AAC, MP3, Opus, FLAC, AC-3, E-AC-3 | yes | yes |
| MPEG-4 Part 2, VP8, ALAC, other audio and video | yes | only when copied from MP4 or MOV |
| PCM | yes | no |
| Vorbis, DTS, TrueHD from Matroska | yes | no |
| SRT, ASS, WebVTT, `tx3g`, PGS, VobSub | yes | no |
| anything else | yes, as `Codec.Other` | no |

"Read" means you get the packets and the setup data. Nothing is ever decoded: this is a
blood bank, not a surgeon. A track that cannot be
written fails with a typed error when you select it, and only then.

## Limits

Even a bloodhound loses the trail sometimes. Not supported:

- decoding, encoding, encryption, networking, and writing MP4 that is not fragmented
- subtitles, chapters, tags and attachments in the output
- more than one video track in one `Remuxer` (use `Muxer` for that)
- Matroska tracks with encryption, or with bzlib or LZO compression (zlib and header stripping work)
- MP4 edit lists beyond the start of the first edit (`Track.edited` tells when there is more), and chapters and tags in MP4
- MP4 tracks that switch between several sample entries: they are read, but not remuxed
- E-AC-3 with dependent substreams (more than 5.1 channels) from Matroska to MP4
- HDR mastering metadata, WebVTT cue settings, and all but the default edition of chapters

Good to know:

- A Matroska file without an index or a duration is read once from start to end by `Remuxer.new`.
- Matroska tracks in a file should be interleaved to within 3 seconds. Packets of a segment that are
  stored later than that are left out.
- Audio in Matroska often has times rounded to milliseconds. The remuxer puts it back on exact times.

Files are strangers, and strangers get screened. A damaged or hostile file gives a typed error or ends early. These limits keep
memory from hemorrhaging, and going over one is an error or cuts the list short:

| | |
| --- | --- |
| tracks | 256 |
| one packet or block | 64 MiB |
| MP4 `moov`, or all `moof` boxes together | 128 MiB |
| MP4 samples | 8 million, and no more than the file has bytes |
| Matroska header section, index | 16 MiB, 32 MiB |
| Matroska index entries | 1 million |
| chapters, tags, attachments | 10,000 each |
| one attachment | 128 MiB |
| one segment | 512 MiB, or `RemuxOptions.max_segment_bytes` |

## Tests

We take blood work seriously.

```sh
blood test                  # unit tests (yes, that is really the command)
bash scripts/check.sh       # the full panel, also needs Python 3 and ffmpeg
```

`check.sh` makes 51 short synthetic clips with ffmpeg and compares the results with ffprobe and
ffmpeg:

- tracks, times, keyframes and packet hashes of every clip, and seeking in every track
- remuxes with several choices of tracks and segment lengths: the same packets at the same times, the
  same decoded pictures, the right duration, segments that play on their own, and the HLS playlist
- files with only some of the tracks, and files that start at the first picture
- thousands of randomly stabbed and cut off copies, with a time limit and a memory limit

`node scripts/browsers.mjs TOOL BROWSER FILE...` plays the segments of files in a headless Firefox or
Chromium through Media Source Extensions, last segment first. `TOOL` is `.cache/out/tools`, which
`check.sh` builds.

This was run on Linux x86-64 with Blood 0.0.20, Firefox and Chromium, and by hand with the eight
[Matroska test files](https://github.com/ietf-wg-cellar/matroska-test-files). It has not been tested on
other systems, in Safari, or with files from real cameras and disc rips.

## License

[MIT](LICENSE). Type O negative: it goes with almost anything. Donate freely.
