"""usage: damage.py TOOL FOLDER COUNT SEED FILE...   damages the files at random and checks that the library neither crashes, hangs nor takes much memory."""
import collections, os, random, resource, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

tool, folder, count, seed = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
rng = random.Random(seed)
os.makedirs(folder, exist_ok=True)
sources = {os.path.basename(path): open(path, "rb").read() for path in sys.argv[5:]}
# Headers matter most, so most of the damage goes near them.
MARKS = (b"\x11\x4d\x9b\x74", b"\x16\x54\xae\x6b", b"\x1f\x43\xb6\x75", b"\x1c\x53\xbb\x6b", b"\x10\x43\xa7\x70", b"\x12\x54\xc3\x67", b"\x19\x41\xa4\x69", b"moov", b"stbl", b"stts", b"ctts", b"stsc", b"stsz", b"stco", b"elst", b"avcC", b"hvcC", b"esds", b"moof", b"tfhd", b"trun", b"mvex")
SECONDS, MEMORY = 20, 1500 * 2**20


def damaged(raw):
    raw = bytearray(raw)
    spots = [0] + [at for mark in MARKS if (at := raw.find(mark)) >= 0]
    for _ in range(rng.choice([1, 1, 2, 4, 12])):
        kind = rng.random()
        near = rng.choice(spots) + rng.randrange(rng.choice([24, 600]))
        at = min(near if rng.random() < .85 else rng.randrange(len(raw)), len(raw) - 1)
        if kind < .5: raw[at] = rng.choice([0, 1, 0x7f, 0x80, 0xff, 0xa3, 0xa1, rng.randrange(256), raw[at] ^ 1 << rng.randrange(8)])
        elif kind < .65: raw[at:at + 4] = rng.choice([b"\xff\xff\xff\xff", b"\x7f\xff\xff\xff", b"\0\0\0\0", b"\0\0\0\1", b"\x80\0\0\0"])
        elif kind < .78: del raw[at:at + rng.randint(1, 9)]
        elif kind < .9: raw[at:at] = rng.randbytes(rng.randint(1, 9))
        else: del raw[rng.randrange(1, len(raw)):]
    return bytes(raw)


def attempt(job):
    n, name, raw = job
    path = os.path.join(folder, f"{seed}-{n}-{name}")
    open(path, "wb").write(raw)
    limit = lambda: resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    try:
        run = subprocess.run([tool, "exercise", path], capture_output=True, timeout=SECONDS, preexec_fn=limit)
        answer = {0: "read", 1: "refused with an error"}.get(run.returncode, f"CRASHED with {run.returncode}: {run.stderr.decode(errors='replace')[-300:]}")
    except subprocess.TimeoutExpired:
        answer = f"HUNG for {SECONDS} s"
    if answer[0].islower():
        os.unlink(path)
    else:
        print(path, answer)
    return answer.split(":")[0]


names = sorted(sources)
jobs = ((n, name, damaged(sources[name])) for n, name in ((n, names[n % len(names)]) for n in range(count)))
with ThreadPoolExecutor(4) as pool:
    totals = collections.Counter(pool.map(attempt, jobs))
print("damage:", ", ".join(f"{n} {what}" for what, n in totals.most_common()))
sys.exit(any(not what[0].islower() for what in totals))
