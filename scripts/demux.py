"""usage: demux.py TOOL FILE...   compares what the library reads with what ffprobe reads."""
import json, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

CODECS = {"h264": "H264", "hevc": "Hevc", "av1": "Av1", "vp8": "Vp8", "vp9": "Vp9", "mpeg4": "Mpeg4", "aac": "Aac", "mp3": "Mp3", "ac3": "Ac3", "eac3": "Eac3", "opus": "Opus", "vorbis": "Vorbis", "flac": "Flac", "alac": "Alac", "dts": "Dts", "truehd": "TrueHd", "subrip": "Srt", "ass": "Ass", "webvtt": "WebVtt", "mov_text": "MovText"}


def probe(path):
    command = ["ffprobe", "-v", "error", "-fflags", "+nofillin+noparse"]
    if path.endswith((".mp4", ".mov", ".m4a")):
        command += ["-advanced_editlist", "0"]
    command += ["-show_packets", "-show_streams", "-show_format", "-show_chapters", "-show_data_hash", "sha256", "-of", "json", path]
    return json.loads(subprocess.run(command, capture_output=True, check=True, timeout=60).stdout)


def dump(tool, path):
    run = subprocess.run([tool, "dump", path], capture_output=True, timeout=60)
    if run.returncode:
        raise ValueError(f"exit {run.returncode}: {run.stderr.decode()}")
    out = {}
    for line in run.stdout.decode().splitlines():
        row = json.loads(line)
        for key in ("container", "kind", "codec"):
            if key in row:
                row[key] = row[key].split(".")[-1]
        out.setdefault(row.pop("what"), []).append(row)
    return out


def compare(tool, path):
    theirs, ours = probe(path), dump(tool, path)
    bad = []

    def same(label, a, b):
        if a != b:
            bad.append(f"{label}: ffprobe {a!r}, here {b!r}")

    streams = [s for s in theirs["streams"] if s["codec_type"] != "attachment"]
    same("tracks", len(streams), len(ours.get("track", [])))
    if bad:
        return bad
    if ours["end"][0]["truncated"]:
        bad.append("reported as cut off")
    media = ours["media"][0]
    # MP4 without a stated length: ffprobe counts from the first packet, here from zero.
    length = float(theirs["format"].get("duration", 0)), float(theirs["format"].get("start_time", 0))
    if media["duration"] and min(abs(length[0] - media["duration"]), abs(sum(length) - media["duration"])) > 0.1:
        same("duration", theirs["format"]["duration"], media["duration"])
    for s, t in zip(streams, ours["track"]):
        name = f"track {t['index']}"
        kind = {"video": "Video", "audio": "Audio", "subtitle": "Subtitle"}.get(s["codec_type"], "Other")
        same(name + " kind", kind, t["kind"])
        codec = "Pcm" if s.get("codec_name", "").startswith("pcm_") else CODECS.get(s.get("codec_name"), "Other")
        same(name + " codec", codec, t["codec"])
        base = s["time_base"].split("/")
        same(name + " time base", [int(n) for n in base], [t["num"], t["den"]])
        same(name + " language", s.get("tags", {}).get("language", "und"), t["language"])
        if media["container"] == "Matroska":
            same(name + " title", s.get("tags", {}).get("title", ""), t["title"])
        same(name + " default", s["disposition"]["default"], int(t["default"]))
        same(name + " forced", s["disposition"]["forced"], int(t["forced"]))
        if kind == "Video":
            same(name + " size", (s["width"], s["height"]), (t["width"], t["height"]))
            if ":" in s.get("sample_aspect_ratio", ""):
                w, h = map(int, s["sample_aspect_ratio"].split(":"))
                shown = t["display_width"] * t["height"] / (t["display_height"] * t["width"])
                if abs(shown - w / h) > 0.01:
                    same(name + " aspect", w / h, shown)
        if kind == "Audio":
            same(name + " sound", (int(s["sample_rate"]), s["channels"]), (t["rate"], t["channels"]))
        # ffmpeg rewrites the setup data of the other codecs into layouts of its own.
        if codec in ("H264", "Hevc", "Av1", "Aac", "Opus", "Vorbis") and "extradata_hash" in s:
            import hashlib
            same(name + " setup data", s["extradata_hash"].split(":")[1], hashlib.sha256(bytes.fromhex(t["private"])).hexdigest())
        packets = [p for p in theirs["packets"] if p["stream_index"] == s["index"]]
        mine = [p for p in ours.get("packet", []) if p["track"] == t["index"]]
        if codec == "Pcm":
            same(name + " bytes", sum(int(p["size"]) for p in packets), sum(p["size"] for p in mine))
            continue
        same(name + " packets", len(packets), len(mine))
        hashes = [p["data_hash"].split(":")[1] for p in packets], [p["hash"] for p in mine]
        if hashes[0] != hashes[1]:
            bad.append(f"{name}: packet data differs")
        if codec != "WebVtt":  # ffprobe marks no caption of these as a keyframe
            same(name + " keyframes", [i for i, p in enumerate(packets) if "K" in p["flags"]], [i for i, p in enumerate(mine) if p["key"]])
        # Only the first of several laced frames has a stored time. ffmpeg rounds the others another way.
        slack = 2 if "lace" in path else 0
        # With negative composition offsets ffmpeg moves all presentation times by a constant.
        moved = packets[0]["pts"] - mine[0]["pts"] if any(q["dts"] is not None and q["pts"] < q["dts"] for q in mine) else 0
        pairs = [(i, p["pts"], q["pts"]) for i, (p, q) in enumerate(zip(packets, mine)) if "pts" in p and abs(p["pts"] - moved - q["pts"]) > slack]
        if pairs:
            bad.append(f"{name}: {len(pairs)} presentation times differ, first (packet, ffprobe, here) {pairs[0]}")
        if media["container"] == "Mp4":
            pairs = [(i, p["dts"], q["dts"]) for i, (p, q) in enumerate(zip(packets, mine)) if p["dts"] != q["dts"]]
            if pairs:
                bad.append(f"{name}: {len(pairs)} decode times differ, first {pairs[0]}")
            # ffmpeg invents a length for samples that have none.
            pairs = [(i, p.get("duration"), q["duration"]) for i, (p, q) in enumerate(zip(packets, mine)) if q["duration"] is not None and p.get("duration") != q["duration"]]
            if pairs:
                bad.append(f"{name}: {len(pairs)} durations differ, first {pairs[0]}")
    if media["container"] == "Matroska":
        chapters = [(round(float(c["start_time"]) * 1000), round(float(c["end_time"]) * 1000), c.get("tags", {}).get("title", "")) for c in theirs["chapters"]]
        same("chapters", chapters, [(c["start"] // 10**6, c["end"] // 10**6, c["title"]) for c in ours.get("chapter", [])])
        tags = {k.upper(): v for k, v in theirs["format"].get("tags", {}).items() if k.upper() not in ("TITLE", "ENCODER", "CREATION_TIME")}
        same("tags", tags, {t["name"]: t["value"] for t in ours.get("tag", []) if t["target"].endswith("File") and t["name"] not in ("ENCODER", "TITLE")})
        files = [s for s in theirs["streams"] if s["codec_type"] == "attachment"]
        same("attachments", [(s["tags"]["filename"], s["tags"]["mimetype"]) for s in files], [(a["name"], a["mime"]) for a in ours.get("attachment", [])])
    return bad


def main():
    tool, paths = sys.argv[1], sys.argv[2:]
    failed = 0
    def attempt(path):
        try:
            return path, compare(tool, path)
        except Exception as error:
            return path, [f"{type(error).__name__}: {error}"]
    with ThreadPoolExecutor(4) as pool:
        for path, bad in pool.map(attempt, paths):
            failed += bool(bad)
            for line in bad:
                print(path.split("/")[-1], line)
    print(f"demux: {len(paths) - failed} of {len(paths)} files read the same as ffprobe")
    sys.exit(failed > 0)


main()
