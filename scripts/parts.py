"""usage: parts.py TOOL FOLDER FILE...   checks files made with some of a remuxer's tracks, and files that start at the first picture."""
import collections, json, os, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction


def call(*command):
    run = subprocess.run(command, capture_output=True, timeout=60)
    return run.returncode, run.stdout.decode(), run.stderr.decode()


def dump(tool, path):
    """The tracks of a file, and the time in seconds and the hash of every packet of each."""
    code, out, err = call(tool, "dump", path)
    if code:
        raise ValueError(f"dump: exit {code}: {err}")
    tracks, packets = [], collections.defaultdict(list)
    for line in out.splitlines():
        row = json.loads(line)
        if row["what"] == "track":
            tracks.append(row)
        if row["what"] == "packet":
            t = tracks[row["track"]]
            packets[row["track"]].append((row["pts"] * Fraction(t["num"], t["den"]), row["hash"]))
    return tracks, packets


def attempt(job):
    number, tool, folder, path = job
    bad = []
    folder = f"{folder}/{number}"
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    code, out, err = call(tool, "parts", path, folder)
    if code:
        return path, 0, [] if "cannot be written" in err else [f"exit {code}: {err.strip()}"]
    rows = [json.loads(line) for line in out.splitlines()]
    order = [row["tracks"][0] for row in rows if len(row["tracks"]) == 1]
    _, whole = dump(tool, f"{folder}/all.mp4")
    for row in rows:
        name = f"{folder}/{row['name']}.mp4"
        tracks, packets = dump(tool, name)
        if len(tracks) != len(row["tracks"]):
            bad.append(f"{row['name']}: {len(tracks)} tracks")
        for i, track in enumerate(row["tracks"]):
            if packets[i] != whole[order.index(track)]:
                bad.append(f"{row['name']}: track {track} differs from the one in the whole file")
        code, _, err = call("ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", name, "-map", "0", "-c", "copy", "-f", "null", "-")
        if code or err:
            bad.append(f"{row['name']}: ffmpeg: {err.strip()[:200]}")
        if len(row["mime"].split(",")) != len(tracks) and '"' in row["mime"]:
            bad.append(f"{row['name']}: {row['mime']}")

    source, stored = dump(tool, path)
    code, out, err = call(tool, "remux", path, folder, "-", "2", "video")
    told = json.loads(out)
    names = ["init.mp4"] + [f"segment-{i}.m4s" for i in range(told["segments"])]
    with open(f"{folder}/trimmed.mp4", "wb") as f:
        for name in names:
            f.write(open(f"{folder}/{name}", "rb").read())
    tracks, packets = dump(tool, f"{folder}/trimmed.mp4")
    videos = [i for i, t in enumerate(told["tracks"]) if source[t]["kind"].endswith("Video")]
    if videos:
        slack = Fraction(3, 1000)
        first = max(next(at for at, hash in stored[told["tracks"][videos[0]]] if hash == packets[videos[0]][0][1]), 0)
        if packets[videos[0]][0][0] > slack:
            bad.append(f"starts at {float(packets[videos[0]][0][0])} s, not with the first picture")
        for i, t in enumerate(told["tracks"]):
            if i in videos:
                continue
            want = [hash for at, hash in stored[t] if at >= first - Fraction(1, 10)]
            got = [hash for _, hash in packets[i]]
            if got != want:
                bad.append(f"trimmed: track {t} has {len(got)} packets, not {len(want)}")
            pairs = zip([at for at, _ in stored[t] if at >= first - Fraction(1, 10)], packets[i])
            if any(abs(at - first - moved) > slack for at, (moved, _) in pairs):
                bad.append(f"trimmed: track {t} is at other times")
    if not bad:
        shutil.rmtree(folder)
    return path, len(rows) + 1, bad


def main():
    tool, folder, paths = sys.argv[1], sys.argv[2], sys.argv[3:]
    failed = made = 0
    with ThreadPoolExecutor(6) as pool:
        for path, count, bad in pool.map(attempt, [(i, tool, folder, p) for i, p in enumerate(paths)]):
            made += count
            failed += bool(bad)
            for line in bad:
                print(path.split("/")[-1], line)
    print(f"parts: {made} files made from {len(paths)}, {failed} sources with problems")
    sys.exit(failed > 0)


main()
