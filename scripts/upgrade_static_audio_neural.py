import asyncio
import json
import os
import shutil
import subprocess
import time
import edge_tts

MANIFEST_PATH = "audio_manifest.json"
TEMP_DIR = "_tmp_neural_audio"
TRACKER_PATH = "_tmp_neural_done.json"
VOICE = "en-US-AriaNeural"
RATE = "-5%"
CONCURRENCY = 12

async def process_one(idx, total, text, paths, sem, done_set, lock):
    if text in done_set:
        return True

    safe_mp3 = os.path.join(TEMP_DIR, f"item_{idx}.mp3")
    safe_m4a = os.path.join(TEMP_DIR, f"item_{idx}.m4a")

    async with sem:
        for attempt in range(3):
            try:
                comm = edge_tts.Communicate(text=text, voice=VOICE, rate=RATE)
                await comm.save(safe_mp3)
                proc = await asyncio.create_subprocess_exec(
                    "ffmpeg", "-y", "-i", safe_mp3,
                    "-c:a", "aac", "-b:a", "48k", "-ac", "1", "-ar", "24000",
                    safe_m4a,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL
                )
                rc = await proc.wait()
                if rc != 0 or not os.path.exists(safe_m4a) or os.path.getsize(safe_m4a) < 500:
                    raise RuntimeError(f"ffmpeg failed rc={rc}")

                for p in paths:
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    shutil.copy2(safe_m4a, p)

                for f in (safe_mp3, safe_m4a):
                    if os.path.exists(f):
                        os.remove(f)

                async with lock:
                    done_set.add(text)
                    if len(done_set) % 200 == 0 or len(done_set) == total:
                        with open(TRACKER_PATH, "w", encoding="utf-8") as tf:
                            json.dump(list(done_set), tf, ensure_ascii=False)
                        print(f"[Neural TTS] Progress: {len(done_set)}/{total} unique texts upgraded", flush=True)
                return True
            except Exception as e:
                if attempt == 2:
                    print(f"[Neural TTS ERROR] '{text}': {e}", flush=True)
                    return False
                await asyncio.sleep(1.0 * (attempt + 1))

async def main():
    os.makedirs(TEMP_DIR, exist_ok=True)
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    text_to_paths = {}
    for _, v in manifest.get("items", {}).items():
        wa = v.get("wordAudio", {})
        t = v.get("text", "").strip()
        for pkey in ("canonical", "legacy"):
            p = wa.get(pkey)
            if p and t:
                text_to_paths.setdefault(t, set()).add(p)
        for sc in v.get("sentences", []):
            st = sc.get("text", "").strip()
            for pkey in ("audioCanonical", "audioLegacy"):
                p = sc.get(pkey)
                if p and st:
                    text_to_paths.setdefault(st, set()).add(p)

    done_set = set()
    if os.path.exists(TRACKER_PATH):
        try:
            with open(TRACKER_PATH, "r", encoding="utf-8") as tf:
                done_set = set(json.load(tf))
        except Exception:
            pass

    items = list(text_to_paths.items())
    total = len(items)
    print(f"Starting AriaNeural batch upgrade: {total} unique texts -> {sum(len(p) for p in text_to_paths.values())} files (already done: {len(done_set)})", flush=True)

    t0 = time.time()
    sem = asyncio.Semaphore(CONCURRENCY)
    lock = asyncio.Lock()

    tasks = [process_one(i, total, text, paths, sem, done_set, lock) for i, (text, paths) in enumerate(items)]
    results = await asyncio.gather(*tasks)
    ok_count = sum(1 for r in results if r)

    manifest["voice"] = VOICE
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    shutil.rmtree(TEMP_DIR, ignore_errors=True)
    if ok_count == total and os.path.exists(TRACKER_PATH):
        os.remove(TRACKER_PATH)

    print(f"Completed {ok_count}/{total} unique texts in {time.time()-t0:.1f}s!", flush=True)

if __name__ == "__main__":
    asyncio.run(main())
