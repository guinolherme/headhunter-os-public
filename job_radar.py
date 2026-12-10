#!/usr/bin/env python3
"""
Daily Headhunter Job Radar — Headhunter OS
Pulls live vacancies from official public ATS APIs (Ashby, Greenhouse, Lever, Workday CXS,
Google Careers BR-only, LinkedIn Public 7d, RemoteOK, Himalayas), scores them against your config/profile.json,
Solutions Engineering, Pre-Sales, Engagement/TPM, Remote LATAM USD & São Paulo),
tracks new vs. seen jobs, and outputs a daily Markdown report.

Zero third-party dependencies (Python stdlib + curl).
"""

import concurrent.futures
import datetime
import html as html_lib
import json
import os
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
RADAR_DIR = BASE_DIR / "radar_diario"
SEEN_FILE = RADAR_DIR / "seen_jobs.json"
PROFILE_FILE = BASE_DIR / "config" / "profile.json"
PROFILE_EXAMPLE = BASE_DIR / "config" / "profile.example.json"


def load_user_profile():
    for p in (PROFILE_FILE, PROFILE_EXAMPLE):
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                pass
    return {}


USER_PROFILE = load_user_profile()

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
    ("Zendesk", "AI Services Consultant (R35755)", "https://zendesk.wd1.myworkdayjobs.com/wday/cxs/zendesk/zendesk/job/So-Paulo-Brazil/AI-Services-Consultant_R35755", "https://zendesk.wd1.myworkdayjobs.com/zendesk/job/So-Paulo-Brazil/AI-Services-Consultant_R35755", "São Paulo, Brazil (Hybrid)"),
    ("Zendesk", "Senior Engagement Manager (R35444)", "https://zendesk.wd1.myworkdayjobs.com/wday/cxs/zendesk/zendesk/job/So-Paulo-Brazil/Senior-Engagement-Manager_R35444", "https://zendesk.wd1.myworkdayjobs.com/zendesk/job/So-Paulo-Brazil/Senior-Engagement-Manager_R35444", "São Paulo, Brazil (Hybrid)"),
]

# Keywords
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
    "intern", "internship", "estágio", "estagiário", "apprentice", "junior", "jr.", "jr ",
    "sdr", "bdr", "sales development", "business development rep",
    "recruiter", "talent", "payroll", "accountant", "accounting",
    "legal counsel", "attorney", "paralegal", "facilities", "office manager",
    "freelance", "transcription", "dubbing", "linguist", "translator",
    "ios ", "android ", "frontend", "front-end", "mobile engineer",
    "security engineer", "security architect", "infosec", "devsecops",
    "site reliability", "sre", "kernel", "firmware", "embedded",
    "hardware", "qa engineer", "test engineer", "data entry",
    "customer support", "support specialist", "help desk",
    "director of engineering", "vp of engineering", "chief ",
    "people with disabilities", "women in tech", "software engineer",
    "software engineering manager", "tech lead, software", "data scientist",
]

LATAM_BR_LOC = [
    "brazil", "brasil", "sao paulo", "são paulo", "latam", "latin america",
    "south america", "americas", "anywhere", "worldwide", "global",
]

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

# Countries in US_ONLY_MARKERS that are actually LATAM hubs — keep only if remote LATAM/Brazil
OTHER_LATAM_ONSITE = ["mexico", "argentina", "colombia", "chile", "peru", "costa rica", "uruguay"]


def curl_get(url: str, timeout: int = 10):
    try:
        out = subprocess.check_output(
            ["curl", "-sS", "-L", "--max-time", str(timeout), "-H", "User-Agent: Mozilla/5.0", url],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out
    except Exception:
        return None


def classify_location(loc_str: str, is_remote_flag: bool = False):
    low = (loc_str or "").strip().lower()
    has_br = any(k in low for k in ["brazil", "brasil", "sao paulo", "são paulo"])
    has_latam = any(k in low for k in ["latam", "latin america", "south america", "americas"])
    has_global = any(k in low for k in ["anywhere", "worldwide", "global"])
    has_remote = is_remote_flag or ("remote" in low) or ("remoto" in low) or has_global

    # Reject explicit non-Brazil/non-LATAM locations unless Brazil/LATAM/Global is also listed
    if not (has_br or has_latam or has_global):
        # Allow ONLY pure generic "Remote" (no country/state qualifiers at all)
        if low in ("remote", "remoto", "remote - anywhere", "fully remote"):
            return ("Remote (Check Geo)", True, 14)
        return (None, False, 0)

    # Reject Mexico/Argentina/Colombia-only roles unless Brazil or LATAM-wide is mentioned
    if any(c in low for c in OTHER_LATAM_ONSITE) and not (has_br or "latam" in low or "latin america" in low):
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
    t_low = (title or "").lower()
    neg_list = [x.lower() for x in (USER_PROFILE.get("negative_roles") or NEGATIVE_TITLES)]
    if any(neg in t_low for neg in neg_list):
        return None

    loc_label, remote_ok, loc_pts = classify_location(loc, is_remote)
    if not loc_label:
        return None

    # Build dynamic positive titles from user's profile target_roles + default catalog
    custom_roles = [r.strip().lower() for r in (USER_PROFILE.get("target_roles") or []) if r.strip()]
    dynamic_positives = [(r, 40, "Track_Primary") for r in custom_roles] + POSITIVE_TITLES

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

    # AI / Enterprise / Senior bonuses
    if any(k in t_low for k in ["ai", "agent", "llm", "genai", "generative", "cloud"]):
        score += 12
        breakdown.append({"label": "Foco em AI / Agentic / Cloud", "pts": 12})
    if any(k in t_low for k in ["enterprise", "strategic", "senior", "sr.", "lead"]):
        score += 8
        breakdown.append({"label": "Senioridade / Enterprise", "pts": 8})
    if any(k in company.lower() for k in ["openai", "anthropic", "elevenlabs", "glean", "datadog", "salesforce", "zendesk", "avra", "harvey", "deel", "stripe", "databricks", "cloudflare", "palantir", "confluent", "grafana", "elastic", "samsara", "braze", "gong", "google"]):
        score += 10
        breakdown.append({"label": "Empresa Tier-1 / AI Unicorn", "pts": 10})

    # Slight penalty for overly SWE-heavy titles
    if "applied ai engineer" in t_low or "forward deployed engineer" in t_low:
        score -= 6
        breakdown.append({"label": "Perfil mais SWE / código pesado", "pts": -6})

    score = min(score, 99)
    tier = "S-TIER" if score >= 80 else ("A-TIER" if score >= 70 else "B-TIER")
    return {
        "id": f"{source}:{company}:{url}",
        "company": company,
        "title": title.strip(),
        "location": loc.strip() or loc_label,
        "geo_bucket": loc_label,
        "remote": remote_ok,
        "score": score,
        "tier": tier,
        "score_breakdown": breakdown,
        "cv": cv_track,
        "url": url,
        "source": source,
        "published": published[:10] if published else "",
        "salary": salary,
    }


def fetch_ashby(company: str, slug: str):
    raw = curl_get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    out = []
    for j in data.get("jobs", []):
        title = j.get("title", "")
        loc = str(j.get("location", ""))
        sec = j.get("secondaryLocations") or []
        if sec:
            loc_full = loc + " | " + ", ".join(str(s.get("location", s)) if isinstance(s, dict) else str(s) for s in sec)
        else:
            loc_full = loc
        is_rem = bool(j.get("isRemote")) or "remote" in loc_full.lower()
        comp = j.get("compensationTierSummary") or ""
        item = score_job(company, title, loc_full, j.get("jobUrl", ""), "Ashby", is_rem, str(j.get("publishedAt", "")), comp)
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
    out = []
    for j in data.get("jobs", []):
        title = j.get("title", "")
        loc = j.get("location", {}).get("name", "") if isinstance(j.get("location"), dict) else str(j.get("location", ""))
        item = score_job(company, title, loc, j.get("absolute_url", ""), "Greenhouse", "remote" in loc.lower(), str(j.get("updated_at", "")))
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
        title = j.get("text", "")
        cats = j.get("categories") or {}
        loc = str(cats.get("location", ""))
        all_locs = cats.get("allLocations") or []
        if all_locs and isinstance(all_locs, list):
            loc_full = " | ".join(str(x) for x in all_locs)
        else:
            loc_full = loc
        wp = str(j.get("workplaceType", "")).lower()
        is_rem = (wp == "remote") or ("remote" in loc_full.lower())
        pub = ""
        if j.get("createdAt"):
            try:
                pub = datetime.datetime.fromtimestamp(int(j["createdAt"]) / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")
            except Exception:
                pass
        url = j.get("hostedUrl") or j.get("applyUrl") or ""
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
        ji = d.get("jobPostingInfo", {})
        if not ji.get("title"):
            return []
        title = ji.get("title", label)
        posted = ji.get("postedOn", "")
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
    out = []
    for j in arr[1:]:
        if not isinstance(j, dict):
            continue
        title = j.get("position", "")
        company = j.get("company", "")
        loc = j.get("location", "") or "Worldwide"
        url = j.get("url", "")
        sal = ""
        if j.get("salary_min") and j.get("salary_max"):
            sal = f"US${j['salary_min']:,}–US${j['salary_max']:,}/yr"
        item = score_job(company, title, loc, url, "RemoteOK", True, str(j.get("date", "")), sal)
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
        jobs_list = data[0] if data and isinstance(data[0], list) else []
        if not jobs_list:
            break
        for j in jobs_list:
            if not isinstance(j, list) or len(j) < 10:
                continue
            jid = str(j[0])
            if jid in seen_ids:
                continue
            seen_ids.add(jid)
            title = str(j[1])
            locs = [str(l[0]) for l in j[9] if isinstance(l, list) and l] if isinstance(j[9], list) else ["Brazil"]
            loc_str = ", ".join(locs[:2])
            jurl = f"https://www.google.com/about/careers/applications/jobs/results/{jid}"
            item = score_job("Google", title, loc_str, jurl, "GoogleCareers", False, "")
            if item:
                out.append(item)
    return out


def fetch_linkedin_guest(keywords: str, location: str, remote_only: bool = False):
    params = {
        "keywords": keywords,
        "location": location,
        "f_TPR": "r604800",  # Last 7 days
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
        item = score_job(company, title, loc, jurl, "LinkedIn", remote_only or ("remoto" in loc.lower() or "remote" in loc.lower()), pub)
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
    out = []
    for j in data.get("jobs", []):
        title = j.get("title", "")
        company = j.get("companyName", "")
        locs = j.get("locationRestrictions") or ["Worldwide"]
        loc_str = ", ".join(locs) if isinstance(locs, list) else str(locs)
        url = j.get("applicationLink") or j.get("guid") or ""
        sal = ""
        if j.get("minSalary") and j.get("maxSalary"):
            cur = j.get("currency") or "USD"
            sal = f"{cur} {int(j['minSalary']):,}–{int(j['maxSalary']):,}/yr"
        pub = ""
        if j.get("pubDate"):
            try:
                pub = datetime.datetime.fromtimestamp(int(j["pubDate"]), datetime.timezone.utc).strftime("%Y-%m-%d")
            except Exception:
                pass
        item = score_job(company, title, loc_str, url, "Himalayas", True, pub, sal)
        if item:
            out.append(item)
    return out


def main():
    RADAR_DIR.mkdir(parents=True, exist_ok=True)
    seen = {}
    if SEEN_FILE.exists():
        try:
            seen = json.loads(SEEN_FILE.read_text())
        except Exception:
            seen = {}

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
        # Public LinkedIn guest job searches (Last 7 days, zero account risk)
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
                results.extend(f.result())
            except Exception:
                pass

    # Deduplicate by (company, normalized title) so multi-city LinkedIn reposts appear once
    dedup = {}
    for r in results:
        norm_title = re.sub(r"\W+", " ", r["title"].lower()).strip()
        key = (r["company"].lower().strip(), norm_title)
        if key not in dedup or r["score"] > dedup[key]["score"]:
            dedup[key] = r
    jobs = sorted(dedup.values(), key=lambda x: (-x["score"], x["company"], x["title"]))

    today = datetime.datetime.now().strftime("%Y-%m-%d")
    new_count = 0
    for j in jobs:
        if j["url"] not in seen:
            j["is_new"] = True
            seen[j["url"]] = {"first_seen": today, "company": j["company"], "title": j["title"]}
            new_count += 1
        else:
            j["is_new"] = False

    SEEN_FILE.write_text(json.dumps(seen, indent=2, ensure_ascii=False))

    # Split Remote vs São Paulo / Hybrid
    remote_jobs = [j for j in jobs if j["remote"]]
    sp_jobs = [j for j in jobs if not j["remote"]]

    report_path = RADAR_DIR / f"radar_{today}.md"
    lines = [
        f"# Radar Diário de Vagas — {today}",
        "",
        f"Varredura automática em **{len(ASHBY_BOARDS)} boards Ashby + {len(GREENHOUSE_BOARDS)} boards Greenhouse + {len(LEVER_BOARDS)} boards Lever + Google Careers (BR-only) + Workday (Salesforce/Zendesk) + LinkedIn Público (7d) + RemoteOK + Himalayas**.",
        f"**Total encontrado com fit:** `{len(jobs)}` vagas (`{len(remote_jobs)}` Remotas / LATAM + `{len(sp_jobs)}` São Paulo / Híbrido) | **Novas hoje:** `{new_count}`.",
        "",
        "---",
        "",
        "## 🌎 1. Remoto (Brasil / LATAM / Global — Prioridade Home Office & USD)",
        "",
        "| Score | Status | Empresa | Cargo | Local / Geo | Salário | CV | Fonte |",
        "| :---: | :---: | :--- | :--- | :--- | :--- | :--- | :---: |",
    ]
    for j in remote_jobs[:30]:
        st = "🆕" if j["is_new"] else "•"
        loc_short = j["location"][:45]
        lines.append(
            f"| **{j['score']}** | {st} | **{j['company']}** | [{j['title']}]({j['url']}) | {loc_short} | {j['salary'] or '—'} | `{j['cv']}` | {j['source']} |"
        )

    lines += [
        "",
        "---",
        "",
        "## 🏙️ 2. São Paulo / Brasil (Presencial ou Híbrido — Big Tech & AI Unicorns)",
        "",
        "| Score | Status | Empresa | Cargo | Local | Publicada | CV | Fonte |",
        "| :---: | :---: | :--- | :--- | :--- | :---: | :--- | :---: |",
    ]
    for j in sp_jobs[:30]:
        st = "🆕" if j["is_new"] else "•"
        loc_short = j["location"][:45]
        lines.append(
            f"| **{j['score']}** | {st} | **{j['company']}** | [{j['title']}]({j['url']}) | {loc_short} | {j['published'] or '—'} | `{j['cv']}` | {j['source']} |"
        )

    report_path.write_text("\n".join(lines) + "\n")

    # Also write structured JSON snapshot for the Career Command Center dashboard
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
    (RADAR_DIR / "latest.json").write_text(json.dumps(latest_payload, indent=2, ensure_ascii=False))

    print(f"REPORT: {report_path}")
    print(f"TOTAL: {len(jobs)} (remote={len(remote_jobs)}, sp={len(sp_jobs)}, new={new_count})")
    print("\n--- TOP 15 REMOTE ---")
    for j in remote_jobs[:15]:
        print(f"[{j['score']}] {j['company']} — {j['title']} ({j['geo_bucket']} | {j['location'][:40]}) {j['salary']} -> {j['url']}")
    print("\n--- TOP 15 SP ---")
    for j in sp_jobs[:15]:
        print(f"[{j['score']}] {j['company']} — {j['title']} ({j['location'][:40]}) -> {j['url']}")


if __name__ == "__main__":
    main()
