#!/usr/bin/env python3
"""
xliff_translate.py — BCSFlow XLIFF roundtrip
================================================
Reads an XLIFF 1.2 file, translates all untranslated strings
through BCSFlow (running on localhost:8765), and writes
a completed XLIFF ready to upload back to Crowdin / Phrase / Lokalise.

Usage:
    python xliff_translate.py input.xliff [options]

Options:
    --register  ti or vi (default: vi)
    --output    output filename (default: input_translated.xliff)
    --delay     seconds between API calls (default: 4)
    --retries   retries on failure (default: 3)
    --force     re-translate already translated strings too

Examples:
    python xliff_translate.py batch-11.xliff
    python xliff_translate.py batch-11.xliff --register ti --output batch-11-bs.xliff
    python xliff_translate.py batch-11.xliff --force  # re-translate everything
"""

import argparse
import json
import re
import sys
import time
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime

# ── CONFIG ──────────────────────────────────────────────────────────────────

SERVER_URL   = "http://localhost:8765"
XLIFF_NS     = "urn:oasis:names:tc:xliff:document:1.2"

# ── HELPERS ──────────────────────────────────────────────────────────────────

def log(msg, level="INFO"):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {level}: {msg}", flush=True)

def tm_lookup(source, register):
    """Check TM for exact match before hitting the API."""
    try:
        body = json.dumps({"source": source, "register": register}).encode()
        req = urllib.request.Request(
            f"{SERVER_URL}/tm/lookup",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            data = json.loads(r.read())
            if data.get("hit"):
                return data.get("target", "")
    except Exception:
        pass
    return None

def translate_via_api(source, register, api_key, retries=3, delay=4):
    """Translate a string through BCSFlow server proxy."""
    body = json.dumps({
        "api_key": api_key,
        "register": register,
        "messages": [{"role": "user", "content": source}]
    }).encode()

    for attempt in range(1, retries + 1):
        try:
            time.sleep(delay)
            req = urllib.request.Request(
                f"{SERVER_URL}/api",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=45) as r:
                data = json.loads(r.read())
                # Extract text from content blocks
                content = data.get("content", [])
                text = "".join(
                    block.get("text", "") for block in content
                    if block.get("type") == "text"
                ).strip()
                if text:
                    return text
        except urllib.error.HTTPError as e:
            error_body = e.read().decode("utf-8", errors="replace")
            if e.code == 429:
                wait = delay * (attempt + 1)
                log(f"Rate limit hit. Waiting {wait}s before retry {attempt}/{retries}...", "WARN")
                time.sleep(wait)
            else:
                log(f"HTTP {e.code} on attempt {attempt}/{retries}: {error_body[:120]}", "WARN")
        except Exception as ex:
            log(f"Error on attempt {attempt}/{retries}: {ex}", "WARN")
            time.sleep(delay)

    return None

def approve_to_tm(source, target, register):
    """Save approved translation to TM."""
    try:
        body = json.dumps({
            "source": source,
            "target": target,
            "register": register
        }).encode()
        req = urllib.request.Request(
            f"{SERVER_URL}/tm/approve",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            pass
    except Exception:
        pass

def get_api_key(cli_key=None):
    """Get API key from CLI arg, environment, or prompt."""
    import os
    # 1. CLI argument takes priority
    if cli_key:
        return cli_key
    # 2. Environment variable
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if key:
        return key
    # 3. Prompt user
    print()
    key = input("  Enter your Anthropic API key: ").strip()
    if key:
        return key
    return ""

def check_server():
    """Verify BCSFlow server is running."""
    try:
        with urllib.request.urlopen(f"{SERVER_URL}/tm/stats", timeout=3) as r:
            data = json.loads(r.read())
            return data
    except Exception:
        return None

# ── XLIFF PROCESSING ─────────────────────────────────────────────────────────

def parse_xliff(path):
    """Parse XLIFF 1.2 file. Returns (tree, root, ns_prefix)."""
    ET.register_namespace("", XLIFF_NS)
    tree = ET.parse(path)
    root = tree.getroot()
    return tree, root

def get_trans_units(root):
    """Get all trans-unit elements from all files in the XLIFF."""
    ns = {"x": XLIFF_NS}
    return root.findall(".//x:trans-unit", ns)

def get_source_text(tu):
    """Extract source text from a trans-unit."""
    ns = {"x": XLIFF_NS}
    src = tu.find("x:source", ns)
    if src is None:
        return ""
    # Use .text for simple strings (most XLIFF strings)
    # For inline elements like <g> or <ph>, fall back to itertext
    if len(list(src)) == 0:
        # No child elements — plain text
        return (src.text or "").strip()
    else:
        # Has child elements — collect all text recursively
        return "".join(src.itertext()).strip()

def get_target_element(tu):
    """Get or create target element."""
    ns = {"x": XLIFF_NS}
    tgt = tu.find("x:target", ns)
    return tgt

def is_needs_translation(tu):
    """Check if this trans-unit needs translation."""
    ns = {"x": XLIFF_NS}
    tgt = tu.find("x:target", ns)
    if tgt is None:
        return True
    state = tgt.get("state", "")
    return state in ("needs-translation", "new", "")

def set_translation(tu, translation):
    """Write translation into target element."""
    ns = {"x": XLIFF_NS}
    tgt = tu.find("x:target", ns)
    if tgt is None:
        # Create target element after source
        src = tu.find("x:source", ns)
        tgt = ET.SubElement(tu, f"{{{XLIFF_NS}}}target")
        if src is not None:
            # Insert after source
            children = list(tu)
            tu.remove(tgt)
            idx = list(tu).index(src)
            tu.insert(idx + 1, tgt)
    tgt.text = translation
    tgt.set("state", "translated")

# ── MAIN ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="BCSFlow XLIFF Roundtrip Translator")
    parser.add_argument("input", help="Input XLIFF file path")
    parser.add_argument("--register", default="vi", choices=["ti", "vi"],
                        help="Translation register: ti (informal) or vi (formal). Default: vi")
    parser.add_argument("--output", default=None,
                        help="Output file path. Default: input_translated.xliff")
    parser.add_argument("--delay", type=float, default=4,
                        help="Seconds between API calls. Default: 4")
    parser.add_argument("--retries", type=int, default=3,
                        help="Retries on API failure. Default: 3")
    parser.add_argument("--force", action="store_true",
                        help="Re-translate already translated strings")
    parser.add_argument("--api-key", default=None,
                        help="Anthropic API key (or set ANTHROPIC_API_KEY env var)")
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        log(f"Input file not found: {input_path}", "ERROR")
        sys.exit(1)

    output_path = Path(args.output) if args.output else \
        input_path.parent / f"{input_path.stem}_translated{input_path.suffix}"

    # Check server
    log(f"Checking BCSFlow server at {SERVER_URL}...")
    stats = check_server()
    if not stats:
        log(f"BCSFlow server not running. Start it with: python server.py", "ERROR")
        sys.exit(1)
    log(f"Server OK — TM: {stats.get('total', 0)} strings ({stats.get('ti', 0)} ti, {stats.get('vi', 0)} vi)")

    # Get API key
    api_key = get_api_key(cli_key=getattr(args, 'api_key', None))
    if not api_key:
        log("No API key provided. Use --api-key or set ANTHROPIC_API_KEY env var.", "ERROR")
        sys.exit(1)
    log(f"API key: ...{api_key[-6:]}")

    # Parse XLIFF
    log(f"Parsing: {input_path.name}")
    try:
        tree, root = parse_xliff(input_path)
    except ET.ParseError as e:
        log(f"XML parse error: {e}", "ERROR")
        sys.exit(1)

    trans_units = get_trans_units(root)
    log(f"Found {len(trans_units)} trans-units")

    # Filter what needs translating
    to_translate = []
    already_done = 0
    for tu in trans_units:
        src_text = get_source_text(tu)
        if not src_text:
            continue
        if not args.force and not is_needs_translation(tu):
            already_done += 1
            continue
        to_translate.append((tu, src_text))

    log(f"To translate: {len(to_translate)} | Already done: {already_done} | Register: {args.register.upper()}")

    if not to_translate:
        log("Nothing to translate. Use --force to re-translate existing strings.")
        sys.exit(0)

    # Translate
    tm_hits = 0
    api_calls = 0
    errors = 0
    skipped = 0

    for i, (tu, src_text) in enumerate(to_translate, 1):
        tu_id = tu.get("id", "?")
        short_src = src_text[:60] + ("..." if len(src_text) > 60 else "")
        log(f"[{i}/{len(to_translate)}] ID {tu_id}: {short_src!r}")

        # Try TM first
        tm_result = tm_lookup(src_text, args.register)
        if tm_result:
            set_translation(tu, tm_result)
            log(f"  → TM HIT: {tm_result[:60]!r}")
            tm_hits += 1
            continue

        # API call
        result = translate_via_api(
            src_text, args.register, api_key,
            retries=args.retries, delay=args.delay
        )

        if result:
            set_translation(tu, result)
            approve_to_tm(src_text, result, args.register)
            log(f"  → {result[:60]!r}")
            api_calls += 1
        else:
            log(f"  → FAILED after {args.retries} retries. String left untranslated.", "WARN")
            errors += 1

    # Write output
    log(f"Writing output: {output_path}")
    tree.write(output_path, encoding="UTF-8", xml_declaration=True)

    # Summary
    print()
    print("=" * 55)
    print(f"  XLIFF TRANSLATION COMPLETE")
    print("=" * 55)
    print(f"  Input          : {input_path.name}")
    print(f"  Output         : {output_path.name}")
    print(f"  Register       : {args.register.upper()}")
    print(f"  Total units    : {len(trans_units)}")
    print(f"  TM hits        : {tm_hits}")
    print(f"  API translated : {api_calls}")
    print(f"  Errors         : {errors}")
    print(f"  Already done   : {already_done}")
    print("=" * 55)

    if errors:
        print(f"\n  {errors} strings failed. Check log above and re-run.")
        sys.exit(1)

if __name__ == "__main__":
    main()
