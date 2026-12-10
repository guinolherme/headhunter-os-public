#!/usr/bin/env python3
"""
1-Command Express CV Tailoring Utility — Headhunter OS (Portable)
Creates a job-tailored ATS-safe 2-page PDF from HTML templates in resumes/src/.
"""

import argparse
import html as html_lib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
RESUMES_DIR = ROOT_DIR / "resumes"
SRC_DIR = RESUMES_DIR / "src"
OUT_DIR = RESUMES_DIR / "tailored"
PROFILE_FILE = ROOT_DIR / "config" / "profile.json"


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


def resolve_template(track: str) -> Path:
    htmls = sorted(SRC_DIR.glob("*.html")) if SRC_DIR.exists() else []
    if not htmls:
        return Path("")
    key_map = {"ai_se": "se", "em": "engagement", "tam": "tam"}
    needle = key_map.get(track, track).lower()
    for p in htmls:
        if needle in p.name.lower():
            return p
    return htmls[0]


def sanitize_filename(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "", s).strip()


def count_pdf_pages(pdf_path: Path) -> int:
    data = pdf_path.read_bytes()
    return len(re.findall(rb"/Type\s*/Page\b", data))


def main():
    parser = argparse.ArgumentParser(description="Express CV Tailoring (HTML -> 2-page ATS PDF)")
    parser.add_argument("--track", required=True, help="Resume track key (e.g. ai_se, em, tam)")
    parser.add_argument("--company", required=True, help="Target company name")
    parser.add_argument("--role", required=True, help="Target role title")
    parser.add_argument("--headline", default="", help="Optional custom headline subtitle")
    parser.add_argument("--summary", default="", help="Optional custom summary")
    parser.add_argument("--extra-skills", default="", help="Comma-separated extra keywords")
    args = parser.parse_args()

    chrome = find_chrome()
    if not chrome:
        print("ERROR: Google Chrome / Chromium not found.", file=sys.stderr)
        sys.exit(1)

    src_html = resolve_template(args.track)
    if not src_html or not src_html.is_file():
        print(f"ERROR: No base HTML resume template found in {SRC_DIR}", file=sys.stderr)
        sys.exit(1)

    name = get_candidate_name()
    content = src_html.read_text(encoding="utf-8")

    safe_title = html_lib.escape(f"{name} - {args.role} ({args.company})")
    content = re.sub(r"<title>.*?</title>", f"<title>{safe_title}</title>", content, count=1, flags=re.S)

    if args.headline.strip():
        h_esc = html_lib.escape(args.headline.strip())
        content = re.sub(r'(<div class="headline-sub">).*?(</div>)', rf"\g<1>{h_esc}\g<2>", content, count=1, flags=re.S)

    if args.summary.strip():
        content = re.sub(r'(<p class="summary">).*?(</p>)', rf"\g<1>\n    {html_lib.escape(args.summary.strip())}\n  \g<2>", content, count=1, flags=re.S)

    if args.extra_skills.strip():
        extra_esc = html_lib.escape(args.extra_skills.strip())
        content = re.sub(r'(<div class="skill-line">.*?<span>.*?)(</span>\s*</div>)', rf"\g<1>, {extra_esc}\g<2>", content, count=1, flags=re.S)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"{sanitize_filename(name.replace(' ', '_'))} - {sanitize_filename(args.role)} ({sanitize_filename(args.company)})"
    html_out = OUT_DIR / f"{stem}.html"
    pdf_out = OUT_DIR / f"{stem}.pdf"

    html_out.write_text(content, encoding="utf-8")
    subprocess.run(
        [chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf_out}", f"file://{html_out}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )

    pages = count_pdf_pages(pdf_out)
    size_kb = pdf_out.stat().st_size // 1024
    status = "OK (2 pages exact)" if pages == 2 else f"INFO: {pages} pages"
    print(f"PDF: {pdf_out}")
    print(f"HTML: {html_out}")
    print(f"CHECK: {status} | {size_kb} KB")


if __name__ == "__main__":
    main()
