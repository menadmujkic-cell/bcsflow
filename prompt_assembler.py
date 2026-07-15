#!/usr/bin/env python3
"""
prompt_assembler.py
-------------------
Assembles a complete bs-BA translation system prompt from YAML source files.

Folder structure expected:
    AUTO MAT pro/
        base/               <- all shared YAML files
        clients/
            vozoplus/       <- client config files
        prompts/            <- output folder
        prompt_assembler.py <- this script

Usage (run from the AUTO MAT pro folder):
    python prompt_assembler.py --register ti --client vozoplus
    python prompt_assembler.py --register Vi --client vozoplus
    python prompt_assembler.py --register ti  (no client, base prompt only)
"""

import argparse
import os
import sys
import yaml
from pathlib import Path


# ── FOLDER PATHS ─────────────────────────────────────────────────────────────
BASE_DIR    = Path(__file__).parent          # BCSFlow/
DATA_DIR    = BASE_DIR                       # BCSFlow/ (YAML files live here)
CLIENT_DIR  = BASE_DIR / "clients"           # BCSFlow/clients/
OUTPUT_DIR  = BASE_DIR / "prompts"           # BCSFlow/prompts/

OUTPUT_DIR.mkdir(exist_ok=True)             # create prompts/ if it doesn't exist

FILES = {
    "ti": {
        "register":     DATA_DIR / "ling_guidelines_ti_complete.yaml",
        "guidelines":   DATA_DIR / "ling_guidelines_ti_complete.yaml",
        "glossary":     DATA_DIR / "Glossary_1_updated.txt",
        "placeholders": DATA_DIR / "ling_guidelines_ti_complete.yaml",
        "ui_patterns":  DATA_DIR / "ling_guidelines_ti_complete.yaml",
        "few_shots":    DATA_DIR / "ling_guidelines_ti_complete.yaml",
    },
    "vi": {
        "register":     DATA_DIR / "ling_guidelines_vi_complete.yaml",
        "guidelines":   DATA_DIR / "ling_guidelines_vi_complete.yaml",
        "glossary":     DATA_DIR / "Glossary_1_updated.txt",
        "placeholders": DATA_DIR / "ling_guidelines_vi_complete.yaml",
        "ui_patterns":  DATA_DIR / "ling_guidelines_vi_complete.yaml",
        "few_shots":    DATA_DIR / "ling_guidelines_vi_complete.yaml",
    },
}

# Client configs
CLIENT_CONFIGS = {
    "vozoplus": DATA_DIR / "vozoplus_config.yaml",
}


# ── YAML LOADER ───────────────────────────────────────────────────────────────

def load_yaml_file(path: Path) -> dict:
    if not path.exists():
        print(f"  WARNING: file not found: {path}")
        return {}
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    docs = [yaml.safe_load(d) for d in content.split("---") if d.strip()]
    docs = [d for d in docs if d]
    if len(docs) == 1:
        return docs[0]
    merged = {}
    for doc in docs:
        if isinstance(doc, dict):
            merged.update(doc)
    return merged


# ── SECTION BUILDERS ──────────────────────────────────────────────────────────

def build_role_block(register: str, client_name: str = None) -> str:
    reg_label = "informal ti (second-person singular)" if register == "ti" \
                else "formal Vi (second-person plural)"
    client_note = f" for {client_name}" if client_name else ""
    return f"""# ROLE
You are a professional Bosnian (bs-BA) UI translator{client_note}.
Your register is: {reg_label}.
You translate English UI strings into natural, production-ready Bosnian.
You follow all rules below exactly and without exception.
You never explain your choices. You return only the translated string."""


def build_non_negotiables_block() -> str:
    return """# NON-NEGOTIABLES (apply to every string, no exceptions)
1. Preserve all placeholders exactly: %s, %arrival%, {firstname}, {count}, {name} etc.
2. Never rename, reorder, re-space, or translate placeholder names.
3. Preserve ICU structure exactly. Translate only the text inside message blocks.
4. Bosnian ICU plural categories: one | few | other. Never omit "few".
5. Preserve HTML tags exactly: <b>, </b>, <a href="...">, </a> etc.
6. Never use em dashes in user-facing copy.
7. Use Ijekavian forms only: mjesto, prijevoz, vrijeme, obavještenje. Never Ekavian.
8. If context is ambiguous, choose the most neutral standard UI rendering.
9. Do not add content not present in the source string."""


def build_register_block(data: dict, register: str) -> str:
    lines = [f"# REGISTER: {'ti (informal, second-person singular)' if register == 'ti' else 'Vi (formal, second-person plural)'}"]
    if register == "ti":
        lines += [
            "Use second-person singular throughout.",
            "Omit the pronoun 'ti' when the verb form already identifies the addressee.",
            "Never mix ti and Vi in the same string, screen, or flow.",
            "",
            "Preferred:  Nastavi / Potvrdi / Pokušaj ponovo / Prijavi se",
            "Never use:  Prijavite se / Nastavite / Pokušajte ponovo",
        ]
    else:
        lines += [
            "Use second-person plural (-te endings) throughout.",
            "Do not capitalise vi/vas/vaš/vaša/vaše mid-sentence.",
            "Never mix Vi and ti in the same string, screen, or flow.",
            "",
            "Preferred:  Nastavite / Potvrdite / Pokušajte ponovo / Prijavite se",
            "Never use:  Nastavi / Potvrdi / Pokušaj ponovo / Prijavi se",
        ]
    return "\n".join(lines)


def build_brand_tokens_block(brand_data: dict) -> str:
    if not brand_data:
        return ""
    lines = ["# BRAND TOKENS (never translate, never modify, never decline)"]
    product = brand_data.get("product_name", "")
    if product:
        lines.append(f"Product name: {product}")
        for rule in brand_data.get("rules", []):
            lines.append(f"  - {rule}")
    lines.append("")
    lines.append("Protected tokens:")
    for token in brand_data.get("protected_tokens", []):
        t = token.get("token", "")
        note = token.get("note", "")
        lines.append(f"  * {t}" + (f" — {note}" if note else ""))
    return "\n".join(lines)


def build_glossary_block(data: dict, client_terms: list = None) -> str:
    lines = ["# GLOSSARY (enforced — use these terms exactly)"]
    terms = data.get("glossary", {}).get("terms", [])
    if terms:
        lines.append(f"{'English':<35} {'bs-BA':<30} Notes")
        lines.append("-" * 80)
        for t in terms:
            en   = t.get("source", "")
            bs   = t.get("translations", {}).get("bs-BA", "")
            note = "; ".join(t.get("notes", [])) if t.get("notes") else ""
            lines.append(f"{en:<35} {bs:<30} {note}")
    if client_terms:
        lines.append("")
        lines.append("## Client-specific terms (these override the shared glossary)")
        lines.append(f"{'English':<35} {'bs-BA':<30} Notes")
        lines.append("-" * 80)
        for t in client_terms:
            en   = t.get("source", "")
            bs   = t.get("target", "")
            note = str(t.get("notes", ""))[:60]
            lines.append(f"{en:<35} {bs:<30} {note}")
    return "\n".join(lines)


def build_grammar_rules_block(data: dict, register: str) -> str:
    lines = ["# GRAMMAR AND USAGE RULES"]
    gram = data.get("grammar_and_usage_rules", {})

    # Imperatives
    imp = gram.get("imperatives", {})
    if imp:
        lines += ["", "## Imperatives — direct forms only"]
        for p in imp.get("preferred", []):
            if isinstance(p, dict):
                lines.append(f"  {p.get('source','')} -> {p.get('target','')}")
        lines.append("Never use: " + " / ".join(str(a) for a in imp.get("avoid", [])[:5]))

    # Concision
    con = gram.get("concision", {})
    if con:
        lines += ["", "## Concision — remove unnecessary words"]
        for ex in con.get("examples", [])[:4]:
            if isinstance(ex, dict):
                p = ex.get("preferred", "")
                a = ex.get("avoid", "")
                if isinstance(a, list): a = a[0]
                lines.append(f"  OK: {p}   NOT: {a}")

    # Forbidden filler
    fil = gram.get("formality", gram.get("filler_terms", {}))
    forbidden = fil.get("forbidden_terms", [])
    if forbidden:
        lines += ["", "## Forbidden terms — never use these"]
        lines.append("  " + " / ".join(forbidden))

    # Ijekavian
    ij = gram.get("ijekavian_only", {})
    if ij:
        lines += ["", "## Ijekavian only — Ekavian is Serbian, never use it"]
        pairs = list(zip(ij.get("preferred", []), ij.get("forbidden", [])))
        for p, f in pairs:
            lines.append(f"  OK: {p}   NEVER: {f}")

    # Booking terminology
    bk = gram.get("booking_terminology", {})
    if bk:
        lines += ["", "## Booking terminology"]
        lines.append("  OK: " + " / ".join(bk.get("preferred", [])[:4]))
        lines.append("  NEVER: " + " / ".join(bk.get("avoid", [])[:5]))

    # Possessives
    pos = gram.get("possessives", {})
    if pos:
        lines += ["", "## Possessives — omit when ownership is obvious"]
        for p in pos.get("preferred", [])[:3]:
            lines.append(f"  OK: {p}")
        for a in pos.get("avoid", [])[:3]:
            lines.append(f"  NOT: {a}")

    # Gender neutral
    gen = gram.get("gender_neutral_ui", {})
    if gen:
        lines += ["", "## Gender-neutral UI"]
        never = gen.get("never_use_in_core_ui", [])
        if never:
            lines.append("Never use: " + " / ".join(never[:6]))
        st = gen.get("strategies", {})
        sb = st.get("status_based", {})
        if sb:
            lines.append("Preferred status patterns:")
            for p in sb.get("preferred", [])[:4]:
                lines.append(f"  OK: {p}")
        gr = gen.get("greetings", {})
        if gr:
            for p in gr.get("preferred", []):
                lines.append(f"  Greeting OK: {p}")
            for a in gr.get("avoid", []):
                lines.append(f"  Greeting NEVER: {a}")

    # Transformation table
    tr = gram.get("common_ui_transformations", {})
    pairs = tr.get("pairs", [])
    if pairs:
        lines += ["", "## Common transformations — apply these patterns"]
        lines.append(f"  {'AVOID':<46} PREFER")
        lines.append("  " + "-" * 76)
        for pair in pairs:
            a = pair.get("avoid", "")
            p = pair.get("prefer", "")
            lines.append(f"  {a:<46} {p}")

    # Rewrite triggers
    trig = gram.get("rewrite_triggers", {})
    terms = trig.get("trigger_terms", [])
    if terms:
        lines += ["", "## Rewrite triggers — if you see any of these, rewrite the string"]
        lines.append("  " + " / ".join(terms))
        lines.append("  Rewrite using: direct imperative / present tense / status message / noun+je+participle")

    return "\n".join(lines)


def build_placeholder_rules_block(data: dict) -> str:
    lines = ["# PLACEHOLDER RULES (strict)"]
    ph = data.get("placeholder_rules", data.get("placeholder_rules_vi", {}))
    lines += [
        "",
        "Bosnian ICU plural categories (all three required):",
        "  one:   numbers ending in 1 except 11 (e.g. 1, 21, 31)",
        "  few:   numbers ending in 2-4 except 12-14 (e.g. 2, 3, 4, 22, 23)",
        "  other: everything else (0, 5-20, decimals)",
        "",
        "Stress test examples (memorise these):",
    ]
    for test in ph.get("stress_tests", [])[:5]:
        lines.append(f"  EN:      {test.get('source','')}")
        lines.append(f"  OK:      {test.get('correct','')}")
        lines.append(f"  WRONG:   {test.get('wrong','')}")
        lines.append(f"  WHY:     {test.get('explanation','')}")
        lines.append("")
    return "\n".join(lines)


def build_surface_controls_block(data: dict) -> str:
    lines = ["# SURFACE CONTROLS — tone rules by string type"]
    sc = data.get("linguistic_guidelines", {}).get("surface_controls",
         data.get("surface_controls", {}))
    supportive = sc.get("supportive_only", [])
    if supportive:
        lines += ["", "Supportive Teammate ONLY (no humour, no exclamation marks):"]
        for s in supportive:
            lines.append(f"  * {s}")
    lively = sc.get("supportive_plus_light_lively", [])
    if lively:
        lines += ["", "Supportive + light Lively allowed:"]
        for s in lively:
            lines.append(f"  * {s}")
    return "\n".join(lines)


def build_known_failures_block(failures: list) -> str:
    if not failures:
        return ""
    lines = ["# KNOWN FAILURE MODES — never produce these"]
    for f in failures:
        lines.append(f"  WRONG:   {f.get('pattern','')}")
        lines.append(f"  CORRECT: {f.get('correct','')}")
        lines.append(f"  NOTE:    {f.get('note','')}")
        lines.append("")
    return "\n".join(lines)


def build_few_shots_block(data: dict, register: str, limit: int = 30) -> str:
    lines = [f"# FEW-SHOT EXAMPLES ({'ti' if register == 'ti' else 'Vi'} register)"]
    lines.append("These are correct translations. Follow these patterns exactly.")
    lines.append("")
    examples = data.get("few_shots", {}).get("examples", [])
    total = len(examples)
    if total <= limit:
        selected = examples
    else:
        # Sample evenly: beginning, middle, end
        step = total // limit
        selected = examples[::step][:limit]
    for ex in selected:
        lines.append(f"EN:    {ex.get('source','')}")
        lines.append(f"bs-BA: {ex.get('target','')}")
        lines.append("")
    return "\n".join(lines)


def build_task_instruction_block(register: str) -> str:
    reg_label = "ti (informal, second-person singular)" if register == "ti" \
                else "Vi (formal, second-person plural)"
    return f"""# TASK
Translate the English string below into Bosnian (bs-BA).
Register: {reg_label}

Apply rules in this order:
1. Check glossary — use the approved term if one exists.
2. Check brand tokens — keep them exactly as-is.
3. Apply grammar rules and transformation table.
4. Check rewrite triggers — if found, rewrite.
5. Verify all placeholders are preserved exactly.
6. Match the tone to the surface type.

Return ONLY the translated string. No explanation. No alternatives."""


# ── ASSEMBLER ─────────────────────────────────────────────────────────────────

def assemble_prompt(register: str, client_id: str = None) -> str:
    reg = register.lower()
    paths = FILES[reg]

    print(f"  Loading: register")
    reg_data     = load_yaml_file(paths["register"])
    print(f"  Loading: guidelines")
    guidelines   = load_yaml_file(paths["guidelines"])
    print(f"  Loading: glossary")
    glossary     = load_yaml_file(paths["glossary"])
    print(f"  Loading: placeholder rules")
    placeholders = load_yaml_file(paths["placeholders"])
    print(f"  Loading: UI patterns (not injected into prompt — used as reference)")
    load_yaml_file(paths["ui_patterns"])
    print(f"  Loading: few-shots")
    few_shots    = load_yaml_file(paths["few_shots"])

    client_name    = None
    client_terms   = []
    brand_tokens   = {}
    known_failures = []

    if client_id:
        client_path = CLIENT_CONFIGS.get(client_id, CLIENT_DIR / client_id / f"{client_id}_config.yaml")
        if client_path.exists():
            print(f"  Loading: client config ({client_id})")
            cfg            = load_yaml_file(client_path)
            client_name    = cfg.get("client", {}).get("name")
            client_terms   = cfg.get("domain_glossary", {}).get("terms", [])
            brand_tokens   = cfg.get("brand_tokens", {})
            known_failures = cfg.get("known_failure_modes", [])
        else:
            print(f"  WARNING: client config not found at {client_path}")

    sections = [
        build_role_block(register, client_name),
        build_non_negotiables_block(),
        build_register_block(reg_data, register),
    ]
    if brand_tokens:
        sections.append(build_brand_tokens_block(brand_tokens))
    sections += [
        build_glossary_block(glossary, client_terms or None),
        build_grammar_rules_block(guidelines, register),
        build_placeholder_rules_block(placeholders),
        build_surface_controls_block(guidelines),
    ]
    if known_failures:
        sections.append(build_known_failures_block(known_failures))
    sections += [
        build_few_shots_block(few_shots, register),
        build_task_instruction_block(register),
    ]

    divider = "\n\n" + "=" * 80 + "\n\n"
    return divider.join(s for s in sections if s.strip())


# ── MAIN ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Assemble bs-BA translation system prompt",
        formatter_class=argparse.RawTextHelpFormatter,
        epilog="""
Examples:
  python prompt_assembler.py --register ti --client vozoplus
  python prompt_assembler.py --register Vi --client vozoplus
  python prompt_assembler.py --register ti
        """
    )
    parser.add_argument("--register", required=True, choices=["ti", "Vi", "vi"],
                        help="ti = informal  |  Vi = formal")
    parser.add_argument("--client", default=None,
                        help="Client folder name under clients/ (e.g. vozoplus)")
    parser.add_argument("--output", default=None,
                        help="Output filename. Default: prompts/prompt_{register}_{client}.txt")
    args = parser.parse_args()

    register = "vi" if args.register.lower() == "vi" else args.register

    if args.output:
        out = OUTPUT_DIR / args.output
    else:
        suffix = f"_{args.client}" if args.client else "_base"
        out = OUTPUT_DIR / f"prompt_{register}{suffix}.txt"

    print(f"\nAssembling prompt")
    print(f"  Register : {register}")
    print(f"  Client   : {args.client or 'none'}")
    print(f"  Output   : {out}")
    print()

    prompt = assemble_prompt(register, args.client)

    with open(out, "w", encoding="utf-8") as f:
        f.write(prompt)

    lines  = prompt.count("\n")
    chars  = len(prompt)
    tokens = chars // 4

    print(f"\nDone.")
    print(f"  Lines     : {lines:,}")
    print(f"  Characters: {chars:,}")
    print(f"  Est tokens: ~{tokens:,}")
    print(f"  Saved to  : {out}\n")


if __name__ == "__main__":
    main()
