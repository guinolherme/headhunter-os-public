#!/usr/bin/env python3
"""
Daily Headhunter Job Radar - Headhunter OS (White-Label Portable Edition)
Pulls live vacancies from official public ATS APIs (Ashby, Greenhouse, Lever, Workday CXS,
Google Careers BR-only, LinkedIn Public 7d, RemoteOK, Himalayas), scores them against config/profile.json,
tracks new vs. seen jobs, and outputs a daily Markdown report.

Zero third-party dependencies (Python stdlib + curl).
"""

import concurrent.futures
import datetime
import fcntl
import html as html_lib
import json
import os
import re
import subprocess
import sys
import urllib.parse
import uuid
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
RADAR_DIR = BASE_DIR / "radar_diario"
SEEN_FILE = RADAR_DIR / "seen_jobs.json"
RADAR_LOCK_FILE = RADAR_DIR / ".radar.lock"
PROFILE_FILE = BASE_DIR / "config" / "profile.json"
PROFILE_EXAMPLE = BASE_DIR / "config" / "profile.example.json"

DIRECT_ATS_SOURCES = {"Ashby", "Greenhouse", "Lever", "Workday", "GoogleCareers"}


def load_user_profile():
    for p in (PROFILE_FILE, PROFILE_EXAMPLE):
        if p.is_file():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    return d
            except Exception:
                pass
    return {}


USER_PROFILE = load_user_profile()


def strip_ai_dashes(text: str) -> str:
    return re.sub(r"\s*[\u2014\u2015]\s*", " - ", str(text or "")).replace("\u2013", "-").replace("\u2012", "-")


def _atomic_write_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:10]}.tmp"
    try:
        with tmp_path.open("w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _md_cell(text: str) -> str:
    clean = strip_ai_dashes(text)
    clean = clean.replace("\r", " ").replace("\n", " ").replace("|", "/")
    clean = clean.replace("[", "(").replace("]", ")")
    return re.sub(r"\s+", " ", clean).strip()


def _md_url(url: str) -> str:
    u = str(url or "").strip()
    return u.replace("(", "%28").replace(")", "%29").replace(" ", "%20")


def _source_priority(src: str) -> int:
    if src in DIRECT_ATS_SOURCES:
        return 2
    if src == "LinkedIn":
        return 0
    return 1


ASHBY_BOARDS = [
    ("OpenAI", "openai"),
    ("ElevenLabs", "ElevenLabs"),
    ("Avra", "avra"),
    ("Harvey", "harvey"),
    ("Deel", "deel"),
    ("Oyster", "oyster"),
    ("WeTravel", "wetravel"),
    ("Clay", "clay"),
    ("n8n", "n8n"),
    ("Whippy", "whippy"),
    ("Sierra", "sierra"),
    ("Decagon", "decagon"),
    ("Cohere", "cohere"),
    ("Writer", "writer"),
    ("Perplexity", "perplexity"),
    ("Vanta", "vanta"),
    ("Ramp", "ramp"),
    ("Notion", "notion"),
    ("Zapier", "zapier"),
    ("LangChain", "langchain"),
    ("Linear", "linear"),
    ("Replit", "replit"),
    ("Hebbia", "hebbia"),
    ("Snowflake", "snowflake"),
    ("CloudWalk", "cloudwalk"),
    ("PostHog", "posthog"),
    ("Supabase", "supabase"),
    ("Mercury", "mercury"),
    ("Anysphere (Cursor)", "anysphere"),
]

GREENHOUSE_BOARDS = [
    ("Glean", "gleanwork"),
    ("Datadog", "datadog"),
    ("Cloudflare", "cloudflare"),
    ("Camunda", "camunda"),
    ("Process Street", "processstreet"),
    ("Anthropic", "anthropic"),
    ("Databricks", "databricks"),
    ("Stripe", "stripe"),
    ("HubSpot", "hubspot"),
    ("Intercom", "intercom"),
    ("MongoDB", "mongodb"),
    ("GitLab", "gitlab"),
    ("Twilio", "twilio"),
    ("Figma", "figma"),
    ("Airtable", "airtable"),
    ("Brex", "brex"),
    ("Scale AI", "scaleai"),
    ("Webflow", "webflow"),
    ("Postman", "postman"),
    ("Miro", "miro"),
    ("ClickUp", "clickup"),
    ("Vercel", "vercel"),
    ("Wise", "wise"),
    ("Nubank", "nubank"),
    ("Gympass/Wellhub", "wellhub"),
    ("ActiveCampaign", "activecampaign"),
    ("Docusign", "docusign"),
    ("AE Studio", "aestudio"),
    ("Smartcat", "smartcat"),
    ("Confluent", "confluent"),
    ("Samsara", "samsara"),
    ("Elastic", "elastic"),
    ("Mixpanel", "mixpanel"),
    ("Amplitude", "amplitude"),
    ("Braze", "braze"),
    ("Contentful", "contentful"),
    ("PagerDuty", "pagerduty"),
    ("Gong", "gongio"),
    ("Dynatrace", "dynatrace"),
    ("Rubrik", "rubrik"),
    ("Grafana Labs", "grafanalabs"),
    ("Rippling", "rippling"),
    ("UiPath", "uipath"),
    ("Remote.com", "remotecom"),
    ("Okta", "okta"),
]

LEVER_BOARDS = [
    ("Palantir", "palantir"),
    ("Outreach", "outreach"),
    ("Bitso", "bitso"),
    ("Clara", "clara"),
    ("dLocal", "dlocal"),
    ("Kavak", "kavak"),
    ("Vimeo", "vimeo"),
    ("Coupa", "coupa"),
    ("Wealthsimple", "wealthsimple"),
    ("Pipedrive", "pipedrive"),
    ("Anaplan", "anaplan"),
    ("C3.ai", "c3ai"),
    ("Atlassian", "atlassian"),
]

WORKDAY_CHECKS = [
    ("Salesforce", "Deployment Strategist (JR350185)", "https://salesforce.wd12.myworkdayjobs.com/wday/cxs/salesforce/External_Career_Site/job/Brazil---Sao-Paulo/Deployment-Strategist--Strategic-Builder----Brazil_JR350185", "https://salesforce.wd12.myworkdayjobs.com/External_Career_Site/job/Brazil---Sao-Paulo/Deployment-Strategist--Strategic-Builder----Brazil_JR350185", "São Paulo, Brazil (Hybrid)"),
    ("Zendesk", "AI Services Consultant (R35755)", "https://zendesk.wd12.myworkdayjobs.com/wday/cxs/zendesk/zendesk/job/So-Paulo-Brazil/AI-Services-Consultant_R35755", "https://zendesk.wd12.myworkdayjobs.com/zendesk/job/So-Paulo-Brazil/AI-Services-Consultant_R35755", "São Paulo, Brazil (Hybrid)"),
    ("Zendesk", "Senior Engagement Manager (R35444)", "https://zendesk.wd12.myworkdayjobs.com/wday/cxs/zendesk/zendesk/job/So-Paulo-Brazil/Senior-Engagement-Manager_R35444", "https://zendesk.wd12.myworkdayjobs.com/zendesk/job/So-Paulo-Brazil/Senior-Engagement-Manager_R35444", "São Paulo, Brazil (Hybrid)"),
]

POSITIVE_TITLES = [
    ("deployment strategist", 40, "AI_Strategist_SE"),
    ("ai solutions architect", 40, "AI_Strategist_SE"),
    ("applied ai architect", 40, "AI_Strategist_SE"),
    ("ai services consultant", 40, "AI_Strategist_SE"),
    ("solutions engineer", 38, "AI_Strategist_SE"),
    ("solution engineer", 38, "AI_Strategist_SE"),
    ("sales engineer", 36, "AI_Strategist_SE"),
    ("solutions consultant", 38, "AI_Strategist_SE"),
    ("solution consultant", 38, "AI_Strategist_SE"),
    ("solutions architect", 34, "AI_Strategist_SE"),
    ("solution architect", 34, "AI_Strategist_SE"),
    ("product deployment", 38, "AI_Strategist_SE"),
    ("adoption strategist", 36, "GTM_AI_Ops_TAM"),
    ("gtm engineer", 36, "AI_Strategist_SE"),
    ("forward deployed", 32, "AI_Strategist_SE"),
    ("customer engineer", 34, "AI_Strategist_SE"),
    ("pre-sales", 34, "AI_Strategist_SE"),
    ("presales", 34, "AI_Strategist_SE"),
    ("technical account manager", 36, "GTM_AI_Ops_TAM"),
    ("gtm operations", 34, "GTM_AI_Ops_TAM"),
    ("ai operations", 34, "GTM_AI_Ops_TAM"),
    ("revenue operations", 30, "GTM_AI_Ops_TAM"),
    ("sales enablement", 30, "GTM_AI_Ops_TAM"),
    ("engagement manager", 34, "Engagement_Manager"),
    ("technical program manager", 32, "Engagement_Manager"),
    ("enterprise customer success", 32, "GTM_AI_Ops_TAM"),
    ("ai strategist", 38, "AI_Strategist_SE"),
    ("applied ai engineer", 26, "AI_Strategist_SE"),
    ("implementation manager", 30, "GTM_AI_Ops_TAM"),
    ("implementation consultant", 30, "AI_Strategist_SE"),
    ("technical solutions consultant", 38, "AI_Strategist_SE"),
    ("product solutions engineer", 36, "AI_Strategist_SE"),
    ("strategy and operations", 34, "GTM_AI_Ops_TAM"),
    ("regional operations manager", 30, "Engagement_Manager"),
    ("ai sales specialist", 34, "AI_Strategist_SE"),
]

NEGATIVE_TITLES = [
    "intern", "internship", "estágio", "estagio", "estagiário", "estagiario",
    "apprentice", "junior", "jr.", "jr",
    "sdr", "bdr", "sales development", "business development rep",
    "recruiter", "talent", "payroll", "accountant", "accounting",
    "legal counsel", "attorney", "paralegal", "facilities", "office manager",
    "freelance", "transcription", "dubbing", "linguist", "translator",
    "ios", "android", "frontend", "front-end", "mobile engineer",
    "security engineer", "security architect", "infosec", "devsecops",
    "site reliability", "sre", "kernel", "firmware", "embedded",
    "hardware", "qa engineer", "test engineer", "data entry",
    "customer support", "support specialist", "help desk",
    "director of engineering", "vp of engineering", "chief",
    "people with disabilities", "women in tech", "software engineer",
    "software engineering manager", "tech lead, software", "data scientist",
]

NEGATIVE_TITLE_PATTERNS = [
    re.compile(r"(?<!\w)" + re.escape(term.strip()) + r"(?!\w)", re.I)
    for term in NEGATIVE_TITLES
]

AI_BONUS_RE = re.compile(
    r"\b(ai|llm|genai|generative\s+ai|agentic|ml|machine\s+learning|gemini|openai|anthropic)\b",
    re.I,
)
SENIOR_BONUS_RE = re.compile(r"\b(enterprise|strategic|senior|sr\.?|lead)\b", re.I)

US_ONLY_MARKERS = [
    "united states", "us only", "usa only", "u.s.", "san francisco", "new york",
    "seattle", "austin", "boston", "chicago", "los angeles", "denver", "atlanta",
    "washington, d.c", "miami", "dallas", "canada", "uk", "united kingdom",
    "london", "germany", "berlin", "france", "paris", "ireland", "dublin",
    "netherlands", "amsterdam", "spain", "madrid", "singapore", "tokyo",
    "japan", "india", "bengaluru", "delhi", "hyderabad", "australia", "sydney",
    "emea", "apac", "europe", "israel", "tel aviv", "korea", "seoul",
    "mexico city", "ciudad de mexico", "bogota", "bogotá", "buenos aires",
    "argentina", "colombia", "chile", "santiago", "peru", "costa rica",
]

US_ONLY_PATTERNS = [
    re.compile(r"(?<!\w)" + re.escape(m) + r"(?!\w)", re.I)
    for m in US_ONLY_MARKERS
]

OTHER_LATAM_ONSITE = ["mexico", "argentina", "colombia", "chile", "peru", "costa rica", "uruguay"]
OTHER_LATAM_PATTERNS = [
    re.compile(r"\b" + re.escape(c) + r"\b", re.I)
    for c in OTHER_LATAM_ONSITE
]

_NOT_REMOTE_RE = re.compile(r"\b(not\s+remote|non[-\s]?remote|no\s+remote|on[-\s]?site\s+only|onsite\s+only|in[-\s]?office\s+only)\b", re.I)
_REMOTE_WORD_RE = re.compile(r"\b(remote|remoto)\b", re.I)
_LATAM_RE = re.compile(r"\b(latam|latin\s+america|south\s+america|americas)\b", re.I)
_WORLDWIDE_RE = re.compile(r"\b(anywhere|worldwide)\b", re.I)
_GLOBAL_RE = re.compile(r"\bglobal\b", re.I)


def curl_get(url: str, timeout: int = 10, max_bytes: int = 52428800):
    try:
        out = subprocess.check_output(
            [
                "curl",
                "-fsSL",
                "--proto", "=https",
                "--proto-redir", "=https",
                "--max-redirs", "5",
                "--connect-timeout", "5",
                "--max-time", str(timeout),
                "--max-filesize", str(int(max_bytes)),
                "-H", "User-Agent: Mozilla/5.0",
                url,
            ],
            stderr=subprocess.DEVNULL,
            timeout=timeout + 5,
            encoding="utf-8",
            errors="replace",
        )
        return out
    except Exception:
        return None


def classify_location(loc_str: str, is_remote_flag: bool = False):
    low = strip_ai_dashes(loc_str or "").strip().lower()
    not_remote = bool(_NOT_REMOTE_RE.search(low))
    custom_geo = [str(g).strip().lower() for g in (USER_PROFILE.get("geo_keywords") or []) if str(g).strip()]
    br_keys = ["brazil", "brasil", "sao paulo", "são paulo"]
    if custom_geo:
        br_keys = list(dict.fromkeys(br_keys + [g for g in custom_geo if g not in ("latam", "latin america", "south america", "americas", "anywhere", "worldwide", "global")]))
    has_br = any(k in low for k in br_keys)
    has_latam = bool(_LATAM_RE.search(low))
    has_worldwide = bool(_WORLDWIDE_RE.search(low))
    has_global_word = bool(_GLOBAL_RE.search(low))
    has_us_or_foreign = any(p.search(low) for p in US_ONLY_PATTERNS)

    explicit_remote_word = bool(_REMOTE_WORD_RE.search(low)) and not not_remote
    has_remote = (not not_remote) and (bool(is_remote_flag) or explicit_remote_word or has_worldwide)

    if has_us_or_foreign and not (has_br or has_latam or has_worldwide):
        return (None, False, 0)

    has_global = has_worldwide or (has_global_word and has_remote and not has_us_or_foreign)

    if not (has_br or has_latam or has_global):
        if not not_remote and low in ("remote", "remoto", "remote - anywhere", "fully remote"):
            return ("Remote (Check Geo)", True, 14)
        return (None, False, 0)

    if any(p.search(low) for p in OTHER_LATAM_PATTERNS) and not (has_br or "latam" in low or "latin america" in low):
        return (None, False, 0)

    if has_br and has_remote:
        return ("Remote Brazil", True, 25)
    if has_latam and has_remote:
        return ("Remote LATAM", True, 25)
    if has_global and has_remote:
        return ("Remote Worldwide", True, 22)
    if has_br:
        return ("São Paulo / Brazil", False, 22)
    if has_latam:
        return ("LATAM (Check Remote)", has_remote, 20)
    return (None, False, 0)


def score_job(company: str, title: str, loc: str, url: str, source: str, is_remote: bool = False, published: str = "", salary: str = ""):
    company_clean = strip_ai_dashes(str(company or "")).strip()
    title_clean = strip_ai_dashes(str(title or "")).strip()
    loc_clean = strip_ai_dashes(str(loc or "")).strip()
    url_clean = str(url or "").strip()
    source_clean = str(source or "").strip()
    pub_clean = str(published or "").strip()
    sal_clean = strip_ai_dashes(str(salary or "")).strip()

    if not company_clean or not title_clean or not url_clean:
        return None

    t_low = title_clean.lower()
    raw_negs = USER_PROFILE.get("negative_roles")
    if isinstance(raw_negs, list) and raw_negs:
        neg_patterns = [
            re.compile(r"(?<!\w)" + re.escape(str(x).strip().lower()) + r"(?!\w)", re.I)
            for x in raw_negs if str(x).strip()
        ]
    else:
        neg_patterns = NEGATIVE_TITLE_PATTERNS
    if any(rx.search(t_low) for rx in neg_patterns):
        return None

    loc_label, remote_ok, loc_pts = classify_location(loc_clean, bool(is_remote))
    if not loc_label:
        return None

    custom_roles = [str(r).strip().lower() for r in (USER_PROFILE.get("target_roles") or []) if str(r).strip()]
    dynamic_positives = [(r, 40, "AI_Strategist_SE") for r in custom_roles] + POSITIVE_TITLES

    best_pts = 0
    best_kw = ""
    cv_track = "AI_Strategist_SE"
    for kw, pts, track in dynamic_positives:
        if kw in t_low:
            if pts > best_pts:
                best_pts = pts
                best_kw = kw
                cv_track = track

    if best_pts == 0:
        return None

    breakdown = [
        {"label": f"Cargo alvo ({best_kw.title()})", "pts": best_pts},
        {"label": f"Localização ({loc_label})", "pts": loc_pts},
    ]
    score = best_pts + loc_pts

    if AI_BONUS_RE.search(t_low):
        score += 12
        breakdown.append({"label": "Foco em AI / LLM / Agentic", "pts": 12})
    if SENIOR_BONUS_RE.search(t_low):
        score += 8
        breakdown.append({"label": "Senioridade / Enterprise", "pts": 8})
    if any(k in company_clean.lower() for k in ["openai", "anthropic", "elevenlabs", "glean", "datadog", "salesforce", "zendesk", "avra", "harvey", "deel", "stripe", "databricks", "cloudflare", "palantir", "confluent", "grafana", "elastic", "samsara", "braze", "gong", "google"]):
        score += 10
        breakdown.append({"label": "Empresa Tier-1 / AI Unicorn", "pts": 10})

    if "applied ai engineer" in t_low or "forward deployed engineer" in t_low:
        score -= 6
        breakdown.append({"label": "Perfil mais SWE / código pesado", "pts": -6})

    score = min(score, 99)
    tier = "S-TIER" if score >= 80 else ("A-TIER" if score >= 70 else "B-TIER")
    return {
        "id": f"{source_clean}:{company_clean}:{url_clean}",
        "company": company_clean,
        "title": title_clean,
        "location": loc_clean or loc_label,
        "geo_bucket": loc_label,
        "remote": remote_ok,
        "score": score,
        "tier": tier,
        "score_breakdown": breakdown,
        "cv": cv_track,
        "url": url_clean,
        "source": source_clean,
        "published": pub_clean[:10] if pub_clean else "",
        "salary": sal_clean,
    }


def fetch_ashby(company: str, slug: str):
    raw = curl_get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    jobs_arr = data.get("jobs")
    if not isinstance(jobs_arr, list):
        return []
    out = []
    for j in jobs_arr:
        if not isinstance(j, dict):
            continue
        title = str(j.get("title") or "")
        loc = str(j.get("location") or "")
        sec = j.get("secondaryLocations") if isinstance(j.get("secondaryLocations"), list) else []
        if sec:
            sec_str = ", ".join(str(s.get("location", s)) if isinstance(s, dict) else str(s) for s in sec if s is not None)
            loc_full = f"{loc} / {sec_str}" if loc and sec_str else (loc or sec_str)
        else:
            loc_full = loc
        is_rem = bool(j.get("isRemote")) or bool(_REMOTE_WORD_RE.search(loc_full))
        comp = str(j.get("compensationTierSummary") or "")
        item = score_job(company, title, loc_full, str(j.get("jobUrl") or ""), "Ashby", is_rem, str(j.get("publishedAt") or ""), comp)
        if item:
            out.append(item)
    return out


def fetch_greenhouse(company: str, slug: str):
    raw = curl_get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    jobs_arr = data.get("jobs")
    if not isinstance(jobs_arr, list):
        return []
    out = []
    for j in jobs_arr:
        if not isinstance(j, dict):
            continue
        title = str(j.get("title") or "")
        raw_loc = j.get("location")
        loc = str(raw_loc.get("name") or "") if isinstance(raw_loc, dict) else str(raw_loc or "")
        item = score_job(company, title, loc, str(j.get("absolute_url") or ""), "Greenhouse", bool(_REMOTE_WORD_RE.search(loc)), str(j.get("updated_at") or ""))
        if item:
            out.append(item)
    return out


def fetch_lever(company: str, slug: str):
    raw = curl_get(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    if not raw:
        return []
    try:
        arr = json.loads(raw)
    except Exception:
        return []
    if not isinstance(arr, list):
        return []
    out = []
    for j in arr:
        if not isinstance(j, dict):
            continue
        title = str(j.get("text") or "")
        cats = j.get("categories") if isinstance(j.get("categories"), dict) else {}
        loc = str(cats.get("location") or "")
        all_locs = cats.get("allLocations") if isinstance(cats.get("allLocations"), list) else []
        if all_locs:
            loc_full = " / ".join(str(x) for x in all_locs if x is not None)
        else:
            loc_full = loc
        wp = str(j.get("workplaceType") or "").lower()
        is_rem = (wp == "remote") or bool(_REMOTE_WORD_RE.search(loc_full))
        pub = ""
        if j.get("createdAt"):
            try:
                pub = datetime.datetime.fromtimestamp(int(j["createdAt"]) / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")
            except Exception:
                pass
        url = str(j.get("hostedUrl") or j.get("applyUrl") or "")
        item = score_job(company, title, loc_full, url, "Lever", is_rem, pub)
        if item:
            out.append(item)
    return out


def fetch_workday(company: str, label: str, api_url: str, public_url: str, loc: str):
    raw = curl_get(api_url)
    if not raw:
        return []
    try:
        d = json.loads(raw)
        if not isinstance(d, dict):
            return []
        ji = d.get("jobPostingInfo")
        if not isinstance(ji, dict) or not ji.get("title"):
            return []
        title = str(ji.get("title") or label)
        posted = str(ji.get("postedOn") or "")
        item = score_job(company, title, loc, public_url, "Workday", False, posted)
        if item:
            item["published"] = posted
            return [item]
    except Exception:
        pass
    return []


def fetch_remoteok():
    raw = curl_get("https://remoteok.com/api", timeout=12)
    if not raw:
        return []
    try:
        arr = json.loads(raw)
    except Exception:
        return []
    if not isinstance(arr, list):
        return []
    out = []
    for j in arr[1:]:
        if not isinstance(j, dict):
            continue
        title = str(j.get("position") or "")
        company = str(j.get("company") or "")
        loc = str(j.get("location") or "") or "Worldwide"
        url = str(j.get("url") or "")
        sal = ""
        try:
            smin = int(float(j.get("salary_min") or 0))
            smax = int(float(j.get("salary_max") or 0))
            if smin > 0 and smax > 0:
                sal = f"US${smin:,}-US${smax:,}/yr"
        except (TypeError, ValueError):
            sal = ""
        item = score_job(company, title, loc, url, "RemoteOK", True, str(j.get("date") or ""), sal)
        if item:
            out.append(item)
    return out


def fetch_google_careers_br():
    out = []
    seen_ids = set()
    for page in range(1, 7):
        url = f"https://www.google.com/about/careers/applications/jobs/results?location=Brazil&page={page}"
        raw = curl_get(url, timeout=12)
        if not raw:
            break
        m = re.search(r"AF_initDataCallback\(\{key:\s*'ds:1',\s*hash:\s*'[^']+',\s*data:(.*?), sideChannel:", raw, re.S)
        if not m:
            break
        try:
            data = json.loads(m.group(1))
        except Exception:
            break
        jobs_list = data[0] if isinstance(data, list) and data and isinstance(data[0], list) else []
        if not jobs_list:
            break
        for j in jobs_list:
            if not isinstance(j, list) or len(j) < 10:
                continue
            if j[0] is None or j[1] is None:
                continue
            jid = str(j[0]).strip()
            if not jid or jid in seen_ids:
                continue
            seen_ids.add(jid)
            title = str(j[1])
            locs = [str(l[0]) for l in j[9] if isinstance(l, list) and l and l[0] is not None] if isinstance(j[9], list) else ["Brazil"]
            loc_str = ", ".join(locs[:2]) if locs else "Brazil"
            jurl = f"https://www.google.com/about/careers/applications/jobs/results/{jid}"
            item = score_job("Google", title, loc_str, jurl, "GoogleCareers", False, "")
            if item:
                out.append(item)
    return out


def fetch_linkedin_guest(keywords: str, location: str, remote_only: bool = False):
    params = {
        "keywords": keywords,
        "location": location,
        "f_TPR": "r604800",
        "start": "0",
    }
    if remote_only:
        params["f_WT"] = "2"
    url = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?" + urllib.parse.urlencode(params)
    raw = curl_get(url, timeout=12)
    if not raw or "base-card" not in raw:
        return []
    out = []
    cards = re.split(r"<li\b", raw)[1:]
    for card in cards[:15]:
        m_title = re.search(r'class="base-search-card__title[^"]*"[^>]*>(.*?)</h3>', card, re.S)
        m_comp = re.search(r'class="base-search-card__subtitle[^"]*"[^>]*>(.*?)</h4>', card, re.S)
        m_loc = re.search(r'class="job-search-card__location[^"]*"[^>]*>(.*?)</span>', card, re.S)
        m_url = re.search(r'href="(https://[^"]*linkedin\.com/jobs/view/[^"?]+)', card)
        m_date = re.search(r'datetime="(\d{4}-\d{2}-\d{2})"', card)
        if not (m_title and m_comp and m_url):
            continue
        title = html_lib.unescape(re.sub(r"<[^>]+>", "", m_title.group(1))).strip()
        company = html_lib.unescape(re.sub(r"<[^>]+>", "", m_comp.group(1))).strip()
        loc = html_lib.unescape(re.sub(r"<[^>]+>", "", m_loc.group(1))).strip() if m_loc else location
        jurl = m_url.group(1).strip()
        pub = m_date.group(1) if m_date else ""
        item = score_job(company, title, loc, jurl, "LinkedIn", remote_only or bool(_REMOTE_WORD_RE.search(loc)), pub)
        if item:
            out.append(item)
    return out


def fetch_himalayas():
    raw = curl_get("https://himalayas.app/jobs/api?limit=100", timeout=12)
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    jobs_arr = data.get("jobs")
    if not isinstance(jobs_arr, list):
        return []
    out = []
    for j in jobs_arr:
        if not isinstance(j, dict):
            continue
        title = str(j.get("title") or "")
        company = str(j.get("companyName") or "")
        raw_locs = j.get("locationRestrictions")
        if isinstance(raw_locs, list) and raw_locs:
            loc_str = ", ".join(str(x) for x in raw_locs if x is not None) or "Worldwide"
        elif raw_locs:
            loc_str = str(raw_locs)
        else:
            loc_str = "Worldwide"
        url = str(j.get("applicationLink") or j.get("guid") or "")
        sal = ""
        try:
            smin = int(float(j.get("minSalary") or 0))
            smax = int(float(j.get("maxSalary") or 0))
            if smin > 0 and smax > 0:
                cur = str(j.get("currency") or "USD").strip()
                sal = f"{cur} {smin:,}-{smax:,}/yr"
        except (TypeError, ValueError):
            sal = ""
        pub = ""
        if j.get("pubDate"):
            try:
                pub = datetime.datetime.fromtimestamp(int(float(j["pubDate"])), datetime.timezone.utc).strftime("%Y-%m-%d")
            except Exception:
                pass
        item = score_job(company, title, loc_str, url, "Himalayas", True, pub, sal)
        if item:
            out.append(item)
    return out


def main():
    RADAR_DIR.mkdir(parents=True, exist_ok=True)

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
        futs = []
        for comp, slug in ASHBY_BOARDS:
            futs.append(ex.submit(fetch_ashby, comp, slug))
        for comp, slug in GREENHOUSE_BOARDS:
            futs.append(ex.submit(fetch_greenhouse, comp, slug))
        for comp, slug in LEVER_BOARDS:
            futs.append(ex.submit(fetch_lever, comp, slug))
        for comp, label, api_u, pub_u, loc in WORKDAY_CHECKS:
            futs.append(ex.submit(fetch_workday, comp, label, api_u, pub_u, loc))
        futs.append(ex.submit(fetch_remoteok))
        futs.append(ex.submit(fetch_himalayas))
        futs.append(ex.submit(fetch_google_careers_br))
        li_queries = [
            ("Solutions Engineer AI", "São Paulo, Brazil", False),
            ("Deployment Strategist", "São Paulo, Brazil", False),
            ("Solutions Consultant", "São Paulo, Brazil", False),
            ("Engagement Manager", "São Paulo, Brazil", False),
            ("Solutions Engineer", "Latin America", True),
            ("Technical Account Manager", "Latin America", True),
            ("AI Solutions", "Latin America", True),
        ]
        for kw, loc, rem in li_queries:
            futs.append(ex.submit(fetch_linkedin_guest, kw, loc, rem))

        for f in concurrent.futures.as_completed(futs):
            try:
                res_chunk = f.result()
                if isinstance(res_chunk, list):
                    results.extend(res_chunk)
            except Exception:
                pass

    dedup = {}
    for r in results:
        if not isinstance(r, dict):
            continue
        norm_title = re.sub(r"\W+", " ", str(r.get("title") or "").lower()).strip()
        key = (str(r.get("company") or "").lower().strip(), norm_title)
        existing = dedup.get(key)
        if existing is None or (
            int(r.get("score") or 0),
            _source_priority(str(r.get("source") or "")),
        ) > (
            int(existing.get("score") or 0),
            _source_priority(str(existing.get("source") or "")),
        ):
            dedup[key] = r
    jobs = sorted(dedup.values(), key=lambda x: (-int(x.get("score") or 0), str(x.get("company") or ""), str(x.get("title") or "")))

    today = datetime.datetime.now().strftime("%Y-%m-%d")
    report_path = RADAR_DIR / f"radar_{today}.md"
    latest_path = RADAR_DIR / "latest.json"

    lock_fd = os.open(str(RADAR_LOCK_FILE), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)

        if len(jobs) == 0 and latest_path.is_file():
            try:
                prev_latest = json.loads(latest_path.read_text(encoding="utf-8"))
                if isinstance(prev_latest, dict) and isinstance(prev_latest.get("jobs"), list) and len(prev_latest["jobs"]) > 0:
                    print("WARNING: 0 jobs fetched (possible network outage); preserving existing non-empty latest.json.", file=sys.stderr)
                    return
            except Exception:
                pass

        seen = {}
        if SEEN_FILE.exists():
            try:
                seen = json.loads(SEEN_FILE.read_text(encoding="utf-8"))
            except Exception:
                seen = {}
        if not isinstance(seen, dict):
            seen = {}

        new_count = 0
        for j in jobs:
            jurl = str(j.get("url") or "").strip()
            if not jurl:
                j["is_new"] = False
                continue
            if jurl not in seen:
                j["is_new"] = True
                seen[jurl] = {"first_seen": today, "company": j["company"], "title": j["title"]}
                new_count += 1
            else:
                j["is_new"] = False

        _atomic_write_text(SEEN_FILE, json.dumps(seen, indent=2, ensure_ascii=False))

        remote_jobs = [j for j in jobs if j.get("remote")]
        sp_jobs = [j for j in jobs if not j.get("remote")]

        lines = [
            f"# Radar Diário de Vagas - {today}",
            "",
            f"Varredura automática em **{len(ASHBY_BOARDS)} boards Ashby + {len(GREENHOUSE_BOARDS)} boards Greenhouse + {len(LEVER_BOARDS)} boards Lever + Google Careers (BR-only) + Workday (Salesforce/Zendesk) + LinkedIn Público (7d) + RemoteOK + Himalayas**.",
            f"**Total encontrado com fit:** `{len(jobs)}` vagas (`{len(remote_jobs)}` Remotas / LATAM + `{len(sp_jobs)}` São Paulo / Híbrido) | **Novas hoje:** `{new_count}`.",
            "",
            "---",
            "",
            "## 🌎 1. Remoto (Brasil / LATAM / Global - Prioridade Home Office & USD)",
            "",
            "| Score | Status | Empresa | Cargo | Local / Geo | Salário | CV | Fonte |",
            "| :---: | :---: | :--- | :--- | :--- | :--- | :--- | :---: |",
        ]
        for j in remote_jobs[:30]:
            st = "🆕" if j.get("is_new") else "•"
            loc_short = _md_cell(j.get("location", ""))[:45]
            co_cell = _md_cell(j.get("company", ""))
            title_cell = _md_cell(j.get("title", ""))
            url_cell = _md_url(j.get("url", ""))
            sal_cell = _md_cell(j.get("salary", "")) or "-"
            cv_cell = _md_cell(j.get("cv", ""))
            src_cell = _md_cell(j.get("source", ""))
            lines.append(
                f"| **{j['score']}** | {st} | **{co_cell}** | [{title_cell}]({url_cell}) | {loc_short} | {sal_cell} | `{cv_cell}` | {src_cell} |"
            )

        lines += [
            "",
            "---",
            "",
            "## 🏙️ 2. São Paulo / Brasil (Presencial ou Híbrido - Big Tech & AI Unicorns)",
            "",
            "| Score | Status | Empresa | Cargo | Local | Publicada | CV | Fonte |",
            "| :---: | :---: | :--- | :--- | :--- | :---: | :--- | :---: |",
        ]
        for j in sp_jobs[:30]:
            st = "🆕" if j.get("is_new") else "•"
            loc_short = _md_cell(j.get("location", ""))[:45]
            co_cell = _md_cell(j.get("company", ""))
            title_cell = _md_cell(j.get("title", ""))
            url_cell = _md_url(j.get("url", ""))
            pub_cell = _md_cell(j.get("published", "")) or "-"
            cv_cell = _md_cell(j.get("cv", ""))
            src_cell = _md_cell(j.get("source", ""))
            lines.append(
                f"| **{j['score']}** | {st} | **{co_cell}** | [{title_cell}]({url_cell}) | {loc_short} | {pub_cell} | `{cv_cell}` | {src_cell} |"
            )

        _atomic_write_text(report_path, "\n".join(lines) + "\n")

        latest_payload = {
            "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "date": today,
            "stats": {
                "total": len(jobs),
                "remote": len(remote_jobs),
                "sp": len(sp_jobs),
                "new": new_count,
                "boards_ashby": len(ASHBY_BOARDS),
                "boards_greenhouse": len(GREENHOUSE_BOARDS),
                "boards_lever": len(LEVER_BOARDS),
                "total_boards": len(ASHBY_BOARDS) + len(GREENHOUSE_BOARDS) + len(LEVER_BOARDS),
            },
            "jobs": jobs,
        }
        _atomic_write_text(latest_path, json.dumps(latest_payload, indent=2, ensure_ascii=False))
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)

    print(f"REPORT: {report_path}")
    print(f"TOTAL: {len(jobs)} (remote={len(remote_jobs)}, sp={len(sp_jobs)}, new={new_count})")
    print("\n--- TOP 15 REMOTE ---")
    for j in remote_jobs[:15]:
        print(f"[{j['score']}] {j['company']} - {j['title']} ({j['geo_bucket']} | {j['location'][:40]}) {j['salary']} -> {j['url']}")
    print("\n--- TOP 15 SP ---")
    for j in sp_jobs[:15]:
        print(f"[{j['score']}] {j['company']} - {j['title']} ({j['location'][:40]}) -> {j['url']}")


if __name__ == "__main__":
    main()
