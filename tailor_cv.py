#!/usr/bin/env python3
"""
1-Command Express CV Tailoring Utility - Headhunter OS (Portable White-Label)
Creates a job-tailored ATS-safe 2-page PDF from HTML templates in resumes/src/.
"""

import argparse
import html as html_lib
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
RESUMES_DIR = ROOT_DIR / "resumes"
SRC_DIR = RESUMES_DIR / "src"
OUT_DIR = RESUMES_DIR / "tailored"
PROFILE_FILE = ROOT_DIR / "config" / "profile.json"

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f\x85\u2028\u2029]+")
_BAD_FS_RE = re.compile(r'[\x00-\x1f\x7f\\/:*?"<>|#%]+')


def strip_ai_dashes(text: str) -> str:
    return re.sub(r"\s*[\u2014\u2015]\s*", " - ", str(text or "")).replace("\u2013", "-").replace("\u2012", "-")


def clean_cli_text(val: str, multiline: bool = False) -> str:
    s = strip_ai_dashes(val)
    if multiline:
        s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+", "", s)
    else:
        s = _CTRL_RE.sub(" ", s)
    return s.strip()


def find_chrome() -> str:
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return ""


def get_candidate_name() -> str:
    if PROFILE_FILE.is_file():
        try:
            d = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
            if d.get("name"):
                return str(d["name"]).strip()
        except Exception:
            pass
    return "Candidate"


def resolve_template(track: str, lang: str = "en") -> Path:
    htmls = sorted(SRC_DIR.glob("*.html")) if SRC_DIR.exists() else []
    if not htmls:
        return Path("")
    key_map = {"ai_se": "se", "em": "engagement", "tam": "tam"}
    needle = key_map.get(track, track).lower()
    lang_tag = "_pt" if str(lang or "en").lower() == "pt" else ""
    if lang_tag:
        for p in htmls:
            low = p.name.lower()
            if needle in low and "_pt" in low:
                return p
    for p in htmls:
        if needle in p.name.lower():
            return p
    return htmls[0]


def sanitize_filename(s: str, fallback: str = "Item") -> str:
    clean = strip_ai_dashes(s)
    clean = _BAD_FS_RE.sub("", clean)
    clean = re.sub(r"\.{2,}", "", clean)
    clean = re.sub(r"\s+", " ", clean).strip(" .")
    clean = clean[:60].strip(" .")
    while len(clean.encode("utf-8")) > 60:
        clean = clean[:-1].strip(" .")
    return clean or fallback


def count_pdf_pages(pdf_path: Path) -> int:
    try:
        data = pdf_path.read_bytes()
    except OSError:
        return 0
    counts = re.findall(rb"/Type\s*/Pages\b[^>]*?/Count\s+(\d+)", data)
    if counts:
        try:
            best = max(int(c) for c in counts)
            if best > 0:
                return best
        except ValueError:
            pass
    return len(re.findall(rb"/Type\s*/Page(?![a-zA-Z0-9_])", data))


def main():
    parser = argparse.ArgumentParser(description="Express CV Tailoring (HTML -> 2-page ATS PDF)")
    parser.add_argument("--track", default="ai_se")
    parser.add_argument("--lang", default="en", choices=["en", "pt"])
    parser.add_argument("--company", required=True)
    parser.add_argument("--role", required=True)
    parser.add_argument("--headline", default="")
    parser.add_argument("--summary", default="")
    parser.add_argument("--extra-skills", default="")
    args = parser.parse_args()

    chrome = find_chrome()
    if not chrome:
        print("ERROR: Google Chrome/Chromium not found for headless PDF generation.", file=sys.stderr)
        sys.exit(1)

    company = clean_cli_text(args.company)
    role = clean_cli_text(args.role)
    headline = clean_cli_text(args.headline)
    summary = clean_cli_text(args.summary, multiline=True)
    extra_skills = clean_cli_text(args.extra_skills)

    if not company or not role:
        print("ERROR: company and role must contain valid visible characters.", file=sys.stderr)
        sys.exit(1)

    src = resolve_template(args.track, args.lang)
    if not src or not src.is_file():
        print("ERROR: Place at least one ATS-safe HTML resume template in resumes/src/.", file=sys.stderr)
        sys.exit(1)

    content = src.read_text(encoding="utf-8")
    name = get_candidate_name()
    safe_title = f"{sanitize_filename(name, 'Candidate')} - {company} - {role}"
    content = re.sub(
        r"<title>.*?</title>",
        lambda _m: f"<title>{html_lib.escape(safe_title)}</title>",
        content,
        count=1,
        flags=re.S,
    )

    if headline:
        h_esc = html_lib.escape(headline)
        content = re.sub(
            r'(<div class="headline-sub">).*?(</div>)',
            lambda m: f"{m.group(1)}{h_esc}{m.group(2)}",
            content,
            count=1,
            flags=re.S,
        )

    if summary:
        sum_esc = html_lib.escape(summary)
        content = re.sub(
            r'(<p class="summary">).*?(</p>)',
            lambda m: f"{m.group(1)}\n    {sum_esc}\n  {m.group(2)}",
            content,
            count=1,
            flags=re.S,
        )

    if extra_skills:
        extra_esc = html_lib.escape(extra_skills)
        content = re.sub(
            r'(<div class="skill-line">.*?<span>.*?)(</span>\s*</div>)',
            lambda m: f"{m.group(1)}, {extra_esc}{m.group(2)}",
            content,
            count=1,
            flags=re.S,
        )

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_root = OUT_DIR.resolve()
    lang_suffix = " [PT]" if args.lang == "pt" else ""
    safe_name = sanitize_filename(name.replace(" ", "_"), fallback="Candidate")
    safe_role = sanitize_filename(role, fallback="Role")
    safe_company = sanitize_filename(company, fallback="Company")
    stem = f"{safe_name} - {safe_role} ({safe_company}){lang_suffix}"
    html_out = (OUT_DIR / f"{stem}.html").resolve()
    pdf_out = (OUT_DIR / f"{stem}.pdf").resolve()

    if not html_out.is_relative_to(out_root) or not pdf_out.is_relative_to(out_root):
        print("ERROR: Resolved output path escapes tailored directory.", file=sys.stderr)
        sys.exit(1)

    token = f"{os.getpid()}_{uuid.uuid4().hex[:10]}"
    tmp_html = (OUT_DIR / f".tmp_{token}.html").resolve()
    tmp_pdf = (OUT_DIR / f".tmp_{token}.pdf").resolve()

    try:
        tmp_html.write_text(content, encoding="utf-8")
        proc = subprocess.Popen(
            [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--print-to-pdf={tmp_pdf}",
                tmp_html.as_uri(),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            rc = proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            print("ERROR: Chrome PDF generation timed out after 30s.", file=sys.stderr)
            sys.exit(1)

        if rc != 0:
            print(f"ERROR: Chrome PDF generation failed with exit code {rc}.", file=sys.stderr)
            sys.exit(1)

        if not tmp_pdf.is_file():
            print("ERROR: Chrome did not produce output PDF.", file=sys.stderr)
            sys.exit(1)

        try:
            with tmp_pdf.open("rb") as pf:
                magic = pf.read(4)
        except OSError:
            magic = b""
        if magic != b"%PDF":
            print("ERROR: Generated file is not a valid PDF.", file=sys.stderr)
            sys.exit(1)

        os.replace(tmp_html, html_out)
        os.replace(tmp_pdf, pdf_out)
    finally:
        for p in (tmp_html, tmp_pdf):
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass

    pages = count_pdf_pages(pdf_out)
    size_kb = pdf_out.stat().st_size // 1024
    status = "OK (2 pages exact)" if pages == 2 else f"WARNING: {pages} pages (trim text to fit 2 pages!)"
    print(f"PDF: {pdf_out}")
    print(f"HTML: {html_out}")
    print(f"CHECK: {status} | {size_kb} KB")


if __name__ == "__main__":
    main()
