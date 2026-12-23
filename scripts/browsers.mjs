// usage: node browsers.mjs TOOL BROWSER FILE...
// Plays the segments of each file through Media Source Extensions in a headless browser.
// BROWSER is the path of Firefox or of a Chromium browser. Codecs it lacks are skipped.
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { basename, join, resolve } from "node:path";

const [tool, browser, ...files] = process.argv.slice(2);
mkdirSync(".cache/work", { recursive: true });
const work = mkdtempSync(resolve(".cache/work/browser-"));

// Where the first and the last track start and end. Browsers do not agree on which of them count.
function edges(path, tracks) {
  const run = spawnSync("ffprobe", ["-v", "error", "-show_entries", "packet=stream_index,pts_time,duration_time", "-of", "json", path], { encoding: "utf8", maxBuffer: 1 << 30 });
  const starts = new Map();
  const ends = new Map();
  for (const p of JSON.parse(run.stdout).packets) {
    if (!tracks.includes(p.stream_index) || p.pts_time === undefined) continue;
    const at = Number(p.pts_time);
    starts.set(p.stream_index, Math.min(starts.get(p.stream_index) ?? Infinity, at));
    ends.set(p.stream_index, Math.max(ends.get(p.stream_index) ?? 0, at + Number(p.duration_time ?? 0)));
  }
  return { starts: [Math.min(...starts.values()), Math.max(...starts.values())], ends: [Math.min(...ends.values()), Math.max(...ends.values())] };
}

const clips = files.map((path) => {
  const name = basename(path);
  mkdirSync(join(work, name));
  const run = spawnSync(tool, ["remux", path, join(work, name), "-", "2"], { encoding: "utf8" });
  if (run.status) throw new Error(`${name}: ${run.stderr}`);
  const clip = JSON.parse(run.stdout);
  return { name, ...clip, ...edges(path, clip.tracks) };
});

async function play(clips) {
  const wait = (target, event, ms = 8000) => new Promise((done, fail) => {
    const timer = setTimeout(() => fail(new Error(`no ${event} event`)), ms);
    target.addEventListener(event, () => { clearTimeout(timer); done(); }, { once: true });
  });
  const until = async (test, what) => {
    for (let i = 0; i < 400; i++) { if (test()) return; await new Promise((r) => setTimeout(r, 20)); }
    throw new Error(what);
  };
  const one = async (clip) => {
    if (!MediaSource.isTypeSupported(clip.mime)) return "skipped, codec not supported";
    const video = document.body.appendChild(document.createElement("video"));
    video.muted = true;
    const source = new MediaSource();
    video.src = URL.createObjectURL(source);
    await wait(source, "sourceopen");
    const buffer = source.addSourceBuffer(clip.mime);
    const append = async (name) => {
      const bytes = await (await fetch(`/${clip.name}/${name}`)).arrayBuffer();
      const ready = wait(buffer, "updateend");
      buffer.appendBuffer(bytes);
      await ready;
      if (video.error) throw new Error(video.error.message);
    };
    await append("init.mp4");
    // Out of order, as after a jump.
    for (let i = clip.segments - 1; i >= 0; i--) await append(`segment-${i}.m4s`);
    source.endOfStream();
    const ranges = Array.from({ length: buffer.buffered.length }, (_, i) => [buffer.buffered.start(i), buffer.buffered.end(i)]);
    const near = (time, [low, high]) => time > low - 0.15 && time < high + 0.15;
    if (ranges.length !== 1 || !near(ranges[0][0], clip.starts) || !near(ranges[0][1], clip.ends)) throw new Error(`buffered ${JSON.stringify(ranges)}, tracks start ${clip.starts} and end ${clip.ends}`);
    for (const from of [ranges[0][0], clip.duration * 0.6]) {
      video.currentTime = from;
      await until(() => !video.seeking && video.readyState >= 2, `stuck at ${from}`);
      await video.play();
      await until(() => video.error || video.ended || video.currentTime > from + 0.5, `does not play from ${from}`);
      if (video.error) throw new Error(video.error.message);
      video.pause();
    }
    video.remove();
    return "good";
  };
  for (const clip of clips) {
    let answer;
    try { answer = await one(clip); } catch (e) { answer = `FAILED: ${e.message}`; }
    await fetch("/answer", { method: "POST", body: JSON.stringify([clip.name, answer]) });
  }
  await fetch("/done", { method: "POST" });
}

let finish;
const finished = new Promise((done) => { finish = done; });
let bad = 0;
let answers = 0;
const server = createServer((request, response) => {
  if (request.method === "POST") {
    let body = "";
    request.on("data", (part) => { body += part; });
    request.on("end", () => {
      response.end();
      if (request.url === "/done") return finish();
      const [name, answer] = JSON.parse(body);
      answers += 1;
      if (answer.startsWith("FAILED")) bad += 1;
      console.log(`${name}: ${answer}`);
    });
    return;
  }
  if (request.url === "/") {
    response.setHeader("Content-Type", "text/html");
    return response.end(`<!doctype html><body><script>(${play})(${JSON.stringify(clips)})</script>`);
  }
  try { response.end(readFileSync(join(work, decodeURIComponent(request.url)))); } catch { response.writeHead(404).end(); }
});
await new Promise((done) => server.listen(0, "127.0.0.1", done));
const page = `http://127.0.0.1:${server.address().port}/`;
const profile = join(work, "profile");
mkdirSync(profile);
const env = { ...process.env, MOZ_HEADLESS: "1" };
delete env.DISPLAY;
delete env.WAYLAND_DISPLAY;
const flags = basename(browser).includes("firefox")
  ? ["--headless", "--no-remote", "--profile", profile, page]
  : ["--headless=new", "--no-first-run", "--autoplay-policy=no-user-gesture-required", `--user-data-dir=${profile}`, page];
const child = spawn(browser, flags, { env, stdio: "ignore" });
const late = new Promise((done) => setTimeout(done, 100_000, "late"));
if (await Promise.race([finished, late]) === "late") bad += 1;
child.kill();
await new Promise((done) => setTimeout(done, 1000));
server.closeAllConnections();
server.close();
rmSync(work, { recursive: true, force: true, maxRetries: 5 });
console.log(`browser: ${answers} of ${clips.length} files tried, ${bad} bad`);
process.exit(bad || answers < clips.length ? 1 : 0);
