#!/usr/bin/env python3
"""Rewrite repetitive MASTER_VOCAB graded sentences with varied, everyday, age-appropriate ones.

Phase 1 (gen):   call Gemini via Cloudflare gateway for flagged entries -> _tmp_sentence_upgrade.json
Phase 2 (apply): write sentences back to index.html + audio_manifest.json, list changed audio paths
Phase 3 (audio): regenerate every changed .m4a with edge_tts AriaNeural + ffmpeg
Usage: python3 scripts/upgrade_master_vocab_sentences.py gen|apply|audio|audit
"""
import asyncio, hashlib, json, os, re, subprocess, sys, urllib.request, concurrent.futures as cf
from collections import Counter

HTML = "index.html"
MANIFEST = "audio_manifest.json"
CKPT = "_tmp_sentence_upgrade.json"
CHANGED = "_tmp_changed_audio.json"
GW = "https://kaispeak-ai-gateway.honga-ggai.workers.dev/?model=gemini-3.5-flash"
THRESH = 8
RANGES = {1: (3, 8), 2: (5, 12), 3: (8, 18)}
CJK = re.compile(r"[\u4e00-\u9fff]")


def load_vocab():
    html = open(HTML, encoding="utf-8").read()
    m = re.search(r"const MASTER_VOCAB = (\[.*?\]);(\r?\n)", html)
    return html, m, json.loads(m.group(1))


def prefix(t, n=3):
    return " ".join(t.split()[:n])


def flagged_ids(vocab):
    cnt = {1: Counter(), 2: Counter(), 3: Counter()}
    for it in vocab:
        for g in it["gradedSentences"]:
            cnt[g["level"]][prefix(g["text"])] += 1
    out = set()
    for it in vocab:
        for g in it["gradedSentences"]:
            if cnt[g["level"]][prefix(g["text"])] >= THRESH:
                out.add(it["id"])
    return out


def stem_ok(word, sent):
    toks = re.findall(r"[a-z']+", sent.lower())
    parts = re.findall(r"[a-z']+", word.lower())
    def has(p):
        k = max(3, len(p) - 2) if len(p) > 3 else len(p)
        return any(t.startswith(p[:k]) for t in toks)
    return all(has(p) for p in parts if len(p) > 2) if any(len(p) > 2 for p in parts) else word.lower() in sent.lower()


def validate(item, res, avoid):
    try:
        for i in (1, 2, 3):
            s, t = res[f"s{i}"].strip(), res[f"t{i}"].strip()
            n = len(s.split())
            lo, hi = RANGES[i]
            if not (lo <= n <= hi) or not CJK.search(t) or not stem_ok(item["word"], s):
                return False
            if not s.endswith((".", "?", "!")):
                return False
            if prefix(s) in avoid:
                return False
        return len({prefix(res[f"s{i}"]) for i in (1, 2, 3)}) == 3
    except Exception:
        return False


def call_gemini(prompt):
    body = json.dumps({
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.9, "maxOutputTokens": 16000, "responseMimeType": "application/json"},
    }).encode()
    for attempt in range(4):
        try:
            req = urllib.request.Request(GW, data=body, headers={"Content-Type": "application/json", "User-Agent": "curl/8.7.1"})
            with urllib.request.urlopen(req, timeout=120) as r:
                data = json.loads(r.read())
            txt = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"] if "text" in p)
            return json.loads(txt)
        except Exception as e:
            print("  retry", attempt, str(e)[:80], flush=True)
    return None


AVOID_OPENERS = ["Look at the", "See the cute", "Use your school", "Touch your little", "Walk along the", "Wear the warm",
                 "Draw a bright", "Keep your clean", "Cars move on", "Wear this lovely", "Polite students always",
                 "We clean our", "Children enjoy eating", "A friendly little", "Nature lovers admire",
                 "Gifted students organize", "Daily sports keep", "Careful travelers explore", "Children wear their",
                 "Creative artists paint", "Gifted students always", "Good students always"]


def build_prompt(batch):
    lines = [f'{i+1}. id="{b["id"]}" word="{b["word"]}" meaning="{b["meaning"]}" category="{b["category"]}"' for i, b in enumerate(batch)]
    return (
        "You write English example sentences for a bilingual (English / Traditional Chinese zh-TW) kids vocabulary app for ages 3-10 "
        "(including gifted-class elementary students). For EACH target word/phrase write 3 sentences about REAL everyday life "
        "(home, school, family, food, playground, shopping, weather, pets, travel, health, friends).\n"
        "RULES:\n- s1 SIMPLE: 4-7 words. s2 DAILY: 6-11 words. s3 ADVANCED: 9-16 words, a richer sentence with a clause "
        "(because / when / before / after / while / so that / if) or comparison.\n"
        "- Each sentence MUST contain the target word or phrase (inflection allowed, e.g. plural / -ing / -s).\n"
        "- VARIETY IS CRITICAL: every one of the 3 sentences must start with a different word pattern, and sentences for different "
        "words must NOT share the same opening. Mix subjects (I, We, My mom, Dad, The teacher, Grandma, Tom, The kids, It, There is...), "
        "questions, and statements. NEVER start with any of these openers: " + "; ".join(AVOID_OPENERS) + ", or 'Look at', 'See the', 'Wear the', 'Touch your', 'Walk along'.\n"
        "- Natural, idiomatic, vocabulary suitable for children, no violence, no brands.\n"
        "- Traditional Chinese translation (t1,t2,t3) must match its English sentence exactly in meaning.\n"
        "- Each sentence ends with . ? or !\n"
        'Return ONLY a JSON array, one object per target, in the same order: [{"id":"..","s1":"..","t1":"..","s2":"..","t2":"..","s3":"..","t3":".."}]\n\n'
        "TARGETS:\n" + "\n".join(lines)
    )


def gen():
    html, m, vocab = load_vocab()
    ck = json.load(open(CKPT)) if os.path.exists(CKPT) else {}
    ids = flagged_ids(vocab)
    todo = [it for it in vocab if it["id"] in ids and it["id"] not in ck]
    print("flagged", len(ids), "todo", len(todo), flush=True)
    BATCH = 12
    batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
    avoid = set(prefix(x) for x in AVOID_OPENERS)

    def work(batch):
        res = call_gemini(build_prompt(batch))
        got = {}
        if isinstance(res, list):
            byid = {r.get("id"): r for r in res if isinstance(r, dict)}
            for it in batch:
                r = byid.get(it["id"])
                if r and validate(it, r, avoid):
                    got[it["id"]] = {k: r[k].strip() for k in ("s1", "t1", "s2", "t2", "s3", "t3")}
        return got

    with cf.ThreadPoolExecutor(max_workers=4) as ex:
        for n, got in enumerate(ex.map(work, batches), 1):
            ck.update(got)
            json.dump(ck, open(CKPT, "w"), ensure_ascii=False)
            print(f"batch {n}/{len(batches)} ok={len(got)} total_done={len(ck)}", flush=True)
    print("remaining", len([i for i in ids if i not in ck]))


def apply():
    html, m, vocab = load_vocab()
    ck = json.load(open(CKPT))
    man = json.load(open(MANIFEST))
    changed = {}  # text -> [paths]
    n = 0
    for it in vocab:
        r = ck.get(it["id"])
        if not r:
            continue
        n += 1
        for g in it["gradedSentences"]:
            i = g["level"]
            new, tr = r[f"s{i}"], r[f"t{i}"]
            if g["text"] == new:
                continue
            g["text"], g["translation"] = new, tr
            g["textHash"] = hashlib.md5(new.encode()).hexdigest()
            paths = [p for p in (g.get("audioSrc"), g.get("audioSrcCanonical")) if p]
            changed[new] = paths
            sc = it.get("scenarios", [])
            if len(sc) >= i:
                sc[i - 1]["sentences"] = [new]
                sc[i - 1]["translations"] = [tr]
        mi = man["items"].get(it.get("wordCode"))
        if mi:
            for s in mi["sentences"]:
                s["text"] = r[f"s{s['level']}"]
                s["translation"] = r[f"t{s['level']}"]
    new_json = json.dumps(vocab, ensure_ascii=False)
    new_html = html[:m.start(1)] + new_json + html[m.end(1):]
    open(HTML, "w", encoding="utf-8").write(new_html)
    json.dump(man, open(MANIFEST, "w"), ensure_ascii=False, indent=1)
    json.dump(changed, open(CHANGED, "w"), ensure_ascii=False)
    print("applied entries", n, "changed sentences", len(changed))


async def audio():
    import edge_tts
    changed = json.load(open(CHANGED))
    items = list(changed.items())
    sem = asyncio.Semaphore(12)
    os.makedirs("_tmp_neural_audio", exist_ok=True)
    fails = []

    async def one(idx, text, paths):
        mp3 = f"_tmp_neural_audio/s_{idx}.mp3"
        m4a = f"_tmp_neural_audio/s_{idx}.m4a"
        async with sem:
            for _ in range(4):
                try:
                    await edge_tts.Communicate(text=text, voice="en-US-AriaNeural", rate="-5%").save(mp3)
                    p = await asyncio.create_subprocess_exec(
                        "ffmpeg", "-y", "-i", mp3, "-c:a", "aac", "-b:a", "48k", "-ac", "1", "-ar", "24000", m4a,
                        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                    await p.wait()
                    if os.path.exists(m4a) and os.path.getsize(m4a) > 1500:
                        for dst in paths:
                            os.makedirs(os.path.dirname(dst), exist_ok=True)
                            with open(m4a, "rb") as s, open(dst, "wb") as d:
                                d.write(s.read())
                        return
                except Exception as e:
                    await asyncio.sleep(1)
            fails.append(text)

    await asyncio.gather(*[one(i, t, p) for i, (t, p) in enumerate(items)])
    print("audio done", len(items) - len(fails), "fail", len(fails), fails[:5])


def audit():
    html, m, vocab = load_vocab()
    for lvl in (1, 2, 3):
        c = Counter(prefix(g["text"]) for it in vocab for g in it["gradedSentences"] if g["level"] == lvl)
        print("level", lvl, "max prefix", c.most_common(5))
    bad = 0
    for it in vocab:
        for g in it["gradedSentences"]:
            if not (CJK.search(g["translation"]) and g["text"].strip()):
                bad += 1
            sc = it["scenarios"][g["level"] - 1]
            if sc["sentences"][0] != g["text"] or sc["translations"][0] != g["translation"]:
                bad += 1
    print("sync/translation problems:", bad)
    missing = [p for it in vocab for g in it["gradedSentences"] for p in (g["audioSrc"], g["audioSrcCanonical"]) if not os.path.exists(p) or os.path.getsize(p) < 1500]
    print("missing/small audio:", len(missing))


if __name__ == "__main__":
    {"gen": gen, "apply": apply, "audit": audit}.get(sys.argv[1], lambda: asyncio.run(audio()))()
