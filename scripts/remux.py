"""usage: remux.py TOOL FOLDER FILE...   remuxes each file in several ways and checks the result with ffprobe, ffmpeg and the library itself."""
import collections, functools, json, os, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

MUXABLE = {"H264", "Hevc", "Av1", "Vp9", "Aac", "Mp3", "Ac3", "Eac3", "Opus", "Flac"}


def call(*command):
    run = subprocess.run(command, capture_output=True, timeout=60)
    return run.returncode, run.stdout.decode(), run.stderr.decode()


def dump(tool, path):
    code, out, err = call(tool, "dump", path)
    if code:
        raise ValueError(f"dump: exit {code}: {err}")
    found = collections.defaultdict(list)
    for line in out.splitlines():
        row = json.loads(line)
        for key in ("container", "kind", "codec"):
            if key in row:
                row[key] = row[key].split(".")[-1]
        found[row.pop("what")].append(row)
    return found


def frames(path, *select):
    """The hashes of all decoded pictures or sound, and what ffmpeg complained about."""
    code, out, err = call("ffmpeg", "-nostdin", "-v", "error", "-copyts", "-i", path, *select, "-fps_mode", "passthrough", "-f", "framehash", "-hash", "md5", "-")
    rows = [line.split(",") for line in out.splitlines() if line and line[0] != "#"]
    return [row[-1].strip() for row in rows], f"exit {code} {err}" if code or err else ""


@functools.lru_cache(None)
def source_frames(path, track):
    return frames(path, "-map", f"0:{track}")


def muxable(source, track):
    if source["media"][0]["container"] == "Mp4":
        return track["codec"] != "Pcm" and track["kind"] in ("Video", "Audio")
    return track["codec"] in MUXABLE


def sample_counts(part):
    """How many packets of each track a segment has, from its `tfhd` and `trun` boxes."""
    counts = collections.Counter()

    def walk(at, end, track):
        while at < end:
            size, kind = int.from_bytes(part[at:at + 4], "big"), part[at + 4:at + 8]
            if kind in (b"moof", b"traf"):
                walk(at + 8, at + size, track)
            elif kind == b"tfhd":
                track = int.from_bytes(part[at + 12:at + 16], "big") - 1
            elif kind == b"trun":
                counts[track] += int.from_bytes(part[at + 12:at + 16], "big")
            at += size

    walk(0, len(part), None)
    return counts


def check(tool, folder, path, source, wanted, seconds):
    bad = []
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    code, out, err = call(tool, "remux", path, folder, ",".join(map(str, wanted)) or "-", str(seconds))
    if code:
        return [f"exit {code}: {err.strip()}"]
    told = json.loads(out)
    chosen = told["tracks"]
    if not wanted:
        good = [t["index"] for t in source["track"] if muxable(source, t)]
        videos = [i for i in good if source["track"][i]["kind"] == "Video"][:1]
        wanted = [i for i in good if source["track"][i]["kind"] == "Audio" or i in videos]
    if chosen != wanted:
        bad.append(f"tracks {chosen}, wanted {wanted}")
    names = [f"{folder}/segment-{i}.m4s" for i in range(told["segments"])]
    parts = [open(name, "rb").read() for name in names]
    init = open(f"{folder}/init.mp4", "rb").read()
    whole = f"{folder}/whole.mp4"
    open(whole, "wb").write(init + b"".join(parts))

    tracks = [source["track"][i] for i in chosen]
    videos = [t for t in tracks if t["kind"] == "Video"]
    guide = videos[0] if videos else tracks[0]
    packets = {t["index"]: [p for p in source["packet"] if p["track"] == t["index"]] for t in tracks}
    keys = [i for i, p in enumerate(packets[guide["index"]]) if p["key"]]
    packets[guide["index"]] = packets[guide["index"]][keys[0]:]

    code, out, err = call("ffprobe", "-v", "error", "-fflags", "+nofillin+noparse", "-show_packets", "-show_streams", "-show_format", "-show_data_hash", "sha256", "-of", "json", whole)
    if code or err:
        bad.append(f"ffprobe: exit {code} {err.strip()[:300]}")
    probed = json.loads(out)
    if len(probed["streams"]) != len(tracks):
        return bad + ["ffprobe finds another number of tracks"]
    offsets = []
    for number, t in enumerate(tracks):
        name = f"track {t['index']} ({t['codec']})"
        theirs = [p for p in probed["packets"] if p["stream_index"] == number]
        ours = packets[t["index"]]
        if [p["data_hash"].split(":")[1] for p in theirs] != [p["hash"] for p in ours]:
            bad.append(f"{name}: packets differ, {len(ours)} in the source and {len(theirs)} in the output")
            continue
        if t["kind"] == "Video" and ["K" in p["flags"] for p in theirs] != [p["key"] for p in ours]:
            bad.append(f"{name}: keyframes differ")
        base = Fraction(probed["streams"][number]["time_base"])
        own = Fraction(t["num"], t["den"])
        moved = [q["pts"] * own - p["pts"] * base for p, q in zip(theirs, ours)]
        # Sound is put on the exact grid of its packets, which the source had rounded.
        slack = 2 * own + 2 * base
        if max(moved) - min(moved) > slack:
            bad.append(f"{name}: presentation times drift by {float(max(moved) - min(moved)):.6f} s")
        offsets.append((moved[0], slack))
        decoded = [p["dts"] for p in theirs]
        if any(b <= a for a, b in zip(decoded, decoded[1:])):
            bad.append(f"{name}: decode times do not grow")
        if any(p["dts"] > p["pts"] for p in theirs):
            bad.append(f"{name}: shown before it is decoded")
        ends = [p["dts"] + p["duration"] for p in theirs]
        if t["kind"] == "Audio" and any(abs((b - a) * base) > 2 * own + base for a, b in zip(ends, decoded[1:])):
            bad.append(f"{name}: packets do not follow each other")
        if t["kind"] == "Video" and ours[0]["dts"] is None:
            # A picture that runs into the next segment makes Firefox drop pictures there.
            at = 0
            stop = None
            for i, part in enumerate(parts):
                count = sample_counts(part)[number]
                mine = theirs[at:at + count]
                at += count
                if not mine:
                    continue
                if stop is not None and min(p["pts"] for p in mine) < stop:
                    bad.append(f"{name}: segment {i} starts before the last picture ends")
                stop = max(p["pts"] + p["duration"] for p in mine)
    for a, slack in offsets[1:]:
        if abs(a - offsets[0][0]) > slack + offsets[0][1]:
            bad.append(f"tracks moved apart by {float(a - offsets[0][0]):.6f} s")

    length = max(max((p["pts"] - packets[t["index"]][0]["pts"]) * Fraction(t["num"], t["den"]) for p in packets[t["index"]]) for t in tracks)
    # ffprobe takes the room for B-frames off the end of a fragmented file.
    room = max(float(s.get("start_pts", 0) * Fraction(s["time_base"])) + s.get("has_b_frames", 0) * float(1 / Fraction(s["avg_frame_rate"])) for s in probed["streams"] if s["codec_type"] == "video" and s["avg_frame_rate"] != "0/0") if videos else 0
    if not -0.06 <= told["duration"] - float(probed["format"]["duration"]) <= 0.06 + room:
        bad.append(f"duration {told['duration']}, ffprobe says {probed['format']['duration']}")
    if told["duration"] < float(length) - 0.05:
        bad.append(f"duration {told['duration']} is less than the {float(length)} of the packets")

    again = dump(tool, whole)
    for number, t in enumerate(tracks):
        mine = [p for p in again["packet"] if p["track"] == number]
        theirs = [p for p in probed["packets"] if p["stream_index"] == number]
        # With negative composition offsets ffmpeg moves all presentation times by a constant.
        moved = theirs[0]["pts"] - mine[0]["pts"] if any(p["pts"] < p["dts"] for p in packets[tracks[number]["index"]] if p["dts"] is not None) else 0
        if [(p["pts"] + moved, p["dts"], p["hash"]) for p in mine] != [(p["pts"], p["dts"], p["data_hash"].split(":")[1]) for p in theirs]:
            bad.append(f"track {number} of the output: the library reads it otherwise than ffprobe")
        one = again["track"][number]
        for key in ("codec", "private", "language", "title", "width", "height", "rate", "channels"):
            if one[key] != t[key] and not (key in ("private", "title") and source["media"][0]["container"] == "Matroska" and not t[key]):
                bad.append(f"track {number} of the output: {key} was {t[key]!r}, is {one[key]!r}")

    for number, t in enumerate(tracks):
        before, trouble = source_frames(path, t["index"])
        after, wrong = frames(whole, "-map", f"0:{number}")
        if wrong and not trouble:
            bad.append(f"track {number}: decoding the output: {wrong.strip()[:300]}")
        if t["kind"] == "Video" and before != after:
            bad.append(f"track {number}: {len(before)} pictures in the source, {len(after)} in the output, or not the same ones")
        if t["kind"] == "Audio" and abs(len(before) - len(after)) > 2:
            bad.append(f"track {number}: {len(before)} blocks of sound in the source, {len(after)} in the output")
    # Any segment has to play right after the init segment.
    for i in {0, len(parts) // 2, len(parts) - 1}:
        one = f"{folder}/one.mp4"
        open(one, "wb").write(init + parts[i])
        code, out, err = call("ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "packet=flags", "-of", "csv=p=0", one)
        if videos and not out.startswith("K"):
            bad.append(f"segment {i} does not start with a keyframe")
        if source["media"][0]["format"] and "open" not in path:
            _, wrong = frames(one)
            if wrong:
                bad.append(f"segment {i} alone: {wrong.strip()[:300]}")
    code, out, err = call("ffprobe", "-v", "error", "-allowed_extensions", "ALL", "-extension_picky", "0", "-count_packets", "-show_entries", "stream=nb_read_packets", "-of", "json", f"{folder}/index.m3u8")
    counts = [int(s.get("nb_read_packets", 0)) for s in json.loads(out or "{}").get("streams", [])]
    if code or err or counts != [len(packets[t["index"]]) for t in tracks]:
        bad.append(f"playlist: exit {code}, packets {counts} {err.strip()[:300]}")
    if not bad:
        shutil.rmtree(folder)
    return bad


def plans(source):
    """The track choices and segment lengths to try."""
    good = [t for t in source["track"] if muxable(source, t)]
    sounds = [t["index"] for t in good if t["kind"] == "Audio"]
    videos = [t["index"] for t in good if t["kind"] == "Video"]
    if not good:
        return []
    out = [([], 4.0), ([], 0.0), ([], 1000.0)]
    if videos and sounds:
        out += [(videos[:1], 2.0), (sounds[:1], 3.0), (videos[-1:] + sounds[-1:], 1.0)]
    if len(sounds) > 1:
        out += [(sounds, 2.5), (sounds[::-1] + videos[:1], 2.0)]
    return out


def main():
    tool, folder, paths = sys.argv[1], sys.argv[2], sys.argv[3:]
    jobs = []
    refused = []
    for path in paths:
        source = dump(tool, path)
        ways = plans(source)
        if not ways:
            code, _, err = call(tool, "remux", path, folder, "-", "4")
            refused.append((path, code, err.strip()))
        jobs += [(path, source, *way) for way in ways]

    def attempt(job):
        number, (path, source, tracks, seconds) = job
        try:
            return path, tracks, seconds, check(tool, f"{folder}/{number}", path, source, tracks, seconds)
        except Exception as error:
            return path, tracks, seconds, [f"{type(error).__name__}: {error}"]

    failed = 0
    with ThreadPoolExecutor(4) as pool:
        for path, tracks, seconds, bad in pool.map(attempt, enumerate(jobs)):
            failed += bool(bad)
            for line in bad:
                print(path.split("/")[-1], tracks or "default", f"{seconds:g}s:", line)
    for path, code, err in refused:
        failed += code != 1
        print(f"{path.split('/')[-1]}: refused as expected: {err}" if code == 1 else f"{path}: exit {code}, not a typed error")
    print(f"remux: {len(jobs) + len(refused) - failed} of {len(jobs) + len(refused)} good, from {len(paths)} files")
    sys.exit(failed > 0)


main()
