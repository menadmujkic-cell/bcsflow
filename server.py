#!/usr/bin/env python3
"""
server.py - BCSFlow local server v2
Serves the web app, proxies API calls, manages translation memory,
and injects fuzzy-matched TM examples into every API call.

Run from your BCSFlow folder: python server.py
Then open: http://localhost:8765
"""

import http.server
import json
import urllib.request
import urllib.error
import time
import datetime
import re
from pathlib import Path

PORT     = 8765
APP_FILE = "bcsflow.html"
BASE_DIR = Path(__file__).parent

# Auto-load API key from file if present
API_KEY_FILE = BASE_DIR / "API for automation.txt"
CACHED_API_KEY = ""
if API_KEY_FILE.exists():
    try:
        CACHED_API_KEY = API_KEY_FILE.read_text(encoding="utf-8").strip()
        # Strip any surrounding quotes or whitespace
        CACHED_API_KEY = CACHED_API_KEY.strip('"').strip("'").strip()
        print(f"  API key     : loaded from file ({len(CACHED_API_KEY)} chars)")
    except Exception as e:
        print(f"  API key     : could not read file — {e}")



TM_FILES = {
    "bs": BASE_DIR / "translation_memory.json",
    "hr": BASE_DIR / "translation_memory_hr.json",
    "hr_gientech": BASE_DIR / "tm_gientech_hr.json",
}
PROMPTS  = {
    "bs": {
        "ti":         BASE_DIR / "prompts" / "prompt_ti_vozoplus.txt",
        "vi":         BASE_DIR / "prompts" / "prompt_vi_vozoplus.txt",
        "ti_slim":    BASE_DIR / "prompts" / "prompt_ti_slim.txt",
        "vi_slim":    BASE_DIR / "prompts" / "prompt_vi_slim.txt",
        "ti_drawing": BASE_DIR / "prompts" / "prompt_bs_vi_drawing.txt",
        "vi_drawing": BASE_DIR / "prompts" / "prompt_bs_vi_drawing.txt",
    },
    "hr": {
        "ti":      BASE_DIR / "prompts" / "prompt_hr_ti_slim.txt",
        "vi":      BASE_DIR / "prompts" / "prompt_hr_vi_slim.txt",
        "ti_slim": BASE_DIR / "prompts" / "prompt_hr_ti_slim.txt",
        "vi_slim": BASE_DIR / "prompts" / "prompt_hr_vi_slim.txt",
    },
    "hr_gientech": {
        "ti":      BASE_DIR / "prompts" / "prompt_hr_ti_gientech.txt",
        "vi":      BASE_DIR / "prompts" / "prompt_hr_vi_gientech.txt",
        "ti_slim": BASE_DIR / "prompts" / "prompt_hr_ti_gientech.txt",
        "vi_slim": BASE_DIR / "prompts" / "prompt_hr_vi_gientech.txt",
    },
}

# ── Dynamic client config ─────────────────────────────────────────────────────
CLIENTS_FILE = BASE_DIR / "clients.json"

def load_clients():
    """Load client configs from clients.json, fall back to empty dict."""
    if CLIENTS_FILE.exists():
        try:
            with open(CLIENTS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"  WARNING: could not load clients.json — {e}")
    return {}

def save_clients(clients):
    with open(CLIENTS_FILE, "w", encoding="utf-8") as f:
        json.dump(clients, f, ensure_ascii=False, indent=2)

def reload_client_prompts():
    """Inject any new clients from clients.json into PROMPTS and TM_FILES."""
    clients = load_clients()
    for cid, cfg in clients.items():
        lang = cfg.get("lang", "bs")
        lk = f"{lang}_{cid}" if cid not in ("base",) else lang
        # Add TM file if specified
        tm = cfg.get("tm_file")
        if tm and lk not in TM_FILES:
            p = BASE_DIR / tm
            if p.exists():
                TM_FILES[lk] = p
        # Add prompts if specified
        pti = cfg.get("prompt_ti")
        pvi = cfg.get("prompt_vi")
        if (pti or pvi) and lk not in PROMPTS:
            PROMPTS[lk] = {}
        if pti and lk in PROMPTS:
            for key in ("ti", "ti_slim"):
                PROMPTS[lk][key] = BASE_DIR / "prompts" / pti
        if pvi and lk in PROMPTS:
            for key in ("vi", "vi_slim"):
                PROMPTS[lk][key] = BASE_DIR / "prompts" / pvi

reload_client_prompts()


def lang_key(lang, client=None):
    """Normalise language string to 'bs', 'hr', or client-specific key."""
    if not lang:
        return "bs"
    l = lang.lower()
    base = "hr" if l.startswith("hr") else "bs"
    if client and client.lower() != "default":
        key = f"{base}_{client.lower()}"
        if key in PROMPTS:
            return key
    return base
MODEL          = "claude-sonnet-4-6"
FUZZY_COUNT    = 7    # how many similar TM examples to inject
FUZZY_MIN_SCORE = 0.3  # minimum similarity score (0-1) to include

# ── Usage tracking ────────────────────────────────────────────────────────────
USAGE_LOG = BASE_DIR / "usage_log.jsonl"

def log_usage(event: dict):
    """Append a usage event to the JSONL log file."""
    try:
        event["ts"] = datetime.datetime.now().isoformat(timespec="seconds")
        with open(USAGE_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
    except Exception:
        pass  # never let logging break the main flow



# ── TRANSLATION MEMORY ────────────────────────────────────────────────────────

def load_tm(lang="bs", client=None):
    key = lang_key(lang, client)
    # For client TMs, fall back to base lang TM if client TM missing
    tm_file = TM_FILES.get(key) or TM_FILES.get(lang_key(lang)) or TM_FILES["bs"]
    if tm_file.exists():
        try:
            with open(tm_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"ti": {}, "vi": {}}

def save_tm(tm, lang="bs", client=None):
    key = lang_key(lang, client)
    tm_file = TM_FILES.get(key) or TM_FILES.get(lang_key(lang)) or TM_FILES["bs"]
    with open(tm_file, "w", encoding="utf-8") as f:
        json.dump(tm, f, ensure_ascii=False, indent=2)

def tm_lookup(source, register, lang="bs", client=None):
    """Exact match lookup. Checks client TM first, then base TM."""
    # Check client glossary first if client specified
    if client and client.lower() != "default":
        client_tm = load_tm(lang, client)
        hit = client_tm.get(register.lower(), {}).get(source.strip())
        if hit:
            return hit
    tm = load_tm(lang)
    return tm.get(register.lower(), {}).get(source.strip())

def tm_add(source, target, register, lang="bs", client=None):
    """Add an approved string to the TM."""
    tm = load_tm(lang, client)
    reg = register.lower()
    if reg not in tm:
        tm[reg] = {}
    tm[reg][source.strip()] = target.strip()
    save_tm(tm, lang, client)
    lk = lang_key(lang, client)
    print(f"  TM saved [{lk}/{reg}]: {source[:50]!r}")

def tm_stats(lang="bs"):
    tm = load_tm(lang)
    ti = len(tm.get("ti", {}))
    vi = len(tm.get("vi", {}))
    return {"ti": ti, "vi": vi, "total": ti + vi, "lang": lang_key(lang)}

def tm_stats_all():
    bs = tm_stats("bs")
    hr = tm_stats("hr")
    return {
        "bs": {"ti": bs["ti"], "vi": bs["vi"], "total": bs["total"]},
        "hr": {"ti": hr["ti"], "vi": hr["vi"], "total": hr["total"]},
        "total": bs["total"] + hr["total"]
    }

def tm_export_tmx(lang="bs", client=None, register=None):
    """
    Export TM as TMX 1.4 for Trados import.
    Merges client TM (if any) + base lang TM.
    register: None = both ti+vi, or "ti"/"vi" for one only.
    Returns TMX bytes.
    """
    import datetime
    import html as html_module

    lang_code = "HR-HR" if lang_key(lang) == "hr" else "BS-BA"

    # Merge client TM first, then base TM (base fills gaps, client takes priority)
    base_tm = load_tm(lang)
    merged = {"ti": dict(base_tm.get("ti", {})), "vi": dict(base_tm.get("vi", {}))}
    if client and client.lower() != "default":
        client_tm = load_tm(lang, client)
        merged["ti"].update(client_tm.get("ti", {}))
        merged["vi"].update(client_tm.get("vi", {}))

    registers = [register] if register in ("ti", "vi") else ["ti", "vi"]

    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    parts = []
    parts.append('<?xml version="1.0" encoding="UTF-8"?>')
    parts.append('<tmx version="1.4">')
    parts.append(
        '<header creationtool="BCSFlow" creationtoolversion="1.0" '
        'segtype="sentence" o-tmf="BCSFlow" adminlang="en-US" '
        'srclang="EN-US" datatype="plaintext"/>'
    )
    parts.append("<body>")

    count = 0
    for reg in registers:
        for src, tgt in merged.get(reg, {}).items():
            if not src or not tgt:
                continue
            src_esc = html_module.escape(src)
            tgt_esc = html_module.escape(tgt)
            parts.append(
                f'<tu creationdate="{now}">'
                f'<prop type="x-register">{reg}</prop>'
                f'<tuv xml:lang="EN-US"><seg>{src_esc}</seg></tuv>'
                f'<tuv xml:lang="{lang_code}"><seg>{tgt_esc}</seg></tuv>'
                f"</tu>"
            )
            count += 1

    parts.append("</body>")
    parts.append("</tmx>")

    print(f"  TMX export: lang={lang_key(lang)} client={client} → {count} TUs")
    return "\n".join(parts).encode("utf-8")





# ── FUZZY MATCHING ────────────────────────────────────────────────────────────

def tokenise(text):
    """Lowercase words, strip placeholders and punctuation for comparison."""
    text = re.sub(r'\{[^}]*\}', '', text)
    text = re.sub(r'%[a-zA-Z0-9_]+%', '', text)
    text = re.sub(r'<[^>]+>', '', text)
    return set(re.findall(r'[a-zA-Zčćšžđ]+', text.lower()))

def similarity(a, b):
    """Jaccard similarity between two strings based on word overlap."""
    ta = tokenise(a)
    tb = tokenise(b)
    if not ta or not tb:
        return 0.0
    intersection = ta & tb
    union = ta | tb
    return len(intersection) / len(union)

def tm_fuzzy(source, register, count=FUZZY_COUNT, min_score=FUZZY_MIN_SCORE, lang="bs", client=None):
    """
    Find the most similar TM entries to the source string.
    Merges client TM + base TM for fuzzy matching.
    Filters out UI/software entries when client is drawing-related.
    """
    tm = load_tm(lang)
    entries = dict(tm.get(register.lower(), {}))
    # Merge client TM entries for richer fuzzy context
    if client and client.lower() != "default":
        client_tm = load_tm(lang, client)
        entries.update(client_tm.get(register.lower(), {}))
    if not entries:
        return []

    # For drawing client, use higher threshold — low-scoring matches harm more than help
    if client and 'drawing' in client.lower():
        min_score = max(min_score, 0.65)
        count = 3
    ui_signals = [
        'password', 'email', 'login', 'sign in', 'account', 'subscription',
        'payment', 'notification', 'sync', 'server', 'network error',
        'verification code', 'session', 'campaign', 'tiktok', 'gmv',
        'credit', 'billing', 'ad credit', 'ad delivery', 'click here',
        'tap ', '%s', '%d', '{email}', '{phone', 'api', 'url'
    ]
    if client and 'drawing' in client.lower():
        filtered = {}
        for s, t in entries.items():
            sl = s.lower()
            if not any(sig in sl for sig in ui_signals):
                filtered[s] = t
        entries = filtered

    src_stripped = source.strip()
    scores = []
    for tm_src, tm_tgt in entries.items():
        if tm_src == src_stripped:
            continue  # skip exact match
        score = similarity(source, tm_src)
        if score >= min_score:
            scores.append((tm_src, tm_tgt, score))

    scores.sort(key=lambda x: -x[2])
    return scores[:count]

def build_fuzzy_block(matches, register, lang="bs"):
    """
    Build the few-shot injection block from fuzzy matches.
    Formats as EN/bs-BA pairs, ordered best match last
    (recency bias — model pays more attention to examples near the end).
    """
    if not matches:
        return ""

    lines = [
        "\n# APPROVED TRANSLATIONS FROM YOUR TRANSLATION MEMORY",
        "# These are your own previously approved strings for this project.",
        "# Use them to:",
        "#   1. Match terminology — same EN term = same translation",
        "#   2. Match naturalness — copy the sentence rhythm and register",
        "#   3. Match flow — the output should read like it belongs in the same document",
        "# Best match is last — it is the most relevant reference.\n"
    ]
    lang_label = "hr-HR" if lang_key(lang) == "hr" else "bs-BA"
    for src, tgt, score in reversed(matches):  # best match last
        lines.append(f"EN:    {src}")
        lines.append(f"{lang_label}: {tgt}")
        lines.append("")

    return "\n".join(lines)


# ── PROMPT LOADER ─────────────────────────────────────────────────────────────

def load_prompt(register, lang="bs", client=None):
    lk = lang_key(lang, client)
    lang_prompts = PROMPTS.get(lk) or PROMPTS.get(lang_key(lang)) or PROMPTS["bs"]
    path = lang_prompts.get(register.lower())
    if path and path.exists():
        return path.read_text(encoding="utf-8")
    print(f"  WARNING: prompt not found: {path}")
    return ""

def save_prompt_with_version(path: Path, new_content: str, max_versions: int = 5):
    """
    Save a prompt file, keeping up to max_versions backups in prompts/versions/.
    Backup naming: prompt_vi_slim.v1.txt, .v2.txt ... .v5.txt (v1 = most recent)
    """
    if not path.exists():
        path.write_text(new_content, encoding="utf-8")
        return
    versions_dir = path.parent / "versions"
    versions_dir.mkdir(exist_ok=True)
    stem = path.stem   # e.g. "prompt_vi_slim"
    suffix = path.suffix  # ".txt"
    # Shift existing versions: v4→v5, v3→v4, v2→v3, v1→v2
    for i in range(max_versions - 1, 0, -1):
        old = versions_dir / f"{stem}.v{i}{suffix}"
        new = versions_dir / f"{stem}.v{i+1}{suffix}"
        if old.exists():
            old.rename(new)
    # Save current as v1
    import shutil
    shutil.copy(path, versions_dir / f"{stem}.v1{suffix}")
    # Write new content
    path.write_text(new_content, encoding="utf-8")
    print(f"  Prompt saved with version backup: {path.name}")

def list_prompt_versions(path: Path, max_versions: int = 5) -> list:
    """Return list of available version backups for a prompt file."""
    versions_dir = path.parent / "versions"
    stem = path.stem
    suffix = path.suffix
    result = []
    for i in range(1, max_versions + 1):
        vpath = versions_dir / f"{stem}.v{i}{suffix}"
        if vpath.exists():
            import datetime as _dt
            mtime = _dt.datetime.fromtimestamp(vpath.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            preview = vpath.read_text(encoding="utf-8")[:120].replace("\n", " ")
            result.append({"version": i, "modified": mtime, "preview": preview, "filename": vpath.name})
    return result

def build_enriched_prompt(base_prompt, source, register, lang="bs", client=None):
    """
    Take the base prompt and inject fuzzy-matched TM examples
    just before the TASK instruction at the end.
    """
    matches = tm_fuzzy(source, register, lang=lang, client=client)
    # Store top score on function object for confidence reporting
    build_enriched_prompt._last_top_score = matches[0][2] if matches else 0.0

    if not matches:
        return base_prompt, 0

    fuzzy_block = build_fuzzy_block(matches, register, lang=lang)

    # Insert before the final TASK section
    task_marker = "# TASK"
    if task_marker in base_prompt:
        parts = base_prompt.rsplit(task_marker, 1)
        enriched = parts[0] + fuzzy_block + "\n\n" + task_marker + parts[1]
    else:
        enriched = base_prompt + "\n" + fuzzy_block

    return enriched, len(matches)

build_enriched_prompt._last_top_score = 0.0



# ── XLIFF UTILITIES ──────────────────────────────────────────────────────────

XLIFF_NS = "urn:oasis:names:tc:xliff:document:1.2"
XLIFF_SESSION = {
    "original": None,
    "filename": None,
    "segments": [],
}

def xliff_extract_segments(content_bytes):
    """Parse XLIFF/sdlxliff, extract translatable segments as plain text."""
    import xml.etree.ElementTree as ET
    content = content_bytes.decode("utf-8-sig")
    root = ET.fromstring(content)
    ns = {"x": XLIFF_NS}
    units = root.findall(".//x:trans-unit", ns)
    segments = []
    for tu in units:
        src = tu.find("x:source", ns)
        if src is None:
            continue
        text = "".join(src.itertext()).strip()
        if not text or len(text) < 2:
            continue
        # Skip dotted TOC lines and pure numbers
        clean = text.replace(".", "").replace(" ", "").replace("’","")
        if len(clean) < 2:
            continue
        if all(c.isdigit() for c in clean):
            continue
        has_tags = len(list(src)) > 0
        segments.append({
            "id": tu.get("id", ""),
            "source_text": text,
            "has_tags": has_tags,
        })
    return segments


def xliff_inject_translations(content_bytes, index_map):
    import re, html as h
    content = content_bytes.decode("utf-8-sig")
    Q = chr(34)
    tr = {int(k): v for k, v in index_map.items() if v and v.strip()}
    chunks = re.split(r"(<trans-unit\b[^>]*>.*?</trans-unit>)", content, flags=re.DOTALL)
    idx = 0
    out = []
    for chunk in chunks:
        if not chunk.startswith("<trans-unit"):
            out.append(chunk)
            continue
        sm = re.search(r"<source[^>]*>(.*?)</source>", chunk, re.DOTALL)
        if not sm:
            out.append(chunk)
            continue
        txt = re.sub(r"<[^>]+>", "", sm.group(1)).strip()
        cln = txt.replace(".", "").replace(" ", "")
        if len(cln) < 2 or (cln and all(c.isdigit() for c in cln)):
            out.append(chunk)
            continue
        if idx in tr:
            safe = h.escape(tr[idx])
            tm = re.search(r"<target[^>]*>(.*?)</target>", chunk, re.DOTALL)
            if tm:
                inner = tm.group(0)
                ni = re.sub(r"<mrk([^>]*?)/[ ]*>", "<mrk\\1>" + safe + "</mrk>", inner)
                if ni == inner:
                    ni = re.sub(r"(<mrk[^>]*>)[^<]*(</mrk>)", lambda m: m.group(1) + safe + m.group(2), inner)
                if ni == inner:
                    ni = re.sub(r"(<target[^>]*>)(.*?)(</target>)", lambda m: m.group(1) + safe + m.group(3), inner, flags=re.DOTALL)
                ni = re.sub(r"<target[^>]*>", "<target state=" + Q + "translated" + Q + ">", ni, count=1)
                chunk = chunk.replace(tm.group(0), ni, 1)
            else:
                chunk = re.sub(r"<target[^>]*/[ ]*>", "<target state=" + Q + "translated" + Q + ">" + safe + "</target>", chunk)
        idx += 1
        out.append(chunk)
    print(f"  Injected {len(tr)} translations into {idx} segments")
    return "".join(out).encode("utf-8")


# ── HTTP HANDLER ──────────────────────────────────────────────────────────────

class Handler(http.server.BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        if args and str(args[1]) not in ("200", "204"):
            print(f"  {args[0]} {args[1]}")

    def send_cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def json_resp(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_cors()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_cors()
        self.end_headers()

    def do_GET(self):
        if self.path in ("/", "/index.html", "/" + APP_FILE):
            p = BASE_DIR / APP_FILE
            if not p.exists():
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"bcsflow.html not found")
                return
            content = p.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_cors()
            self.end_headers()
            self.wfile.write(content)

        elif self.path == "/tm/stats":
            self.json_resp(200, tm_stats_all())

        elif self.path in ("/stats", "/stats.html"):
            p = BASE_DIR / "stats.html"
            if p.exists():
                content = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_cors()
                self.end_headers()
                self.wfile.write(content)
            else:
                self.json_resp(404, {"error": "stats.html not found"})

        elif self.path == "/api-key":
            self.json_resp(200, {"key": CACHED_API_KEY, "loaded": bool(CACHED_API_KEY)})

        elif self.path == "/clients":
            self.json_resp(200, load_clients())

        elif self.path in ("/batch", "/batch.html"):
            p = BASE_DIR / "batch.html"
            if p.exists():
                content = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_cors()
                self.end_headers()
                self.wfile.write(content)
            else:
                self.json_resp(404, {"error": "batch.html not found"})

        elif self.path in ("/settings", "/settings.html"):
            p = BASE_DIR / "settings.html"
            if p.exists():
                content = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_cors()
                self.end_headers()
                self.wfile.write(content)
            else:
                self.json_resp(404, {"error": "settings.html not found"})

        elif self.path == "/stats/data":
            if not USAGE_LOG.exists():
                self.json_resp(200, {"events": [], "summary": {}})
                return
            events = []
            with open(USAGE_LOG, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try: events.append(json.loads(line))
                        except: pass
            # Build summary
            translate_events = [e for e in events if e.get("event") == "translate"]
            approve_events   = [e for e in events if e.get("event") == "approve"]
            api_events       = [e for e in events if e.get("event") == "api_response"]
            corrections      = [e for e in approve_events if e.get("was_correction")]
            total_input  = sum(e.get("input_tokens", 0) for e in api_events)
            total_output = sum(e.get("output_tokens", 0) for e in api_events)
            total_cache  = sum(e.get("cache_read", 0) for e in api_events)
            # Per-client breakdown
            clients = {}
            for e in translate_events:
                c = e.get("client", "base")
                clients[c] = clients.get(c, 0) + 1
            # Per-language breakdown
            langs = {}
            for e in translate_events:
                l = e.get("lang", "bs")
                langs[l] = langs.get(l, 0) + 1
            # Fuzzy hit rate
            with_fuzzy = sum(1 for e in translate_events if e.get("fuzzy_count", 0) > 0)
            self.json_resp(200, {
                "summary": {
                    "total_translations": len(translate_events),
                    "total_approvals": len(approve_events),
                    "total_corrections": len(corrections),
                    "correction_rate_pct": round(len(corrections)/max(len(approve_events),1)*100, 1),
                    "fuzzy_hit_rate_pct": round(with_fuzzy/max(len(translate_events),1)*100, 1),
                    "total_input_tokens": total_input,
                    "total_output_tokens": total_output,
                    "total_cache_tokens_saved": total_cache,
                    "by_client": clients,
                    "by_lang": langs,
                },
                "recent": events[-50:]  # last 50 events
            })

        elif self.path.startswith("/tm/browse"):
            from urllib.parse import urlparse, parse_qs
            qs = parse_qs(urlparse(self.path).query)
            lang     = qs.get("lang", ["bs"])[0]
            register = qs.get("register", ["vi"])[0]
            search   = qs.get("q", [""])[0].lower()
            page     = int(qs.get("page", ["1"])[0])
            per_page = 50
            tm       = load_tm(lang)
            entries  = list(tm.get(register, {}).items())
            if search:
                entries = [(s, t) for s, t in entries
                           if search in s.lower() or search in t.lower()]
            total   = len(entries)
            start   = (page - 1) * per_page
            page_entries = entries[start:start + per_page]
            self.json_resp(200, {
                "entries": [{"src": s, "tgt": t} for s, t in page_entries],
                "total": total, "page": page, "per_page": per_page,
                "pages": max(1, (total + per_page - 1) // per_page)
            })

        elif self.path.startswith("/tm/export"):
            from urllib.parse import urlparse, parse_qs
            qs = parse_qs(urlparse(self.path).query)
            lang     = qs.get("lang", ["bs"])[0]
            client   = qs.get("client", [None])[0]
            register = qs.get("register", [None])[0]
            try:
                tmx_bytes = tm_export_tmx(lang=lang, client=client, register=register)
                lk = lang_key(lang, client)
                fname = f"bcsflow_{lk}_{datetime.date.today().isoformat()}.tmx"
                self.send_response(200)
                self.send_header("Content-Type", "application/x-tmx+xml; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("Content-Length", str(len(tmx_bytes)))
                self.send_cors()
                self.end_headers()
                self.wfile.write(tmx_bytes)
            except Exception as e:
                self.json_resp(500, {"error": str(e)})

        elif self.path.startswith("/prompt/"):
            reg = self.path.split("/")[-1].lower()
            self.json_resp(200, {"prompt": load_prompt(reg), "register": reg})

        elif self.path in ("/tm-editor", "/tm-editor.html"):
            p = BASE_DIR / "tm-editor.html"
            if p.exists():
                content = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_cors()
                self.end_headers()
                self.wfile.write(content)
            else:
                self.json_resp(404, {"error": "tm-editor.html not found"})

        elif self.path in ("/qa", "/qa.html"):
            p = BASE_DIR / "qa.html"
            if p.exists():
                content = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_cors()
                self.end_headers()
                self.wfile.write(content)
            else:
                self.json_resp(404, {"error": "qa.html not found — copy it to your BCSFlow folder"})

        elif self.path in ("/subtitle", "/subtitle.html"):
            p = BASE_DIR / "subtitle.html"
            if p.exists():
                content = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_cors()
                self.end_headers()
                self.wfile.write(content)
            else:
                self.json_resp(404, {"error": "subtitle.html not found — copy it to your BCSFlow folder"})

        elif self.path == "/tm/fuzzy-test":
            # Debug endpoint: test fuzzy matching from browser
            self.json_resp(200, {"info": "POST to /tm/fuzzy with {source, register} to test"})

        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        try:
            payload = json.loads(self.rfile.read(length))
        except Exception:
            self.json_resp(400, {"error": "Invalid JSON"})
            return

        # ── Exact TM lookup ──
        if self.path == "/tm/lookup":
            hit = tm_lookup(payload.get("source", ""), payload.get("register", "ti"), payload.get("lang", "bs"), payload.get("client", None))
            self.json_resp(200, {"hit": hit is not None, "target": hit or ""})

        # ── Fuzzy TM lookup (debug / preview) ──
        elif self.path == "/tm/fuzzy":
            source   = payload.get("source", "")
            register = payload.get("register", "ti")
            lang     = payload.get("lang", "bs")
            matches  = tm_fuzzy(source, register, lang=lang)
            self.json_resp(200, {
                "count": len(matches),
                "matches": [{"source": s, "target": t, "score": round(sc, 3)}
                            for s, t, sc in matches]
            })

        # ── Approve string ──
        elif self.path == "/tm/approve":
            src  = payload.get("source", "").strip()
            tgt  = payload.get("target", "").strip()
            reg  = payload.get("register", "ti")
            lang = payload.get("lang", "bs")
            if not src or not tgt:
                self.json_resp(400, {"error": "source and target required"})
                return
            tm_add(src, tgt, reg, lang, payload.get("client", None))
            # Log: was this a correction (source already in TM) or new entry?
            existing = tm_lookup(src, reg, lang)
            was_correction = existing is not None and existing != tgt
            log_usage({
                "event": "approve",
                "lang": lang,
                "register": reg,
                "client": payload.get("client") or "base",
                "source_len": len(src),
                "was_correction": was_correction,
            })
            self.json_resp(200, {"saved": True, "stats": tm_stats_all()})

        # ── Bulk import ──
        elif self.path == "/pdf/extract":
            # Receive PDF, extract text, return it for use as reference material
            try:
                filename = payload.get("filename", "file.pdf")
                file_data = payload.get("data", "")
                import base64
                if "," in file_data:
                    file_data = file_data.split(",", 1)[1]
                pdf_bytes = base64.b64decode(file_data)

                try:
                    from pypdf import PdfReader
                except ImportError:
                    self.json_resp(500, {
                        "error": "pypdf not installed. Run: pip install pypdf"
                    })
                    return

                import io
                reader = PdfReader(io.BytesIO(pdf_bytes))
                pages_text = []
                for page in reader.pages:
                    try:
                        t = page.extract_text() or ""
                    except Exception:
                        t = ""
                    pages_text.append(t)

                full_text = "\n\n".join(pages_text).strip()
                page_count = len(reader.pages)
                char_count = len(full_text)

                print(f"  PDF extracted: {filename}, {page_count} pages, {char_count} chars")

                if char_count < 20:
                    self.json_resp(200, {
                        "text": full_text,
                        "pages": page_count,
                        "chars": char_count,
                        "warning": "Very little text extracted — this PDF may be scanned images without OCR text."
                    })
                else:
                    self.json_resp(200, {
                        "text": full_text,
                        "pages": page_count,
                        "chars": char_count
                    })
            except Exception as e:
                import traceback
                tb = traceback.format_exc()
                print(f"  PDF EXTRACT ERROR: {e}")
                print(tb)
                self.json_resp(500, {"error": str(e), "trace": tb})

        elif self.path == "/batch/translate":
            # Batch: translate all segments of an XLIFF file and return completed file
            try:
                import base64 as _b64, urllib.request as _ul, json as _j
                api_key   = payload.get("api_key", "") or CACHED_API_KEY
                file_data = payload.get("data", "")
                filename  = payload.get("filename", "file.xliff")
                lang      = payload.get("lang", "bs")
                register  = payload.get("register", "vi")
                client    = payload.get("client", None)
                delay_s   = 4  # rate limit delay

                if not api_key:
                    self.json_resp(400, {"error": "API key required"}); return

                if "," in file_data:
                    file_data = file_data.split(",", 1)[1]
                content_bytes = _b64.b64decode(file_data)

                segments = xliff_extract_segments(content_bytes)
                if not segments:
                    self.json_resp(400, {"error": "No segments found"}); return

                print(f"  Batch: {filename} — {len(segments)} segments, lang={lang}, client={client}")

                lk = lang_key(lang, client)
                base_prompt = load_prompt(register, lang, client)
                translations = {}
                tm_hits = 0
                api_calls = 0
                errors = 0

                for i, seg in enumerate(segments):
                    src = seg["source_text"]
                    # TM exact match first
                    hit = tm_lookup(src, register, lang, client)
                    if hit:
                        translations[str(i)] = hit
                        tm_hits += 1
                        continue
                    # API translation
                    try:
                        enriched, fuzzy_count = build_enriched_prompt(base_prompt, src, register, lang, client)
                        req_body = _j.dumps({
                            "model": MODEL,
                            "max_tokens": 1000,
                            "system": enriched,
                            "messages": [{"role": "user", "content": src}]
                        }).encode("utf-8")
                        req = urllib.request.Request(
                            "https://api.anthropic.com/v1/messages",
                            data=req_body,
                            headers={"Content-Type": "application/json",
                                     "x-api-key": api_key,
                                     "anthropic-version": "2023-06-01"},
                            method="POST"
                        )
                        time.sleep(delay_s)
                        with urllib.request.urlopen(req, timeout=30) as r:
                            resp = _j.loads(r.read())
                        out = (resp.get("content", [{}])[0].get("text", "") or "").strip()
                        if out:
                            translations[str(i)] = out
                            api_calls += 1
                        else:
                            errors += 1
                    except Exception as e:
                        print(f"    Batch error seg {i}: {e}")
                        errors += 1

                # Inject translations into file
                result_bytes = xliff_inject_translations(content_bytes, translations)
                encoded = _b64.b64encode(result_bytes).decode("utf-8")
                out_name = filename.rsplit(".", 1)[0] + "_translated.xliff"
                print(f"  Batch done: {tm_hits} TM hits, {api_calls} API, {errors} errors")
                self.json_resp(200, {
                    "data": encoded,
                    "filename": out_name,
                    "total": len(segments),
                    "tm_hits": tm_hits,
                    "api_calls": api_calls,
                    "errors": errors,
                })
            except Exception as e:
                import traceback
                self.json_resp(500, {"error": str(e), "trace": traceback.format_exc()})

        elif self.path == "/xliff/upload":
            # Receive XLIFF file, parse it, store in session, return segments
            try:
                filename = payload.get("filename", "file.xliff")
                file_data = payload.get("data", "")
                import base64
                if "," in file_data:
                    file_data = file_data.split(",", 1)[1]
                content_bytes = base64.b64decode(file_data)
                XLIFF_SESSION["original"] = content_bytes
                XLIFF_SESSION["filename"] = filename
                segments = xliff_extract_segments(content_bytes)
                XLIFF_SESSION["segments"] = segments
                print(f"  XLIFF uploaded: {filename}, {len(segments)} segments")
                self.json_resp(200, {"segments": segments, "count": len(segments)})
            except Exception as e:
                import traceback
                tb = traceback.format_exc()
                print(f"  XLIFF UPLOAD ERROR: {e}")
                print(tb)
                self.json_resp(500, {"error": str(e), "trace": tb})

        elif self.path == "/xliff/download":
            # Receive translations dict, inject into stored XLIFF, return file
            try:
                translations = payload.get("translations", {})
                print(f"  XLIFF download request: {len(translations)} translations")
                print(f"  Session original: {'SET' if XLIFF_SESSION['original'] else 'NONE'}")
                print(f"  Session filename: {XLIFF_SESSION['filename']!r}")
                if translations:
                    sample_ids = list(translations.keys())[:3]
                    print(f"  Sample IDs: {sample_ids}")
                    # Check if IDs exist in file
                    raw = XLIFF_SESSION['original'].decode('utf-8-sig') if XLIFF_SESSION['original'] else ''
                    for sid in sample_ids:
                        found = sid in raw
                        print(f"  ID '{sid[:20]}...' in file: {found}")
                if not XLIFF_SESSION["original"]:
                    self.json_resp(400, {"error": "No XLIFF file uploaded — session lost, please re-upload"})
                    return
                result_bytes = xliff_inject_translations(
                    XLIFF_SESSION["original"], translations
                )
                filename = XLIFF_SESSION["filename"].rsplit(".", 1)[0] + "_translated.xliff"
                import base64
                encoded = base64.b64encode(result_bytes).decode("utf-8")
                print(f"  XLIFF download: {filename}, {len(result_bytes)} bytes")
                self.json_resp(200, {"data": encoded, "filename": filename})
            except Exception as e:
                import traceback
                self.json_resp(500, {"error": str(e), "trace": traceback.format_exc()})

        elif self.path == "/subtitle/parse":
            # Parse SRT file, return segments with CPS/CPL analysis
            try:
                import base64, re as _re
                file_data = payload.get("data", "")
                if "," in file_data:
                    file_data = file_data.split(",", 1)[1]
                raw = base64.b64decode(file_data).decode("utf-8-sig", errors="replace")

                def _parse_time(ts):
                    ts = ts.replace(',', '.')
                    parts = ts.split(':')
                    h, m = int(parts[0]), int(parts[1])
                    s_ms = parts[2].split('.')
                    s = int(s_ms[0])
                    ms = int(s_ms[1]) if len(s_ms) > 1 else 0
                    return h*3600 + m*60 + s + ms/1000

                def _visible(text):
                    return len(_re.sub(r'<[^>]+>', '', text).replace('\n', ''))

                blocks = _re.split(r'\n\n+', raw.strip())
                segments = []
                for block in blocks:
                    lines = block.strip().split('\n')
                    if len(lines) < 3: continue
                    try: seg_id = int(lines[0].strip())
                    except: continue
                    tm = _re.match(
                        r'(\d{2}:\d{2}:\d{2}[,\.]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[,\.]\d{3})',
                        lines[1]
                    )
                    if not tm: continue
                    start_s = _parse_time(tm.group(1))
                    end_s   = _parse_time(tm.group(2))
                    dur     = max(end_s - start_s, 0.001)
                    text    = '\n'.join(lines[2:])
                    vis     = _visible(text)
                    cps     = round(vis / dur, 1)
                    cpl     = max((len(_re.sub(r'<[^>]+>', '', l)) for l in text.split('\n')), default=0)
                    dual    = text.strip().startswith('-') and '\n-' in text
                    status  = "error" if cps >= 23 else "warning" if cps > 17 else "ok"
                    segments.append({
                        "id": seg_id,
                        "start": tm.group(1),
                        "end":   tm.group(2),
                        "duration": round(dur, 3),
                        "text": text,
                        "cps": cps,
                        "cpl": cpl,
                        "lines": len(text.split('\n')),
                        "dual": dual,
                        "cps_status": status,
                    })

                over23  = sum(1 for s in segments if s["cps"] >= 23)
                over17  = sum(1 for s in segments if 17 < s["cps"] < 23)
                pct_over = round(over23 / len(segments) * 100, 1) if segments else 0
                print(f"  SRT parsed: {len(segments)} segments, {over23} ≥23 CPS ({pct_over}%), {over17} in 17-23 band")
                self.json_resp(200, {
                    "segments": segments,
                    "total": len(segments),
                    "over23": over23,
                    "over17": over17,
                    "pct_over23": pct_over,
                })
            except Exception as e:
                import traceback
                self.json_resp(500, {"error": str(e), "trace": traceback.format_exc()})

        elif self.path == "/subtitle/run":
            # Post-edit subtitle segments using subtitle prompt
            try:
                import urllib.request as _urllib, json as _json, base64, re as _re
                api_key   = payload.get("api_key", "")
                segments  = payload.get("segments", [])
                lang      = payload.get("lang", "hr")
                batch_sz  = 15

                if not api_key:
                    self.json_resp(400, {"error": "API key required"}); return

                # Load subtitle prompt
                prompt_path = BASE_DIR / "prompts" / f"prompt_{lang}_vi_subtitles.txt"
                if not prompt_path.exists():
                    prompt_path = BASE_DIR / f"prompt_{lang}_vi_subtitles.txt"
                if prompt_path.exists():
                    sys_prompt = prompt_path.read_text(encoding="utf-8")
                else:
                    self.json_resp(404, {"error": f"Subtitle prompt not found: {prompt_path}"}); return

                results = []
                for batch_start in range(0, len(segments), batch_sz):
                    batch = segments[batch_start:batch_start + batch_sz]
                    batch_text = ""
                    for seg in batch:
                        batch_text += f'[{seg["id"]}] {seg["start"]} --> {seg["end"]}\n'
                        if seg.get("src"): batch_text += f'EN: {seg["src"]}\n'
                        batch_text += f'HR: {seg["text"]}\n\n'

                    req_body = _json.dumps({
                        "model": "claude-sonnet-4-6",
                        "max_tokens": 3000,
                        "system": sys_prompt,
                        "messages": [{"role": "user", "content":
                            "Post-edit each segment below. Return ONLY the corrected subtitle text for each, "
                            "in the format [ID] corrected text. Preserve all line breaks (\\n). "
                            "Do not add any explanation.\n\n" + batch_text
                        }]
                    }).encode("utf-8")

                    req = _urllib.Request(
                        "https://api.anthropic.com/v1/messages",
                        data=req_body,
                        headers={
                            "Content-Type": "application/json",
                            "x-api-key": api_key,
                            "anthropic-version": "2023-06-01",
                        },
                        method="POST"
                    )
                    with _urllib.urlopen(req, timeout=120) as resp:
                        resp_data = _json.loads(resp.read())

                    raw_out = resp_data["content"][0]["text"].strip()

                    # Parse [ID] result lines
                    seg_map = {s["id"]: s for s in batch}
                    for match in _re.finditer(r'\[(\d+)\]\s*(.*?)(?=\[\d+\]|\Z)', raw_out, _re.DOTALL):
                        seg_id = int(match.group(1))
                        corrected = match.group(2).strip()
                        if seg_id in seg_map:
                            orig = seg_map[seg_id]
                            results.append({
                                "id": seg_id,
                                "start": orig["start"],
                                "end": orig["end"],
                                "original": orig["text"],
                                "corrected": corrected,
                                "changed": corrected != orig["text"],
                            })

                    print(f"  Subtitle batch {batch_start//batch_sz + 1}: {len(batch)} segments")

                self.json_resp(200, {"results": results, "total": len(results)})
            except Exception as e:
                import traceback
                self.json_resp(500, {"error": str(e), "trace": traceback.format_exc()})

        elif self.path == "/qa/run":
            try:
                api_key    = payload.get("api_key", "")
                segments   = payload.get("segments", [])  # [{id, src, tgt}, ...]
                batch_size = 20  # process in batches of 20

                if not api_key:
                    self.json_resp(400, {"error": "API key required"}); return
                if not segments:
                    self.json_resp(400, {"error": "No segments provided"}); return

                qa_prompt = """You are a professional Bosnian (bs-BA) language reviewer. Review translated segments from an adult hobby drawing instruction book and return a JSON assessment.

CHECK EACH SEGMENT FOR:
1. Croatian forms: točka(→tačka) | promatrač(→posmatrač) | gledatelj(→posmatrač) | utjecaj(→uticaj) | narančasta(→narandžasta) | četkica(→kist) | kut(→ugao) | postupno(→postepeno) | krajolik(→pejzaž) | prijelaz(→prelaz)
2. Serbian forms: treba da+verb(→trebati+inf) | stvoriće/etc(→stvorit će) | sjenčenje(→sjenčanje) | eksperimentišite(→eksperimentirajte)
3. Wrong terms: fokusna tačka(→žarišna tačka) | stumf/razmazivač(→štapić za sjenčanje) | stippling left in English(→tačkanje) | dodajte sjenu when meaning shading(→dodajte sjenčanje) | četkica(→kist) | zdjeličast(→zdjelast)
4. Grammar: Vi register imperatives (Nacrtajte not nacrtaj) | gender agreement | wrong forms (vanjski latici→vanjske latice, cvijeti→cvijeta)
5. Unnatural phrasing: literal calques like "čudno izgledajući"(→neobičan) | unnecessary possessives | X-looking constructions
6. Consistency: same English term must produce same Bosnian term across all segments

RETURN ONLY valid JSON, no other text:
{"segments":[{"id":1,"status":"ok","issues":[],"corrected":null},...],
"consistency_issues":["description if any"],"summary":{"total":N,"ok":N,"warnings":N,"errors":N}}

status: "ok"=no issues | "warning"=minor/stylistic | "error"=must fix
corrected: full corrected translation when status != ok, otherwise null"""

                import urllib.request as _urllib
                import json as _json

                all_results = []
                consistency_issues = []

                for batch_start in range(0, len(segments), batch_size):
                    batch = segments[batch_start:batch_start + batch_size]

                    batch_text = ""
                    for seg in batch:
                        batch_text += f'Segment {seg["id"]}:\n'
                        batch_text += f'EN: {seg["src"]}\n'
                        batch_text += f'BS: {seg["tgt"]}\n\n'

                    try:
                        req_body = _json.dumps({
                            "model": "claude-sonnet-4-6",
                            "max_tokens": 4000,
                            "system": qa_prompt,
                            "messages": [{"role": "user", "content": batch_text}]
                        }).encode("utf-8")

                        req = _urllib.Request(
                            "https://api.anthropic.com/v1/messages",
                            data=req_body,
                            headers={
                                "Content-Type": "application/json",
                                "x-api-key": api_key,
                                "anthropic-version": "2023-06-01",
                            },
                            method="POST"
                        )
                        with _urllib.urlopen(req, timeout=120) as resp:
                            resp_data = _json.loads(resp.read())

                        raw = resp_data["content"][0]["text"].strip()
                        if raw.startswith("```"):
                            raw = raw.split("\n", 1)[1].rsplit("```", 1)[0].strip()
                        batch_result = _json.loads(raw)
                        all_results.extend(batch_result.get("segments", []))
                        consistency_issues.extend(batch_result.get("consistency_issues", []))
                        print(f"  QA batch {batch_start//batch_size + 1}: {len(batch)} segments reviewed")
                    except Exception as e:
                        print(f"  QA batch error: {e}")
                        for seg in batch:
                            all_results.append({
                                "id": seg["id"],
                                "status": "warning",
                                "issues": [f"Review failed: {str(e)}"],
                                "corrected": None
                            })

                ok       = sum(1 for s in all_results if s.get("status") == "ok")
                warnings = sum(1 for s in all_results if s.get("status") == "warning")
                errors   = sum(1 for s in all_results if s.get("status") == "error")

                self.json_resp(200, {
                    "segments": all_results,
                    "consistency_issues": consistency_issues,
                    "summary": {"total": len(all_results), "ok": ok, "warnings": warnings, "errors": errors}
                })
            except Exception as e:
                import traceback
                self.json_resp(500, {"error": str(e), "trace": traceback.format_exc()})

        elif self.path == "/stats/clear":
            try:
                if USAGE_LOG.exists():
                    USAGE_LOG.unlink()
                self.json_resp(200, {"cleared": True})
            except Exception as e:
                self.json_resp(500, {"error": str(e)})

        elif self.path == "/clients/save":
            cid = payload.get("id", "").strip().lower().replace(" ", "_")
            cfg = payload.get("config", {})
            if not cid:
                self.json_resp(400, {"error": "client id required"}); return
            clients = load_clients()
            clients[cid] = cfg
            save_clients(clients)
            reload_client_prompts()
            lang = cfg.get("lang", "bs")
            pvi  = cfg.get("prompt_vi", "")
            if pvi:
                prompt_path = BASE_DIR / "prompts" / pvi
                if not prompt_path.exists():
                    base_prompt = PROMPTS.get(lang, {}).get("vi_slim") or PROMPTS.get("bs", {}).get("vi_slim")
                    if base_prompt and base_prompt.exists():
                        import shutil
                        shutil.copy(base_prompt, prompt_path)
                        print(f"  Created prompt: {pvi}")
            print(f"  Client saved: {cid} — {cfg.get('name','')}")
            self.json_resp(200, {"saved": True, "id": cid, "clients": load_clients()})

        elif self.path == "/clients/delete":
            cid = payload.get("id", "").strip()
            if not cid:
                self.json_resp(400, {"error": "id required"}); return
            clients = load_clients()
            existed = cid in clients
            if existed:
                del clients[cid]
                save_clients(clients)
                reload_client_prompts()
            self.json_resp(200, {"deleted": existed, "clients": load_clients()})

            # Rebuild a prompt from YAML source files using prompt_assembler.py
            register = payload.get("register", "vi")
            client   = payload.get("client", None)
            try:
                import subprocess, sys
                assembler = BASE_DIR / "prompt_assembler.py"
                if not assembler.exists():
                    self.json_resp(404, {"error": "prompt_assembler.py not found"}); return
                cmd = [sys.executable, str(assembler), "--register", register]
                if client and client not in ("base", "vozoplus"):
                    cmd += ["--client", client]
                result = subprocess.run(
                    cmd, cwd=str(BASE_DIR),
                    capture_output=True, text=True, timeout=30
                )
                if result.returncode != 0:
                    self.json_resp(500, {
                        "error": result.stderr or "Assembler failed",
                        "stdout": result.stdout
                    }); return
                # Reload prompts into memory
                for key in list(PROMPTS.keys()):
                    for reg_key, path in PROMPTS[key].items():
                        if path.exists():
                            pass  # paths are re-read on each request, no cache to clear
                print(f"  Prompt rebuilt: register={register} client={client}")
                self.json_resp(200, {
                    "rebuilt": True,
                    "register": register,
                    "client": client,
                    "output": result.stdout[-500:] if result.stdout else ""
                })
            except subprocess.TimeoutExpired:
                self.json_resp(500, {"error": "Assembler timed out"})
            except Exception as e:
                self.json_resp(500, {"error": str(e)})

        elif self.path == "/prompt/add-rule":
            # Add a NEVER rule to the active prompt file
            old_word = payload.get("old", "").strip()
            new_word = payload.get("new", "").strip()
            lang     = payload.get("lang", "bs")
            client   = payload.get("client", None)
            register = payload.get("register", "vi")
            if not old_word or not new_word:
                self.json_resp(400, {"error": "old and new required"}); return
            try:
                lk = lang_key(lang, client)
                # Find the right prompt file
                prompt_key = f"{register}_drawing" if (client and "drawing" in client.lower()) else register
                prompt_file = PROMPTS.get(lk, PROMPTS.get("bs", {})).get(prompt_key)
                if not prompt_file or not prompt_file.exists():
                    prompt_file = PROMPTS.get("bs", {}).get(register)
                if not prompt_file or not prompt_file.exists():
                    self.json_resp(404, {"error": f"Prompt file not found for {lk}/{register}"}); return
                content = prompt_file.read_text(encoding="utf-8")
                # Build the new rule line
                new_rule = f"   {old_word} → {new_word}  [auto-detected correction, added {datetime.date.today()}]"
                # Insert into the NEVER list section if it exists, else append before TASK
                if "# HARD RULES" in content:
                    # Find last NEVER entry and add after it
                    lines = content.split("\n")
                    insert_at = None
                    for idx2, line in enumerate(lines):
                        if "→" in line and ("[NEVER" in line or "never" in line.lower()):
                            insert_at = idx2
                    if insert_at is not None:
                        lines.insert(insert_at + 1, new_rule)
                        content = "\n".join(lines)
                    else:
                        content = content.replace("# TASK", new_rule + "\n\n# TASK", 1)
                else:
                    content = content.replace("# TASK", new_rule + "\n\n# TASK", 1)
                save_prompt_with_version(prompt_file, content)
                print(f"  Rule added to {prompt_file.name}: {old_word!r} → {new_word!r}")
                self.json_resp(200, {"saved": True, "file": prompt_file.name, "rule": new_rule.strip()})
            except Exception as e:
                self.json_resp(500, {"error": str(e)})

        elif self.path == "/prompt/versions":
            lang     = payload.get("lang", "bs")
            register = payload.get("register", "vi")
            client   = payload.get("client", None)
            try:
                lk = lang_key(lang, client)
                lang_prompts = PROMPTS.get(lk) or PROMPTS.get(lang_key(lang)) or PROMPTS["bs"]
                path = lang_prompts.get(register.lower())
                if not path:
                    self.json_resp(404, {"error": "prompt not found"}); return
                versions = list_prompt_versions(path)
                current_preview = path.read_text(encoding="utf-8")[:120].replace("\n", " ") if path.exists() else ""
                self.json_resp(200, {"versions": versions, "current_preview": current_preview, "file": path.name})
            except Exception as e:
                self.json_resp(500, {"error": str(e)})

        elif self.path == "/prompt/restore":
            lang     = payload.get("lang", "bs")
            register = payload.get("register", "vi")
            client   = payload.get("client", None)
            version  = int(payload.get("version", 1))
            try:
                lk = lang_key(lang, client)
                lang_prompts = PROMPTS.get(lk) or PROMPTS.get(lang_key(lang)) or PROMPTS["bs"]
                path = lang_prompts.get(register.lower())
                if not path:
                    self.json_resp(404, {"error": "prompt not found"}); return
                versions_dir = path.parent / "versions"
                vpath = versions_dir / f"{path.stem}.v{version}{path.suffix}"
                if not vpath.exists():
                    self.json_resp(404, {"error": f"Version {version} not found"}); return
                restored = vpath.read_text(encoding="utf-8")
                # Save current as backup before restoring
                save_prompt_with_version(path, restored)
                print(f"  Prompt restored: {path.name} ← v{version}")
                self.json_resp(200, {"restored": True, "version": version, "file": path.name})
            except Exception as e:
                self.json_resp(500, {"error": str(e)})

        elif self.path == "/tm/replace":
            # Bulk find-and-replace in TM target strings
            old_text = payload.get("old", "")
            new_text = payload.get("new", "")
            lang     = payload.get("lang", "bs")
            register = payload.get("register", None)  # None = both
            if not old_text:
                self.json_resp(400, {"error": "old text required"}); return
            tm = load_tm(lang)
            changed = 0
            regs = [register] if register in ("ti", "vi") else ["ti", "vi"]
            for reg in regs:
                for src in list(tm.get(reg, {}).keys()):
                    tgt = tm[reg][src]
                    new_tgt = tgt.replace(old_text, new_text)
                    if new_tgt != tgt:
                        tm[reg][src] = new_tgt
                        changed += 1
            if changed:
                save_tm(tm, lang)
            print(f"  TM replace: {old_text!r} → {new_text!r} — {changed} entries changed")
            self.json_resp(200, {"changed": changed, "stats": tm_stats_all()})

        elif self.path == "/tm/delete":
            src  = payload.get("source", "").strip()
            reg  = payload.get("register", "vi")
            lang = payload.get("lang", "bs")
            if not src:
                self.json_resp(400, {"error": "source required"}); return
            tm = load_tm(lang)
            deleted = False
            if reg in tm and src in tm[reg]:
                del tm[reg][src]
                save_tm(tm, lang)
                deleted = True
            self.json_resp(200, {"deleted": deleted, "stats": tm_stats_all()})

        elif self.path == "/tm/edit":
            # Edit a single entry: change source or target
            src      = payload.get("source", "").strip()
            new_src  = payload.get("new_source", "").strip()
            new_tgt  = payload.get("new_target", "").strip()
            reg      = payload.get("register", "vi")
            lang     = payload.get("lang", "bs")
            if not src:
                self.json_resp(400, {"error": "source required"}); return
            tm = load_tm(lang)
            if reg not in tm or src not in tm[reg]:
                self.json_resp(404, {"error": "entry not found"}); return
            old_tgt = tm[reg][src]
            del tm[reg][src]
            final_src = new_src if new_src else src
            final_tgt = new_tgt if new_tgt else old_tgt
            tm[reg][final_src] = final_tgt
            save_tm(tm, lang)
            self.json_resp(200, {"saved": True, "src": final_src, "tgt": final_tgt})

        elif self.path == "/spellcheck":
            # Pattern-based error checker — catches Croatian/Serbian forms and known wrong terms
            # Works offline, no spell library needed
            texts  = payload.get("texts", [])   # list of translated strings
            lang   = payload.get("lang", "bs")
            import re as _re

            # Error patterns: (pattern_regex, correction_hint, category, severity)
            BS_PATTERNS = [
                # Croatian forms — errors
                (r'\btočk\w*', 'tačka/tačke/tačkama…', 'Croatian form', 'error'),
                (r'\bpromatrač\w*', 'posmatrač…', 'Croatian form', 'error'),
                (r'\bgledatelj\w*', 'posmatrač…', 'Croatian form', 'error'),
                (r'\butjecaj\w*', 'uticaj…', 'Croatian form', 'error'),
                (r'\bnarančast\w*', 'narandžast…', 'Croatian form', 'error'),
                (r'\bčetkic\w*', 'kist…', 'Croatian form', 'error'),
                (r'\bkut\b', 'ugao', 'Croatian form', 'error'),
                (r'\bkutov\w*', 'uglovi…', 'Croatian form', 'error'),
                (r'\bkrajolik\w*', 'pejzaž…', 'Croatian form', 'error'),
                (r'\bkrajobrazi\w*', 'pejzaži…', 'Croatian form', 'error'),
                (r'\bprijelaz\w*', 'prelaz…', 'Croatian form', 'error'),
                (r'\bzdjeličast\w*', 'zdjelast', 'Croatian form', 'error'),
                (r'\bpostupno\b', 'postepeno', 'Croatian form', 'error'),
                # Serbian forms — errors
                (r'\btreba da\b', 'trebati+inf', 'Serbian construction', 'error'),
                (r'\bsjenčenj\w*', 'sjenčanje', 'Wrong verbal noun', 'error'),
                (r'\b\w+iće\b', 'stvorit će / dobit će…', 'Serbian future tense', 'error'),
                (r'\beksperimentiš\w*', 'eksperimentirajte', 'Serbian verb form', 'error'),
                (r'\bprogresivno\b', 'postepeno', 'Serbian/calque', 'warning'),
                # Wrong terminology
                (r'\bfokusna tačka\b', 'žarišna tačka', 'Wrong term', 'error'),
                (r'\bstumf\b', 'štapić za sjenčanje', 'Wrong term', 'error'),
                (r'\bkalk papir\b', 'paus papir', 'Wrong term', 'error'),
                (r'\bdaska za crtanje\b', 'podloga za crtanje', 'Wrong term', 'warning'),
                # ti/vi mixing (catching ti imperatives in vi register)
            ]
            HR_PATTERNS = [
                (r'\btačk\w*', 'točka/točke…', 'Bosnian form in hr-HR', 'warning'),
                (r'\bposmatrač\w*', 'promatrač…', 'Bosnian form in hr-HR', 'warning'),
                (r'\buticaj\w*', 'utjecaj…', 'Bosnian form in hr-HR', 'warning'),
                (r'\bnarandžast\w*', 'narančast…', 'Bosnian form in hr-HR', 'warning'),
            ]

            patterns = BS_PATTERNS if lang == 'bs' else HR_PATTERNS
            results = []
            for i, text in enumerate(texts):
                if not text: continue
                issues = []
                for pat, hint, cat, sev in patterns:
                    m = _re.search(pat, text, _re.IGNORECASE)
                    if m:
                        issues.append({
                            "match": m.group(0),
                            "hint": hint,
                            "category": cat,
                            "severity": sev,
                            "pos": m.start()
                        })
                if issues:
                    results.append({"index": i, "text": text, "issues": issues})

            self.json_resp(200, {
                "checked": len(texts),
                "flagged": len(results),
                "results": results
            })

        elif self.path == "/tm/import-tmx":
            # Robust TMX importer — handles Trados, memoQ, OmegaT, generic TMX
            try:
                import base64 as _b64
                import xml.etree.ElementTree as _ET
                import re as _re

                file_data = payload.get("data", "")
                lang      = payload.get("lang", "bs")
                register  = payload.get("register", "vi")
                if "," in file_data:
                    file_data = file_data.split(",", 1)[1]
                tmx_bytes = _b64.b64decode(file_data)

                # Try multiple encodings
                tmx_text = None
                for enc in ("utf-8-sig", "utf-8", "utf-16", "cp1250", "cp1252", "iso-8859-2"):
                    try:
                        tmx_text = tmx_bytes.decode(enc)
                        break
                    except Exception:
                        continue
                if tmx_text is None:
                    self.json_resp(400, {"error": "Cannot decode TMX file — unknown encoding"}); return

                # Normalise XML declaration encoding so ET can parse
                tmx_text = _re.sub(r'encoding=["\'][^"\']+["\']', 'encoding="utf-8"', tmx_text, count=1)
                root = _ET.fromstring(tmx_text.encode("utf-8"))

                # Detect source language
                header = root.find("header")
                src_lang_attr = (header.get("srclang", "") if header is not None else "").upper()

                # Language code normalisation map — Trados uses many variants
                BS_CODES  = {"BS", "BS-BA", "BS-LATN", "BS-LATN-BA", "BSH", "BOS", "HBS", "SH", "SH-B2", "SHB2"}
                HR_CODES  = {"HR", "HR-HR", "HRV", "CROATIAN"}
                SR_CODES  = {"SR", "SR-RS", "SR-CYRL", "SR-LATN", "SRP", "SRB"}
                EN_CODES  = {"EN", "EN-US", "EN-GB", "ENG", "ENGLISH"}

                def normalise_lang(code):
                    c = code.upper().replace("_", "-")
                    if c in BS_CODES: return "bs"
                    if c in HR_CODES: return "hr"
                    if c in SR_CODES: return "sr"
                    if c in EN_CODES: return "en"
                    return c.lower()

                target_lang = lang  # use the user-selected language

                tus = root.findall(".//tu")
                pairs = {}
                skipped_no_match = 0
                skipped_identical = 0
                skipped_empty = 0

                for tu in tus:
                    tuvs = tu.findall("tuv")
                    if len(tuvs) < 2:
                        continue

                    src_seg = None
                    tgt_seg = None

                    for tuv in tuvs:
                        # Get language code from xml:lang or lang attribute
                        lcode = (tuv.get("{http://www.w3.org/XML/1998/namespace}lang")
                                 or tuv.get("xml:lang")
                                 or tuv.get("lang", "")).strip()
                        norm = normalise_lang(lcode)
                        seg = tuv.find("seg")
                        if seg is None:
                            continue
                        # Extract text from seg (may have inline tags)
                        text = "".join(seg.itertext()).strip()
                        if not text:
                            continue
                        if norm == "en":
                            src_seg = text
                        elif norm == target_lang:
                            tgt_seg = text

                    if not src_seg or not tgt_seg:
                        skipped_no_match += 1
                        continue
                    if src_seg == tgt_seg:
                        skipped_identical += 1
                        continue
                    if len(src_seg) < 2 or len(tgt_seg) < 2:
                        skipped_empty += 1
                        continue

                    # Normalise whitespace
                    src_seg = " ".join(src_seg.split())
                    tgt_seg = " ".join(tgt_seg.split())
                    pairs[src_seg] = tgt_seg

                if not pairs:
                    self.json_resp(200, {
                        "imported": 0,
                        "skipped_no_match": skipped_no_match,
                        "skipped_identical": skipped_identical,
                        "message": f"No matching pairs found. TUs={len(tus)}, "
                                   f"no_match={skipped_no_match}. "
                                   f"Check language codes in your TMX match lang={lang}."
                    }); return

                # Import into TM
                tm = load_tm(lang)
                if register not in tm:
                    tm[register] = {}
                added = 0
                updated = 0
                for src, tgt in pairs.items():
                    if src in tm[register]:
                        if tm[register][src] != tgt:
                            tm[register][src] = tgt
                            updated += 1
                    else:
                        tm[register][src] = tgt
                        added += 1
                save_tm(tm, lang)
                print(f"  TMX import: {added} new, {updated} updated, "
                      f"{skipped_no_match} no match, {skipped_identical} identical")
                self.json_resp(200, {
                    "imported": added + updated,
                    "added": added,
                    "updated": updated,
                    "skipped_no_match": skipped_no_match,
                    "skipped_identical": skipped_identical,
                    "total_tus": len(tus),
                    "stats": tm_stats_all()
                })
            except Exception as e:
                import traceback
                self.json_resp(500, {"error": str(e), "trace": traceback.format_exc()})

        elif self.path == "/tm/bulk":
            entries = payload.get("entries", {})
            reg     = payload.get("register", "ti")
            lang    = payload.get("lang", "bs")
            tm      = load_tm(lang)
            if reg not in tm:
                tm[reg] = {}
            count = 0
            for src_s, tgt_s in entries.items():
                if src_s and tgt_s:
                    tm[reg][src_s.strip()] = tgt_s.strip()
                    count += 1
            save_tm(tm, lang)
            self.json_resp(200, {"imported": count, "stats": tm_stats_all()})

        # ── Translate via API (with fuzzy injection) ──
        elif self.path == "/api":
            api_key  = payload.get("api_key", "")
            if not api_key:
                self.json_resp(400, {"error": "No API key"})
                return

            register = payload.get("register", "ti")
            lang     = payload.get("lang", "bs")
            client   = payload.get("client", None)
            source   = ""
            messages = payload.get("messages", [])
            if messages:
                source = messages[0].get("content", "")

            # Load base prompt (client-specific if available)
            base_prompt = payload.get("system", "") or load_prompt(register, lang, client)

            # Inject fuzzy matches (merges client + base TM)
            enriched_prompt, fuzzy_count = build_enriched_prompt(
                base_prompt, source, register, lang, client
            )

            if fuzzy_count > 0:
                print(f"  Fuzzy: injected {fuzzy_count} TM examples for: {source[:50]!r}")

            # Log usage event
            log_usage({
                "event": "translate",
                "lang": lang,
                "register": register,
                "client": client or "base",
                "source_len": len(source),
                "source_words": len(source.split()),
                "fuzzy_count": fuzzy_count,
                "fuzzy_top": round(getattr(build_enriched_prompt, "_last_top_score", 0), 3),
            })

            # Inject project reference material + surrounding segment context
            reference        = payload.get("reference", "")
            context_before   = payload.get("context_before", "")
            context_after    = payload.get("context_after", "")
            prev_translations = payload.get("prev_translations", [])

            # Flow context: previous translated segments for continuity
            flow_block = ""
            if prev_translations:
                flow_block = "\n\n# PREVIOUS SEGMENTS — match terminology, register and flow\n"
                for pt in prev_translations[-2:]:  # last 2 only
                    flow_block += f"EN: {pt.get('src','')}\n"
                    flow_block += f"BS: {pt.get('tgt','')}\n"
                flow_block += "\n"

            context_block = ""
            if context_before or context_after:
                context_block += "\n# SURROUNDING SOURCE SEGMENTS (for disambiguation only)\n"
                if context_before:
                    context_block += f"Previous: {context_before}\n"
                context_block += "→ TRANSLATE THIS:\n"
                if context_after:
                    context_block += f"Next: {context_after}\n"
                context_block += "\nIMPORTANT: If the previous segment is a heading like \"Don't\" or \"Avoid\", the target segment is something to AVOID. Translate the negation accordingly.\n"

            reference_block = ""
            if reference and reference.strip():
                ref_clean = reference.strip()[:4000]
                reference_block = f"\n\n# PROJECT REFERENCE MATERIAL (context only — do not translate)\n{ref_clean}\n"

            if flow_block or context_block or reference_block:
                enriched_prompt = enriched_prompt + reference_block + flow_block + context_block

            # Split prompt: cacheable base + dynamic fuzzy block
            # Cache marker: everything before # SIMILAR APPROVED TRANSLATIONS
            # is stable and gets cached. Fuzzy examples change per call.
            cache_marker = "# SIMILAR APPROVED TRANSLATIONS"
            if cache_marker in enriched_prompt:
                static_part  = enriched_prompt[:enriched_prompt.index(cache_marker)].rstrip()
                dynamic_part = enriched_prompt[enriched_prompt.index(cache_marker):]
                system_blocks = [
                    {
                        "type": "text",
                        "text": static_part,
                        "cache_control": {"type": "ephemeral"}
                    },
                    {
                        "type": "text",
                        "text": dynamic_part
                    }
                ]
            else:
                # No fuzzy block — cache the whole prompt
                system_blocks = [
                    {
                        "type": "text",
                        "text": enriched_prompt,
                        "cache_control": {"type": "ephemeral"}
                    }
                ]

            body = json.dumps({
                "model": MODEL,
                "max_tokens": 1000,
                "system": system_blocks,
                "messages": messages
            }).encode("utf-8")

            req = urllib.request.Request(
                "https://api.anthropic.com/v1/messages",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "anthropic-beta": "prompt-caching-2024-07-31"
                },
                method="POST"
            )
            try:
                time.sleep(4)
                with urllib.request.urlopen(req, timeout=30) as r:
                    result = r.read()
                # Log cache hit/miss and inject fuzzy metadata into response
                try:
                    resp_data = json.loads(result)
                    usage = resp_data.get("usage", {})
                    cache_read  = usage.get("cache_read_input_tokens", 0)
                    cache_write = usage.get("cache_creation_input_tokens", 0)
                    input_tokens = usage.get("input_tokens", 0)
                    output_tokens = usage.get("output_tokens", 0)
                    if cache_read > 0:
                        print(f"  Cache HIT  — saved {cache_read} tokens")
                    elif cache_write > 0:
                        print(f"  Cache WRITE — stored {cache_write} tokens")
                    # Update usage log with token counts
                    log_usage({
                        "event": "api_response",
                        "lang": lang,
                        "register": register,
                        "client": client or "base",
                        "input_tokens": input_tokens,
                        "output_tokens": output_tokens,
                        "cache_read": cache_read,
                        "cache_write": cache_write,
                        "fuzzy_count": fuzzy_count,
                    })
                    # Inject fuzzy metadata so browser can compute confidence score
                    resp_data["_bcsflow"] = {
                        "fuzzy_count": fuzzy_count,
                        "fuzzy_top_score": getattr(build_enriched_prompt, "_last_top_score", 0),
                        "source_words": len(source.split()),
                        "source_len": len(source),
                    }
                    result = json.dumps(resp_data).encode("utf-8")
                except Exception:
                    pass
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_cors()
                self.end_headers()
                self.wfile.write(result)
            except urllib.error.HTTPError as e:
                self.send_response(e.code)
                self.send_header("Content-Type", "application/json")
                self.send_cors()
                self.end_headers()
                self.wfile.write(e.read())
            except Exception as e:
                self.json_resp(503, {"error": str(e)})

        else:
            self.send_response(404)
            self.end_headers()


# ── STARTUP ───────────────────────────────────────────────────────────────────

def main():
    print()
    print("  BCSFlow — bs-BA / hr-HR / sr-RS Localization Pipeline")
    print(f"  Folder    : {BASE_DIR}")
    print(f"  App       : {'[ok]' if (BASE_DIR / APP_FILE).exists() else '[MISSING]'}")
    print(f"  bs-BA ti  : {'[ok]' if PROMPTS['bs']['ti_slim'].exists() else '[MISSING]'}")
    print(f"  bs-BA vi  : {'[ok]' if PROMPTS['bs']['vi_slim'].exists() else '[MISSING]'}")
    print(f"  hr-HR ti  : {'[ok]' if PROMPTS['hr']['ti_slim'].exists() else '[MISSING]'}")
    print(f"  hr-HR vi  : {'[ok]' if PROMPTS['hr']['vi_slim'].exists() else '[MISSING]'}")
    all_stats = tm_stats_all()
    print(f"  TM bs-BA  : ti={all_stats['bs']['ti']}  vi={all_stats['bs']['vi']}  total={all_stats['bs']['total']}")
    print(f"  TM hr-HR  : ti={all_stats['hr']['ti']}  vi={all_stats['hr']['vi']}  total={all_stats['hr']['total']}")
    print(f"  Fuzzy     : top {FUZZY_COUNT} matches, min score {FUZZY_MIN_SCORE}")
    print(f"  Caching   : enabled (ephemeral, 5 min TTL)")
    print()
    print(f"  http://localhost:{PORT}")
    print(f"  Ctrl+C to stop.")
    print()
    server = http.server.HTTPServer(("localhost", PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped.")

if __name__ == "__main__":
    main()
