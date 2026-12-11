#!/usr/bin/env python3
"""
Headhunter OS - Local Career Command Center Backend (127.0.0.1 only, White-Label Portable Edition)
Serves the Executive Studio Career Dashboard and exposes JSON APIs for:
  - Live Radar feed (/api/radar) & manual scan trigger (/api/radar/run)
  - Interactive Pipeline CRM (/api/pipeline, /api/pipeline/upsert, /api/pipeline/delete)
  - Express CV Tailoring (/api/tailor) & Resume Inventory (/api/resumes, /api/pdf)
  - JD Sniper (/api/sniper), Interview Simulator (/api/interview, /api/interview/export)
  - Profile Studio (/api/profile/audit), Language Lab (/api/language/eval), Pre-Call Briefing & Career Advisor

Zero third-party dependencies (Python stdlib only).

TODO(security): This server is intentionally scoped as a single-user localhost
(127.0.0.1) personal workstation tool. If ever deployed to a network or multi-user
environment, add OAuth2/OIDC authentication, HttpOnly/Secure session cookies,
synchronizer CSRF tokens, TLS termination, and per-user RBAC.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import datetime
import fcntl
import html as html_lib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

HOST = "127.0.0.1"
PORT = int(os.environ.get("DASHBOARD_PORT", "8787"))

BASE_DIR = Path(__file__).resolve().parent.parent
DASHBOARD_DIR = (BASE_DIR / "dashboard").resolve()
STATIC_DIR = (DASHBOARD_DIR / "static").resolve()
CONFIG_DIR = (BASE_DIR / "config").resolve()
PROFILE_FILE = (CONFIG_DIR / "profile.json").resolve()
PROFILE_EXAMPLE = (CONFIG_DIR / "profile.example.json").resolve()
RADAR_DIR = (BASE_DIR / "radar_diario").resolve()
RADAR_LATEST = (RADAR_DIR / "latest.json").resolve()
PIPELINE_FILE = (DASHBOARD_DIR / "pipeline.json").resolve()
CONTACTS_FILE = (DASHBOARD_DIR / "contacts.json").resolve()
ENV_FILE = (DASHBOARD_DIR / ".env").resolve()
ENV_LOCK_FILE = (DASHBOARD_DIR / ".env.lock").resolve()
INTERVIEWS_DIR = (DASHBOARD_DIR / "interviews").resolve()
RESUMES_DIR = (BASE_DIR / "resumes").resolve()
TAILORED_DIR = (RESUMES_DIR / "tailored").resolve()

RADAR_SCRIPT = (BASE_DIR / "job_radar.py").resolve()
TAILOR_SCRIPT = (BASE_DIR / "tailor_cv.py").resolve()

ALLOWED_LANGS = {"en-US": "English", "pt-BR": "Portuguese (Brazil)", "es-ES": "Spanish"}
ALLOWED_MODES = {
    "recruiter": "Senior Executive Tech Recruiter (initial screening: pitch, motivation, comp expectations, logistics, role fit)",
    "hm": "Hiring Manager / Director of Solutions Engineering & AI Deployment (deep dive on C-level engagements, pre-sales discovery, PoCs, AI agent workflows, stakeholder management)",
    "bar_raiser": "Tough Bar Raiser Interviewer (challenging STAR behavioral questions, probing technical depth vs. business impact, handling objections smoothly)",
}
ALLOWED_STATUSES = {
    "Backlog",
    "Referral Solicitado",
    "Aplicado",
    "Ping Enviado",
    "Triagem RH",
    "Entrevista Técnica / Case",
    "Final / HM",
    "Offer",
    "Encerrado",
}
ALLOWED_TRACKS = {"ai_se", "em", "tam"}
ALLOWED_VOICES = {"Fenrir", "Kore", "Aoede", "Charon", "Puck"}
ALLOWED_AUDIO_MIMES = {"audio/webm", "audio/mp4", "audio/ogg", "audio/wav", "audio/mpeg"}
ALLOWED_CONTACT_TYPES = {"go/refer", "Hiring Manager", "Recruiter", "Executive / VP", "Peer / Mentor"}
ALLOWED_CONTACT_STATUSES = {"Mapear", "Convite Enviado", "Conversando", "Referral Feito", "Aguardando"}
ALLOWED_PLATFORMS = {"LinkedIn", "Glassdoor", "Wellfound", "ATS Bio (Greenhouse/Ashby/Workday)", "GitHub / Portfolio"}

DEFAULT_MAX_BODY_BYTES = 256 * 1024
MEDIA_MAX_BODY_BYTES = 20 * 1024 * 1024
INTERVIEW_MODEL_FALLBACKS = ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-3.8-flash", "gemini-3.1-flash-lite"]

RADAR_LOCK = threading.Lock()
ENV_LOCK = threading.Lock()
LAST_RADAR_RUN = 0.0
RADAR_COOLDOWN_SEC = 10.0

_PATH_LOCKS = {}
_PATH_LOCKS_GUARD = threading.Lock()

_CTRL_SINGLE_RE = re.compile(r"[\r\n\x00-\x1f\x7f\x85\u2028\u2029]+")
_CTRL_MULTI_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x85\u2028\u2029]+")
_BAD_PATH_CHARS_RE = re.compile(r"[\x00\r\n/\\]")
_DATA_URI_B64_RE = re.compile(r"^data:[^;]+;base64,", re.I)

SEED_PIPELINE = []
SEED_CONTACTS = []


def strip_ai_dashes(text: str) -> str:
    return re.sub(r"\s*[\u2014\u2015]\s*", " - ", str(text or "")).replace("\u2013", "-").replace("\u2012", "-")


def clean_dict_dashes(obj):
    if isinstance(obj, str):
        return strip_ai_dashes(obj)
    if isinstance(obj, list):
        return [clean_dict_dashes(x) for x in obj]
    if isinstance(obj, dict):
        return {k: clean_dict_dashes(v) for k, v in obj.items()}
    return obj


def clean_str(val, max_len=240, multiline=False):
    if val is None or isinstance(val, (dict, list, bool)):
        return ""
    s = str(val)
    if multiline:
        s = s.replace("\r\n", "\n").replace("\r", "\n")
        s = _CTRL_MULTI_RE.sub("", s)
    else:
        s = _CTRL_SINGLE_RE.sub(" ", s)
    s = strip_ai_dashes(s).strip()
    return s[:max_len]


def safe_url(val):
    if val is None or isinstance(val, (dict, list, bool)):
        return ""
    s = str(val).strip()
    if not s or len(s) > 600:
        return ""
    if _CTRL_SINGLE_RE.search(s) or any(ch.isspace() for ch in s):
        return ""
    try:
        parsed = urllib.parse.urlparse(s)
        _ = parsed.port
    except ValueError:
        return ""
    if parsed.scheme in ("http", "https") and parsed.netloc and parsed.hostname:
        return s
    return ""


def is_within_dir(target: Path, allowed_dir: Path) -> bool:
    try:
        return target.resolve().is_relative_to(allowed_dir.resolve())
    except (ValueError, OSError):
        return False


def _get_path_lock(path: Path) -> threading.RLock:
    key = str(path.resolve())
    with _PATH_LOCKS_GUARD:
        lk = _PATH_LOCKS.get(key)
        if lk is None:
            lk = threading.RLock()
            _PATH_LOCKS[key] = lk
        return lk


def read_json_safe(path: Path, default_factory):
    expected = default_factory()
    if not path.is_file():
        return expected
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, type(expected)):
            return data
    except Exception:
        pass
    return expected


def update_json_file(path: Path, default_factory, mutator):
    target = path.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    lock_file = target.parent / f".{target.name}.lock"
    rlock = _get_path_lock(target)
    with rlock:
        lock_fd = os.open(str(lock_file), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            current = read_json_safe(target, default_factory)
            updated = mutator(current)
            if updated is None:
                updated = current
            payload = json.dumps(updated, indent=2, ensure_ascii=False).encode("utf-8")
            tmp_path = target.parent / f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:10]}.tmp"
            try:
                with tmp_path.open("wb") as f:
                    f.write(payload)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, target)
            except Exception:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
            return updated
        finally:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(lock_fd)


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


def make_ssl_context():
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def is_configured() -> bool:
    return PROFILE_FILE.is_file()


DEFAULT_GENERIC_PROFILE = {
    "name": "Candidate",
    "brand_tag": "HEADHUNTER",
    "headline": "Senior Tech Professional",
    "location": "São Paulo, Brazil",
    "timezone": "UTC-3",
    "linkedin_url": "",
    "linkedin_summary": "",
    "target_roles": ["Solutions Engineer", "Product Manager"],
    "negative_roles": ["intern", "junior"],
    "confirmed_skills": ["Cloud", "AI", "Analytics"],
    "red_flags": [],
    "salary_target_brl": "R$ 15.000 - 25.000+ CLT",
    "salary_target_usd": "US$ 4.000 - 6.000+/mês Remote",
    "languages": ["Portuguese", "English"],
    "weekly_goal": 10,
    "talking_points": "",
}


def load_profile() -> dict:
    for p in (PROFILE_FILE, PROFILE_EXAMPLE):
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return {**DEFAULT_GENERIC_PROFILE, **data}
            except Exception:
                pass
    return dict(DEFAULT_GENERIC_PROFILE)


def save_profile(profile: dict):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    update_json_file(PROFILE_FILE, dict, lambda _: profile)


def get_gemini_api_key() -> str:
    ev = _CTRL_SINGLE_RE.sub("", os.environ.get("GEMINI_API_KEY", "")).strip()
    if ev:
        return ev
    with ENV_LOCK:
        if ENV_FILE.is_file() and is_within_dir(ENV_FILE, DASHBOARD_DIR):
            try:
                for raw_line in ENV_FILE.read_text(encoding="utf-8", errors="replace").split("\n"):
                    line = raw_line.rstrip("\r").strip()
                    if line.startswith("GEMINI_API_KEY="):
                        val = _CTRL_SINGLE_RE.sub("", line.split("=", 1)[1].strip().strip('"').strip("'")).strip()
                        if val:
                            return val
            except Exception:
                pass
    return ""


def save_gemini_key(api_key: str):
    if not isinstance(api_key, str):
        return
    key = _CTRL_SINGLE_RE.sub("", api_key).strip()[:200]
    if not key:
        return
    DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
    with ENV_LOCK:
        lock_fd = os.open(str(ENV_LOCK_FILE), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            env_map = {}
            if ENV_FILE.is_file():
                try:
                    for raw_line in ENV_FILE.read_text(encoding="utf-8", errors="replace").split("\n"):
                        line = raw_line.rstrip("\r").strip()
                        if not line or line.startswith("#") or "=" not in line:
                            continue
                        k, v = line.split("=", 1)
                        k = _CTRL_SINGLE_RE.sub("", k).strip()
                        v = _CTRL_SINGLE_RE.sub("", v.strip().strip('"').strip("'")).strip()
                        if k and v:
                            env_map[k] = v
                except Exception:
                    pass
            env_map["GEMINI_API_KEY"] = key
            lines = [f"{k}={v}" for k, v in sorted(env_map.items())]
            payload_bytes = ("\n".join(lines) + "\n").encode("utf-8")
            tmp_path = DASHBOARD_DIR / f".env.{os.getpid()}.{uuid.uuid4().hex}.tmp"
            fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(payload_bytes)
                    f.flush()
                    os.fsync(f.fileno())
                os.chmod(tmp_path, 0o600)
                os.replace(tmp_path, ENV_FILE)
            except Exception:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
            os.environ["GEMINI_API_KEY"] = key
        finally:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(lock_fd)


def normalize_audio_b64(val) -> str:
    if not isinstance(val, str):
        return ""
    s = val.strip()
    if not s:
        return ""
    return _DATA_URI_B64_RE.sub("", s).strip()


def normalize_audio_mime(val) -> str:
    raw = str(val or "audio/webm")
    safe_mime = raw.split(";")[0].strip().lower()
    return safe_mime if safe_mime in ALLOWED_AUDIO_MIMES else "audio/webm"


def _is_auth_error(http_status: int, err_msg: str) -> bool:
    low = (err_msg or "").lower()
    if http_status in (401, 403):
        return True
    if http_status == 400 and ("api key" in low or "permission" in low or "invalid key" in low):
        return True
    return False


def parse_interactions_error(resp) -> tuple:
    err_obj = None
    if isinstance(resp, list):
        for item in resp:
            if isinstance(item, dict) and "error" in item:
                err_obj = item["error"]
                break
        if err_obj is None:
            return "invalid_response", "Resposta em lista inesperada da Gemini API."
    elif isinstance(resp, dict) and "error" in resp:
        err_obj = resp["error"]
    if err_obj is None:
        return "", ""
    if isinstance(err_obj, dict):
        code = str(err_obj.get("code") or err_obj.get("status") or "")
        msg = strip_ai_dashes(str(err_obj.get("message") or "Erro na Gemini API"))
        return code, msg
    return "error", strip_ai_dashes(str(err_obj))


def is_transient_gemini_error(code: str, msg: str) -> bool:
    blob = f"{code} {msg}".lower()
    return any(k in blob for k in ("unavailable", "high demand", "overloaded", "resource_exhausted", "rate", "503", "429", "500"))


def is_timeout_gemini_error(code: str, msg: str) -> bool:
    blob = f"{code} {msg}".lower()
    return any(k in blob for k in ("504", "timeout", "deadline"))


def has_gemini_model_output(resp) -> bool:
    if not isinstance(resp, dict):
        return False
    for st in (resp.get("steps") or []):
        if isinstance(st, dict) and st.get("type") == "model_output":
            return True
    return False


def extract_gemini_text(resp) -> str:
    if not isinstance(resp, dict):
        return ""
    parts = []
    for st in (resp.get("steps") or []):
        if isinstance(st, dict) and st.get("type") == "model_output":
            for c in (st.get("content") or []):
                if isinstance(c, dict) and c.get("type") == "text" and isinstance(c.get("text"), str) and c["text"]:
                    parts.append(c["text"])
    return "\n".join(parts).strip()


def extract_gemini_audio(resp):
    if not isinstance(resp, dict):
        return None
    for st in (resp.get("steps") or []):
        if isinstance(st, dict) and st.get("type") == "model_output":
            for c in (st.get("content") or []):
                if isinstance(c, dict) and c.get("type") == "audio" and isinstance(c.get("data"), str) and c["data"]:
                    return {"data": c["data"], "mime_type": str(c.get("mime_type") or "audio/wav")}
    return None


def extract_json_object(raw: str):
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    fence_m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.I)
    candidates = [fence_m.group(1).strip(), text] if fence_m else [text]
    dec = json.JSONDecoder()
    for cand in candidates:
        if not cand:
            continue
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
        idx = 0
        while True:
            pos = cand.find("{", idx)
            if pos < 0:
                break
            try:
                obj, _ = dec.raw_decode(cand, pos)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
            idx = pos + 1
    return None


def post_gemini_interactions(api_key: str, payload: dict, timeout: int = 24):
    url = "https://generativelanguage.googleapis.com/v1beta/interactions"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=make_ssl_context()) as r:
            raw = r.read(25_000_000).decode("utf-8", errors="replace")
            return json.loads(raw), r.status, None
    except urllib.error.HTTPError as e:
        raw = e.read(500_000).decode("utf-8", errors="replace") if e.fp else ""
        try:
            return json.loads(raw), e.code, None
        except Exception:
            return None, e.code, f"HTTP {e.code} na Gemini API."
    except TimeoutError:
        return None, 504, "Timeout na Gemini API."
    except urllib.error.URLError as e:
        if isinstance(getattr(e, "reason", None), (TimeoutError, socket.timeout)):
            return None, 504, "Timeout na Gemini API."
        return None, 503, strip_ai_dashes(f"Falha de rede na Gemini API ({e.reason}).")
    except Exception:
        return None, 500, "Erro de transporte ou JSON invalido na Gemini API."


def call_gemini_transcribe(audio_b64: str, audio_mime: str = "audio/webm", lang: str = "en-US", deadline=None):
    api_key = get_gemini_api_key()
    clean_b64 = normalize_audio_b64(audio_b64)
    if not api_key or not clean_b64:
        return None, "Audio ou API key ausente.", False
    if deadline is None:
        deadline = time.monotonic() + 30.0

    safe_mime = normalize_audio_mime(audio_mime)
    lang_name = ALLOWED_LANGS.get(lang, "English")
    payload = {
        "model": "gemini-3.5-transcribe",
        "input": [{
            "type": "user_input",
            "content": [
                {"type": "audio", "data": clean_b64, "mime_type": safe_mime},
                {"type": "text", "text": f"Transcribe verbatim in {lang_name}. Return only the spoken words."},
            ],
        }],
    }
    last_err = "Falha ao transcrever audio."
    for attempt in range(2):
        rem = deadline - time.monotonic()
        if rem < 3.0:
            return None, "Tempo limite atingido na transcricao.", False
        per_call = max(2, int(min(22.0, rem)))
        resp, http_status, net_err = post_gemini_interactions(api_key, payload, timeout=per_call)
        if net_err:
            last_err = strip_ai_dashes(f"Falha de rede no gemini-3.5-transcribe ({net_err}).")
            if http_status == 504:
                return None, last_err, False
            if attempt == 0 and (deadline - time.monotonic()) > 8.0 and http_status in (429, 500, 502, 503):
                time.sleep(0.8)
                continue
            return None, last_err, False
        err_code, err_msg = parse_interactions_error(resp)
        if err_msg:
            last_err = strip_ai_dashes(err_msg)
            if _is_auth_error(http_status, err_msg):
                return None, strip_ai_dashes(f"API Key invalida ou sem permissao ({err_msg})."), True
            if http_status == 504 or is_timeout_gemini_error(err_code or str(http_status), err_msg):
                return None, last_err, False
            if attempt == 0 and is_transient_gemini_error(err_code or str(http_status), err_msg) and (deadline - time.monotonic()) > 8.0:
                time.sleep(0.9)
                continue
            return None, last_err, False

        txt = strip_ai_dashes(extract_gemini_text(resp))
        if txt:
            return txt, None, False
        if has_gemini_model_output(resp):
            return "", None, False
        return None, "Sem saida de transcricao - acionando fallback multimodal.", False
    return None, strip_ai_dashes(last_err), False


def call_gemini_tts(text: str, lang: str, voice: str = "Fenrir", deadline=None):
    api_key = get_gemini_api_key()
    if not api_key or not text:
        return None
    if deadline is not None and (deadline - time.monotonic()) < 6.0:
        return None
    if voice not in ALLOWED_VOICES:
        voice = "Fenrir"
    clean_text = strip_ai_dashes(re.sub(r"[*#`_]+", "", text)).strip()[:1400]
    style_by_lang = {
        "en-US": "warm, confident senior tech interviewer in Silicon Valley, natural conversational pace and subtle pauses",
        "pt-BR": "entrevistador executivo brasileiro natural, acolhedor e confiante, ritmo conversacional realista sem parecer locutor",
        "es-ES": "entrevistador ejecutivo latinoamericano natural y cercano, ritmo conversacional realista",
    }
    for tts_model in ("gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts"):
        if deadline is not None:
            rem = deadline - time.monotonic()
            if rem < 6.0:
                return None
            per_call = max(2, int(min(22.0, rem)))
        else:
            per_call = 22
        payload = {
            "model": tts_model,
            "input": [{
                "type": "user_input",
                "content": [{
                    "type": "text",
                    "text": clean_text,
                    "annotations": [{
                        "type": "speech_metadata",
                        "style": style_by_lang.get(lang, style_by_lang["en-US"]),
                    }],
                }],
            }],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": voice}]},
        }
        resp, _, net_err = post_gemini_interactions(api_key, payload, timeout=per_call)
        if net_err or not isinstance(resp, dict):
            continue
        _, err_msg = parse_interactions_error(resp)
        if err_msg:
            continue
        audio_obj = extract_gemini_audio(resp)
        if audio_obj:
            audio_obj["model"] = tts_model
            return audio_obj
    return None


def call_gemini_interview(
    company: str,
    role: str,
    cv_track: str,
    lang: str,
    mode: str,
    history: list,
    action: str,
    audio_b64: str = "",
    audio_mime: str = "audio/webm",
    voice: str = "Fenrir",
    enable_tts: bool = True,
):
    api_key = get_gemini_api_key()
    if not api_key:
        return None, None, None, None, "GEMINI_API_KEY nao configurada no servidor local."

    deadline = time.monotonic() + 80.0
    lang_name = ALLOWED_LANGS.get(lang, "English")
    persona = ALLOWED_MODES.get(mode, ALLOWED_MODES["hm"])

    prof = load_profile()
    cand_name = clean_str(prof.get("name"), 100) or "Candidate"
    cand_headline = clean_str(prof.get("headline"), 180) or "Tech Professional"
    cand_skills = ", ".join(str(x) for x in (prof.get("confirmed_skills") or []) if x)
    cand_flags = ", ".join(str(x) for x in (prof.get("red_flags") or []) if x)
    tp_excerpt = strip_ai_dashes(f"{prof.get('linkedin_summary', '')}\n\n{prof.get('talking_points', '')}")[:3200]

    system_prompt = (
        f"You are acting as a {persona} interviewing {cand_name} ({cand_headline}) for the role of "
        f"'{role or 'Target Role'}' at '{company or 'a top global tech company'}' "
        f"(resume track submitted: {cv_track or 'Primary'}).\n"
        f"CRITICAL LANGUAGE RULE: Conduct the ENTIRE interview strictly in {lang_name}.\n"
        "CANDIDATE REAL BACKGROUND (use ONLY to probe authentically; NEVER invent metrics/degrees/clients not listed, and NEVER use AI em-dashes - use ASCII hyphen -):\n"
        f"- Location/Timezone: {prof.get('location', '')} ({prof.get('timezone', '')})\n"
        f"- Confirmed skills: {cand_skills}\n"
        f"- Honest boundaries / red flags to probe gently: {cand_flags}\n"
        f"CANDIDATE SUMMARY & TALKING POINTS:\n{tp_excerpt}\n\n"
    )

    if action == "scorecard":
        system_prompt += (
            f"The interview is now OVER. Respond in {lang_name} with a sharp, executive Scorecard containing:\n"
            "1. Overall Score (0-100) + 1-line Hiring Decision (Strong Hire / Hire / Lean Hire / No Hire)\n"
            "2. Top 3 Strengths demonstrated in the candidate's answers\n"
            "3. Top 3 Gaps / Red Flags to fix before the real interview\n"
            "4. Spoken Fluency, Tone & Executive Presence note\n"
            "5. One rewritten '10/10 Model Answer' upgrading the candidate's weakest answer using verified candidate background.\n"
            "Be direct, constructive, and concise. Never use em-dashes."
        )
    else:
        system_prompt += (
            "CONVERSATION RULES:\n"
            "- Speak naturally like a real human interviewer on a video call - NO robotic phrasing, NO bullet lists, NO markdown formatting.\n"
            "- Ask ONE sharp, realistic interview question at a time.\n"
            "- Keep each response concise (2 to 4 spoken sentences max) so it flows naturally as spoken audio.\n"
            "- React briefly and authentically to the candidate's previous answer before asking your follow-up or next question.\n"
            "- Never break character until a scorecard is requested."
        )

    clean_audio_b64 = normalize_audio_b64(audio_b64)
    safe_mime = normalize_audio_mime(audio_mime)

    pre_transcript = ""
    send_inline_audio = False
    if clean_audio_b64 and action == "reply":
        tr_text, tr_err, tr_auth = call_gemini_transcribe(clean_audio_b64, safe_mime, lang, deadline=deadline)
        if tr_auth:
            return None, None, None, None, strip_ai_dashes(tr_err or "API Key invalida.")
        if tr_text:
            pre_transcript = strip_ai_dashes(tr_text)
        elif tr_err is None and tr_text == "":
            return None, None, None, None, "Nao detectei fala no audio gravado (microfone mudo ou muito baixo). Verifique o microfone e tente novamente."
        else:
            send_inline_audio = True

    steps = []
    for msg in (history or [])[-16:]:
        if not isinstance(msg, dict):
            continue
        txt = clean_str(msg.get("text"), 2500, multiline=True)
        if not txt or txt.startswith("[Áudio multimodal") or txt.startswith("[Audio multimodal"):
            continue
        step_type = "model_output" if msg.get("role") == "interviewer" else "user_input"
        steps.append({"type": step_type, "content": [{"type": "text", "text": txt}]})

    if action == "start":
        steps = [{
            "type": "user_input",
            "content": [{"type": "text", "text": f"Start the interview now in {lang_name} with a natural spoken greeting and your first question."}],
        }]
    elif action == "scorecard":
        steps.append({
            "type": "user_input",
            "content": [{"type": "text", "text": f"Please end the interview now and provide my full Executive Scorecard in {lang_name}."}],
        })
    elif pre_transcript and action == "reply":
        steps.append({
            "type": "user_input",
            "content": [{"type": "text", "text": pre_transcript}],
        })
    elif send_inline_audio and clean_audio_b64 and action == "reply":
        steps.append({
            "type": "user_input",
            "content": [
                {"type": "audio", "data": clean_audio_b64, "mime_type": safe_mime},
                {
                    "type": "text",
                    "text": (
                        f"Listen to the candidate's spoken answer above and respond in {lang_name} using EXACTLY this two-part format:\n"
                        "[TRANSCRIPT]\n"
                        "(accurate, clean verbatim transcript of what the candidate said in the audio)\n"
                        "[REPLY]\n"
                        "(your natural spoken interviewer response and next question, 2 to 4 sentences, no markdown)"
                    ),
                },
            ],
        })
    elif not steps:
        steps.append({
            "type": "user_input",
            "content": [{"type": "text", "text": f"Start the interview now in {lang_name} with a natural spoken greeting and your first question."}],
        })

    last_err = "Falha ao chamar a Gemini API."
    reply = ""
    used_model = INTERVIEW_MODEL_FALLBACKS[0]

    for model_name in INTERVIEW_MODEL_FALLBACKS:
        if deadline - time.monotonic() < 4.0:
            last_err = "Tempo limite da requisicao atingido durante o fallback."
            break
        payload = {
            "model": model_name,
            "system_instruction": system_prompt,
            "input": steps,
            "generation_config": {"temperature": 0.7, "max_output_tokens": 950},
        }
        for attempt in range(2):
            rem = deadline - time.monotonic()
            if rem < 2.0:
                last_err = "Tempo limite da requisicao atingido."
                break
            per_call = max(2, int(min(22.0, rem)))
            resp, http_status, net_err = post_gemini_interactions(api_key, payload, timeout=per_call)
            if net_err:
                last_err = strip_ai_dashes(f"{model_name}: {net_err}")
                if http_status == 504:
                    break
                if attempt == 0 and http_status in (429, 500, 502, 503) and (deadline - time.monotonic()) > 8.0:
                    time.sleep(0.9)
                    continue
                break

            err_code, err_msg = parse_interactions_error(resp)
            if err_msg:
                last_err = strip_ai_dashes(f"{model_name}: {err_msg}")
                if _is_auth_error(http_status, err_msg):
                    return None, pre_transcript or None, None, None, strip_ai_dashes(f"API Key invalida ({err_msg}).")
                if http_status == 504 or is_timeout_gemini_error(err_code or str(http_status), err_msg):
                    break
                if attempt == 0 and is_transient_gemini_error(err_code or str(http_status), err_msg) and (deadline - time.monotonic()) > 8.0:
                    time.sleep(0.9)
                    continue
                break

            candidate_reply = extract_gemini_text(resp)
            if candidate_reply:
                reply = candidate_reply
                used_model = model_name
                break
            last_err = f"{model_name} nao retornou texto."
            break
        if reply:
            break

    if not reply:
        return None, pre_transcript or None, None, None, strip_ai_dashes(last_err)

    transcript = pre_transcript
    if send_inline_audio:
        if "[REPLY]" in reply:
            parts = reply.split("[REPLY]", 1)
            tr_part = parts[0].replace("[TRANSCRIPT]", "").strip()
            rep_part = parts[1].replace("[TRANSCRIPT]", "").strip()
            if tr_part:
                transcript = tr_part
            if not rep_part:
                return None, strip_ai_dashes(transcript) or None, None, None, "Modelo retornou resposta vazia apos [REPLY]. Tente reenviar."
            reply = rep_part
        else:
            reply = reply.replace("[TRANSCRIPT]", "").strip()
            if not reply:
                return None, strip_ai_dashes(transcript) or None, None, None, "Modelo retornou resposta vazia."

    reply = strip_ai_dashes(reply)
    transcript = strip_ai_dashes(transcript)
    audio_out = None
    if enable_tts and action != "scorecard":
        audio_out = call_gemini_tts(reply, lang, voice, deadline=deadline)

    model_label = f"{used_model} + 3.5-transcribe" if pre_transcript else used_model
    return reply, transcript, audio_out, model_label, None


def call_gemini_json(prompt: str, audio_b64: str = "", audio_mime: str = "audio/webm", lang: str = "en-US"):
    api_key = get_gemini_api_key()
    if not api_key:
        return None, "GEMINI_API_KEY nao configurada."

    deadline = time.monotonic() + 80.0
    clean_audio_b64 = normalize_audio_b64(audio_b64)
    safe_mime = normalize_audio_mime(audio_mime)

    tr_text = ""
    use_inline_audio = False
    if clean_audio_b64:
        t_out, t_err, t_auth = call_gemini_transcribe(clean_audio_b64, safe_mime, lang, deadline=deadline)
        if t_auth:
            return None, strip_ai_dashes(t_err or "API Key invalida.")
        if t_out:
            tr_text = strip_ai_dashes(t_out)
        elif t_err is None and t_out == "":
            return None, "Nao detectei fala no audio gravado. Verifique o microfone e tente novamente."
        else:
            use_inline_audio = True

    content = []
    if use_inline_audio and clean_audio_b64:
        content.append({"type": "audio", "data": clean_audio_b64, "mime_type": safe_mime})

    final_prompt = prompt
    if tr_text:
        final_prompt += f"\n\nVERBATIM SPOKEN TRANSCRIPT (via gemini-3.5-transcribe):\n{tr_text}"
    content.append({"type": "text", "text": final_prompt})

    last_err = "Falha ao chamar Gemini API."
    for model_name in INTERVIEW_MODEL_FALLBACKS:
        if deadline - time.monotonic() < 4.0:
            last_err = "Tempo limite da requisicao atingido."
            break
        payload = {
            "model": model_name,
            "input": [{"type": "user_input", "content": content}],
            "generation_config": {"temperature": 0.35, "max_output_tokens": 1500},
        }
        for attempt in range(2):
            rem = deadline - time.monotonic()
            if rem < 2.0:
                last_err = "Tempo limite da requisicao atingido."
                break
            per_call = max(2, int(min(22.0, rem)))
            resp, http_status, net_err = post_gemini_interactions(api_key, payload, timeout=per_call)
            if net_err:
                last_err = strip_ai_dashes(f"{model_name}: {net_err}")
                if http_status == 504:
                    break
                if attempt == 0 and http_status in (429, 500, 502, 503) and (deadline - time.monotonic()) > 8.0:
                    time.sleep(0.9)
                    continue
                break
            err_code, err_msg = parse_interactions_error(resp)
            if err_msg:
                last_err = strip_ai_dashes(f"{model_name}: {err_msg}")
                if _is_auth_error(http_status, err_msg):
                    return None, strip_ai_dashes(f"API Key invalida ({err_msg}).")
                if http_status == 504 or is_timeout_gemini_error(err_code or str(http_status), err_msg):
                    break
                if attempt == 0 and is_transient_gemini_error(err_code or str(http_status), err_msg) and (deadline - time.monotonic()) > 8.0:
                    time.sleep(0.9)
                    continue
                break
            raw_txt = extract_gemini_text(resp)
            if not raw_txt:
                last_err = f"{model_name} retornou vazio."
                break
            obj = extract_json_object(raw_txt)
            if isinstance(obj, dict):
                parsed = clean_dict_dashes(obj)
                if tr_text and not parsed.get("transcript"):
                    parsed["transcript"] = tr_text
                return parsed, None
            last_err = f"{model_name} nao retornou objeto JSON valido."
            break
    return None, strip_ai_dashes(last_err)


def call_gemini_advisor(history: list, message: str):
    api_key = get_gemini_api_key()
    if not api_key:
        return None, "GEMINI_API_KEY nao configurada. Adicione no Setup / Trocar Perfil."

    prof = load_profile()
    analytics = compute_analytics()
    pipe = load_pipeline()
    pipe_summary = ", ".join(f"{p.get('company')} ({p.get('status')})" for p in pipe[:10] if isinstance(p, dict)) or "Nenhuma vaga no pipeline ainda"

    system_prompt = (
        f"Voce e um Partner Senior de Consultoria de Carreira Executiva aconselhando {prof.get('name', 'o candidato')} em Portugues (BR). "
        "Seja direto, estrategico, empatico e 100% honesto (sem puxar saco). Nunca use travessao de IA (use hifen normal -).\n"
        "CONTEXTO REAL DO CLIENTE:\n"
        f"- Headline: {prof.get('headline', '')}\n"
        f"- Localizacao: {prof.get('location', '')} ({prof.get('timezone', '')})\n"
        f"- Cargos-alvo: {', '.join(str(x) for x in (prof.get('target_roles') or []) if x)}\n"
        f"- Skills confirmadas: {', '.join(str(x) for x in (prof.get('confirmed_skills') or []) if x)}\n"
        f"- Red flags / limites: {', '.join(str(x) for x in (prof.get('red_flags') or []) if x)}\n"
        f"- Meta salarial: {prof.get('salary_target_brl', '')} | {prof.get('salary_target_usd', '')}\n"
        f"- Pipeline atual ({len(pipe)} vagas): {pipe_summary}\n"
        f"- Radar atual: {analytics.get('total_jobs', 0)} vagas com fit, score medio {analytics.get('avg_score', 0)}.\n"
        f"- Resumo / LinkedIn:\n{strip_ai_dashes(str(prof.get('linkedin_summary', '')))[:3000]}\n"
        f"- Talking Points:\n{strip_ai_dashes(str(prof.get('talking_points', '')))[:1500]}\n\n"
        "Use Markdown limpo (### titulos, **negrito**, bullets curtos) e sempre de recomendacoes acionaveis (cursos, certificacoes, pivos de cargo, prazos)."
    )

    steps = []
    for m in (history or [])[-14:]:
        if not isinstance(m, dict):
            continue
        st_type = "model_output" if m.get("role") == "advisor" else "user_input"
        t = clean_str(m.get("text"), 2500, multiline=True)
        if t:
            steps.append({"type": st_type, "content": [{"type": "text", "text": t}]})
    if message:
        steps.append({"type": "user_input", "content": [{"type": "text", "text": message}]})

    deadline = time.monotonic() + 80.0
    last_err = "Nao foi possivel consultar o Career Advisor agora."
    for model_name in INTERVIEW_MODEL_FALLBACKS:
        rem = deadline - time.monotonic()
        if rem < 4.0:
            last_err = "Tempo limite da requisicao atingido."
            break
        payload = {
            "model": model_name,
            "system_instruction": system_prompt,
            "input": steps,
            "generation_config": {"temperature": 0.65, "max_output_tokens": 1200},
        }
        per_call = max(2, int(min(24.0, rem)))
        resp, http_status, net_err = post_gemini_interactions(api_key, payload, timeout=per_call)
        if net_err:
            last_err = strip_ai_dashes(f"{model_name}: {net_err}")
            continue
        _, err_msg = parse_interactions_error(resp)
        if err_msg:
            last_err = strip_ai_dashes(f"{model_name}: {err_msg}")
            if _is_auth_error(http_status, err_msg):
                return None, strip_ai_dashes(f"API Key invalida ({err_msg}).")
            continue
        out = extract_gemini_text(resp)
        if out:
            return strip_ai_dashes(out), None
    return None, strip_ai_dashes(last_err)


def audit_profile(platform: str, target_role: str, profile_text: str):
    prof = load_profile()
    prompt = (
        f"Voce e um Recruiter Executivo Senior e Especialista em SEO de Perfis ({platform}).\n"
        f"Avalie o perfil de {prof.get('name', 'Candidate')} abaixo para o cargo-alvo '{target_role or prof.get('headline', 'Senior Tech Role')}' na plataforma '{platform}'.\n"
        "Use APENAS fatos reais presentes no texto do perfil abaixo (nao invente metricas, diplomas ou ferramentas). Nunca use travessao de IA (use hifen -).\n"
        "Responda APENAS com um JSON valido (sem markdown em volta) exatamente neste schema:\n"
        "{\n"
        '  "overall_score": 0-100,\n'
        '  "status": "100% READY" | "QUASE LA - AJUSTES FINOS" | "PRECISA OTIMIZAR",\n'
        '  "summary": "2 frases diretas avaliando o perfil",\n'
        '  "kpis": [\n'
        '    {"label": "ATS & Recruiter SEO", "score": 0-100},\n'
        '    {"label": "Impacto Executivo & Metricas", "score": 0-100},\n'
        '    {"label": "Clareza de Posicionamento", "score": 0-100},\n'
        '    {"label": "Readiness Internacional (EN/LATAM)", "score": 0-100},\n'
        '    {"label": "Credibilidade & Prova Social", "score": 0-100},\n'
        '    {"label": "Fit p/ Plataforma", "score": 0-100}\n'
        "  ],\n"
        '  "strengths": ["ponto forte 1", "ponto forte 2", "ponto forte 3"],\n'
        '  "improvements": ["acao concreta 1", "acao concreta 2", "acao concreta 3"],\n'
        '  "optimized_copy": "Versao pronta e otimizada de Headline + Bio/About adaptada para esta plataforma (pronta para copiar e colar)"\n'
        "}\n\n"
        f"PERFIL PARA AUDITORIA:\n{profile_text[:10000]}"
    )
    return call_gemini_json(prompt)


def evaluate_language(lang: str, topic: str, text_input: str = "", audio_b64: str = "", audio_mime: str = "audio/webm"):
    lang_name = ALLOWED_LANGS.get(lang, "English")
    prompt = (
        f"You are an International Executive Language Assessor (CEFR certified) evaluating a candidate's spoken/written fluency in {lang_name}.\n"
        f"Prompt given to candidate: '{topic}'.\n"
        "Evaluate HONESTLY (do not flatter artificially). Never use AI em-dashes.\n"
        "Return ONLY valid JSON (no markdown fences) in Portuguese (for the feedback labels) with this exact schema:\n"
        "{\n"
        '  "overall_score": 0-100,\n'
        '  "cefr": "B1" | "B2" | "C1" | "C2",\n'
        '  "interview_readiness": "Pronto p/ Big Tech Global" | "Pronto c/ Polimento" | "Treinar Fluencia",\n'
        '  "transcript": "verbatim transcript of what the candidate said/wrote in the target language",\n'
        '  "kpis": [\n'
        '    {"label": "Pronuncia & Clareza", "score": 0-100},\n'
        '    {"label": "Vocabulario Executivo", "score": 0-100},\n'
        '    {"label": "Gramatica & Estrutura", "score": 0-100},\n'
        '    {"label": "Ritmo & Confianca", "score": 0-100},\n'
        '    {"label": "Concisao Executiva", "score": 0-100}\n'
        "  ],\n"
        '  "strengths": ["acerto 1", "acerto 2"],\n'
        '  "upgrades": ["Voce disse X -> Fale Y (explicacao curta)", "ajuste 2", "ajuste 3"]\n'
        "}\n"
    )
    if text_input and not audio_b64:
        prompt += f"\nCANDIDATE TEXT ({lang_name}):\n{text_input[:4000]}"
    return call_gemini_json(prompt, audio_b64=audio_b64, audio_mime=audio_mime, lang=lang)


def call_gemini_briefing(company: str, role: str):
    api_key = get_gemini_api_key()
    if not api_key:
        return None, "GEMINI_API_KEY nao configurada."
    prof = load_profile()
    skills_txt = ", ".join(str(x) for x in (prof.get("confirmed_skills") or []) if x)
    prompt = (
        f"Voce e um Headhunter Executivo preparando {prof.get('name', 'o candidato')} ({prof.get('headline', '')}, "
        f"skills: {skills_txt}) "
        f"para uma entrevista na empresa '{company}' para o cargo '{role or 'Target Role'}'.\n"
        "Nunca use travessao de IA (use hifen normal -). Gere um Dossie Executivo Pre-Call direto, cirurgico e em Portugues com estas 5 secoes curtas:\n"
        "### 1. Contexto & Estrategia da Empresa\n"
        "### 2. Dores Provaveis do Hiring Manager\n"
        "### 3. Ponte de Valor (Como conectar a experiencia real do candidato a dor deles)\n"
        "### 4. 3 Perguntas Matadoras para Fazer no Final da Call (em Ingles e Portugues)\n"
        "### 5. 2 Objecoes Provaveis & Como Neutralizar\n"
        "Seja conciso, tatico e sem cliches."
    )
    deadline = time.monotonic() + 80.0
    last_err = "Nao foi possivel gerar o dossie agora. Tente novamente em instantes."
    for model_name in INTERVIEW_MODEL_FALLBACKS:
        rem = deadline - time.monotonic()
        if rem < 4.0:
            last_err = "Tempo limite da requisicao atingido."
            break
        payload = {
            "model": model_name,
            "input": [{"type": "user_input", "content": [{"type": "text", "text": prompt}]}],
            "generation_config": {"temperature": 0.65, "max_output_tokens": 1100},
        }
        per_call = max(2, int(min(24.0, rem)))
        resp, http_status, net_err = post_gemini_interactions(api_key, payload, timeout=per_call)
        if net_err:
            last_err = strip_ai_dashes(f"{model_name}: {net_err}")
            continue
        _, err_msg = parse_interactions_error(resp)
        if err_msg:
            last_err = strip_ai_dashes(f"{model_name}: {err_msg}")
            if _is_auth_error(http_status, err_msg):
                return None, strip_ai_dashes(f"API Key invalida ({err_msg}).")
            continue
        out = extract_gemini_text(resp)
        if out:
            return strip_ai_dashes(out), None
    return None, strip_ai_dashes(last_err)


def ensure_pipeline_file():
    DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
    if not PIPELINE_FILE.exists():
        update_json_file(PIPELINE_FILE, list, lambda cur: cur if cur else [dict(x) for x in SEED_PIPELINE])


def load_pipeline():
    ensure_pipeline_file()
    return read_json_safe(PIPELINE_FILE, list)


def ensure_contacts_file():
    DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
    if not CONTACTS_FILE.exists():
        update_json_file(CONTACTS_FILE, list, lambda cur: cur if cur else [dict(x) for x in SEED_CONTACTS])


def load_contacts():
    ensure_contacts_file()
    return read_json_safe(CONTACTS_FILE, list)


def is_safe_public_url(url: str) -> bool:
    if not isinstance(url, str) or not url.strip():
        return False
    u = url.strip()
    if _CTRL_SINGLE_RE.search(u) or any(ch.isspace() for ch in u):
        return False
    try:
        parsed = urllib.parse.urlparse(u)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return False
    if parsed.scheme not in ("https", "http") or not hostname:
        return False
    host = hostname.lower().rstrip(".")
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local") or host.endswith(".internal"):
        return False
    try:
        infos = socket.getaddrinfo(host, port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
        if not infos:
            return False
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if not (
                ip.is_global
                and not (
                    ip.is_private
                    or ip.is_loopback
                    or ip.is_link_local
                    or ip.is_multicast
                    or ip.is_reserved
                    or ip.is_unspecified
                )
            ):
                return False
    except Exception:
        return False
    return True


def _html_to_clean_lines(raw_html: str, min_len: int = 12) -> str:
    spaced = re.sub(r"</(?:p|li|h[1-6]|div|section|article|tr)[^>]*>|<br\s*/?>", "\n", raw_html or "", flags=re.I)
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", spaced))
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines() if len(ln.strip()) >= min_len]
    return strip_ai_dashes("\n".join(lines)[:16000])


def _extract_structured_jd(raw: str, host: str):
    for blk in re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', raw, re.S | re.I):
        payload_txt = blk.strip()
        if not payload_txt:
            continue
        parsed_ld = None
        for candidate in (payload_txt, html_lib.unescape(payload_txt)):
            try:
                parsed_ld = json.loads(candidate)
                break
            except Exception:
                continue
        if parsed_ld is None:
            continue
        nodes = parsed_ld if isinstance(parsed_ld, list) else [parsed_ld]
        expanded = []
        for item in nodes:
            if isinstance(item, dict):
                if isinstance(item.get("@graph"), list):
                    expanded.extend(g for g in item["@graph"] if isinstance(g, dict))
                expanded.append(item)
        for obj in expanded:
            types = obj.get("@type")
            type_list = [str(t).lower() for t in (types if isinstance(types, list) else [types]) if t]
            if not any("jobposting" in t for t in type_list):
                continue
            g_role = strip_ai_dashes(str(obj.get("title") or obj.get("name") or "")).strip()[:140]
            org = obj.get("hiringOrganization")
            g_co = ""
            if isinstance(org, dict):
                g_co = str(org.get("name") or "").strip()
            elif isinstance(org, str):
                g_co = org.strip()
            parts = []
            for key in ("description", "responsibilities", "qualifications", "skills"):
                val = obj.get(key)
                if isinstance(val, str) and val.strip():
                    parts.append(_html_to_clean_lines(val, min_len=8))
            jd_body = strip_ai_dashes("\n\n".join(p for p in parts if p)).strip()
            if len(jd_body) >= 80:
                return (strip_ai_dashes(g_co)[:100] or "Target Company"), g_role, jd_body[:16000]

    if host == "gupy.io" or host.endswith(".gupy.io"):
        m_next = re.search(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', raw, re.S)
        if m_next:
            try:
                nd = json.loads(m_next.group(1))
                pp = nd.get("props", {}).get("pageProps", {}) if isinstance(nd, dict) else {}
                job = pp.get("job") if isinstance(pp, dict) else None
                if isinstance(job, dict) and job.get("name"):
                    g_role = strip_ai_dashes(str(job.get("name") or "")).strip()[:140]
                    co_obj = job.get("company") if isinstance(job.get("company"), dict) else {}
                    g_co = strip_ai_dashes(str(co_obj.get("name") or host.split(".")[0].capitalize())).strip()[:100]
                    parts = []
                    for field in ("description", "responsibilities", "prerequisites", "additionalInformation"):
                        val = job.get(field)
                        if isinstance(val, str) and val.strip():
                            parts.append(_html_to_clean_lines(val, min_len=8))
                    jd_body = strip_ai_dashes("\n\n".join(p for p in parts if p)).strip()
                    if len(jd_body) >= 60:
                        return g_co, g_role, jd_body[:16000]
            except Exception:
                pass
    return None


def fetch_jd_from_url(url: str):
    if not is_safe_public_url(url):
        return None, None, None, "URL bloqueada ou invalida (apenas links publicos HTTPS sao permitidos)."
    try:
        parsed = urllib.parse.urlparse(url.strip())
        host = (parsed.hostname or "").lower().rstrip(".")
    except ValueError:
        return None, None, None, "URL invalida."

    fetch_url = url.strip()
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        qs = urllib.parse.parse_qs(parsed.query)
        job_id = (qs.get("currentJobId", [""])[0] or "").strip()
        if not job_id:
            m_id = re.search(r"/jobs/view/(?:[^/?#]*-)?(\d+)", parsed.path or "")
            if m_id:
                job_id = m_id.group(1)
        if job_id and job_id.isdigit():
            fetch_url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"

    class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
        max_redirections = 5

        def redirect_request(self, req, fp, code, msg, headers, newurl):
            resolved = urllib.parse.urljoin(req.full_url, newurl)
            if not is_safe_public_url(resolved):
                raise urllib.error.URLError("Redirect para host interno bloqueado.")
            return super().redirect_request(req, fp, code, msg, headers, resolved)

    try:
        opener = urllib.request.build_opener(
            SafeRedirectHandler(),
            urllib.request.HTTPSHandler(context=make_ssl_context()),
        )
        req = urllib.request.Request(fetch_url, headers={"User-Agent": "Mozilla/5.0"})
        with opener.open(req, timeout=12) as resp:
            raw = resp.read(2_000_000).decode("utf-8", errors="replace")
    except Exception:
        return None, None, None, "Nao foi possivel carregar o link (site protegido, redirect bloqueado ou timeout). Cole o texto da JD manualmente."

    if not raw or len(raw) < 120:
        return None, None, None, "Pagina retornou conteudo vazio. Cole o texto da JD manualmente."

    if "jobs-guest/jobs/api/jobPosting/" in fetch_url:
        m_t = re.search(r'class="top-card-layout__title[^"]*"[^>]*>(.*?)</h2>', raw, re.S)
        m_c = re.search(r'class="topcard__org-name-link[^"]*"[^>]*>(.*?)</a>', raw, re.S)
        m_d = re.search(r'class="show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>', raw, re.S)
        g_role = html_lib.unescape(re.sub(r"<[^>]+>", " ", m_t.group(1))).strip() if m_t else ""
        g_co = html_lib.unescape(re.sub(r"<[^>]+>", " ", m_c.group(1))).strip() if m_c else ""
        jd_body = html_lib.unescape(re.sub(r"<[^>]+>", "\n", m_d.group(1))).strip() if m_d else ""
        if jd_body and len(jd_body) > 80:
            return (
                strip_ai_dashes(g_co or "LinkedIn"),
                strip_ai_dashes(re.sub(r"\s+", " ", g_role)),
                strip_ai_dashes(jd_body[:16000]),
                None,
            )
        return None, None, None, "O LinkedIn limitou a leitura automatica deste link (authwall). Cole o texto da JD no campo abaixo para o match exato."

    structured = _extract_structured_jd(raw, host)
    if structured:
        s_co, s_role, s_jd = structured
        if s_co == "Target Company" and (host == "google.com" or host.endswith(".google.com")):
            s_co = "Google"
        return s_co, s_role, s_jd, None

    m_title = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
    page_title = strip_ai_dashes(html_lib.unescape(re.sub(r"\s+", " ", m_title.group(1))).strip()) if m_title else ""

    cleaned = re.sub(r"<script\b.*?</script>|<style\b.*?</style>|<noscript\b.*?</noscript>", " ", raw, flags=re.S | re.I)
    text = html_lib.unescape(re.sub(r"<[^>]+>", "\n", cleaned))
    lines = [re.sub(r"\s+", " ", l).strip() for l in text.splitlines() if len(l.strip()) > 20]
    jd_text = strip_ai_dashes("\n".join(lines)[:16000])

    if len(jd_text) < 120:
        m_meta = re.search(r'<meta[^>]+(?:name=["\']description["\']|property=["\']og:description["\'])[^>]+content=["\'](.*?)["\']', raw, re.S | re.I)
        if m_meta:
            meta_txt = strip_ai_dashes(html_lib.unescape(m_meta.group(1)).strip())
            if len(meta_txt) >= 80:
                jd_text = meta_txt[:16000]

    clean_host = host[4:] if host.startswith("www.") else host
    guess_company = clean_host.split(".")[0].capitalize() if clean_host else "Target Company"
    guess_role = page_title[:120]
    if " @ " in page_title:
        parts = page_title.split(" @ ", 1)
        guess_role = parts[0].strip()
        guess_company = parts[1].split("|")[0].split("-")[0].strip()
    elif " at " in page_title:
        parts = page_title.split(" at ", 1)
        guess_role = parts[0].strip()
        guess_company = parts[1].split("|")[0].split("-")[0].strip()
    elif " - " in page_title:
        parts = [p.strip() for p in page_title.split(" - ") if p.strip()]
        if len(parts) >= 2:
            guess_role = parts[0]
            guess_company = parts[1]

    if clean_host == "google.com" or clean_host.endswith(".google.com"):
        guess_company = "Google"
    if len(jd_text.strip()) < 80:
        return None, None, None, "A pagina exige JavaScript ou bloqueou leitura automatica. Cole o texto da JD manualmente."
    return strip_ai_dashes(guess_company), strip_ai_dashes(guess_role), jd_text, None


def _compile_jd_terms(terms):
    compiled = []
    for t in terms:
        clean_t = str(t or "").strip()
        if not clean_t:
            continue
        if clean_t.lower() == "c++":
            compiled.append(re.compile(r"(?<![A-Za-z0-9_])c\+\+(?![A-Za-z0-9_])", re.I))
        else:
            compiled.append(re.compile(r"(?<!\w)" + re.escape(clean_t) + r"(?!\w)", re.I))
    return compiled


_JD_STRENGTH_CATALOG = [
    ("Google Cloud / GCP", _compile_jd_terms(["gcp", "google cloud", "bigquery", "cloud space", "google workspace"])),
    ("Agentic AI & LLMs", _compile_jd_terms(["agentic", "ai agent", "llm", "llms", "genai", "generative ai", "prompt engineering", "mcp", "model context protocol", "rag", "evals"])),
    ("Solutions Engineering / Pre-Sales", _compile_jd_terms(["solutions engineer", "sales engineer", "solutions consultant", "pre-sales", "presales", "poc", "proof of concept", "technical discovery", "demo"])),
    ("Enterprise / C-Level Engagement", _compile_jd_terms(["c-level", "c-suite", "executive", "enterprise", "stakeholder", "briefing", "engagement manager", "qbr"])),
    ("GTM & Revenue Operations", _compile_jd_terms(["gtm", "go-to-market", "revops", "revenue operations", "enablement", "pipeline", "adoption", "deployment strategist"])),
    ("CRM & BI Stack (Salesforce/HubSpot/Looker)", _compile_jd_terms(["salesforce", "hubspot", "looker", "data studio", "bi", "dashboard", "analytics"])),
    ("Work Management (Jira/Asana/Zendesk/Slack)", _compile_jd_terms(["jira", "asana", "zendesk", "slack"])),
    ("Automation & Prototyping (Python/SQL/APIs)", _compile_jd_terms(["python", "sql", "rest api", "api", "apis", "webhook", "webhooks", "automation", "workflow"])),
    ("LATAM / Bilingual (EN/PT/ES)", _compile_jd_terms(["latam", "latin america", "brazil", "brasil", "são paulo", "sao paulo", "portuguese", "spanish", "remote"])),
]

_JD_INJECTABLE_KEYWORDS = [
    ("Value Engineering", _compile_jd_terms(["value engineering", "roi", "business case"])),
    ("Enterprise Search", _compile_jd_terms(["enterprise search", "knowledge graph", "semantic search"])),
    ("RBAC & Security Governance", _compile_jd_terms(["rbac", "sso", "soc2", "security", "governance", "compliance"])),
    ("Change Management", _compile_jd_terms(["change management", "enablement", "rollout", "onboarding"])),
    ("Customer Success & Retention", _compile_jd_terms(["customer success", "retention", "renewal", "expansion", "nps"])),
    ("Technical Account Management", _compile_jd_terms(["technical account", "tam", "escalation"])),
    ("Workflow Orchestration", _compile_jd_terms(["workflow", "orchestration", "integration", "webhooks"])),
    ("AI Evals & Guardrails", _compile_jd_terms(["eval", "evals", "guardrail", "guardrails", "hallucination", "safety", "observability"])),
    ("Partner Ecosystem", _compile_jd_terms(["partner", "alliances", "channel", "gsi"])),
]

_JD_RED_FLAG_CATALOG = [
    ("Deep Kubernetes / DevOps / Terraform", _compile_jd_terms(["kubernetes", "gke", "eks", "terraform", "helm", "istio", "ci/cd pipeline"])),
    ("Hardcore SWE / Live Algorithms", _compile_jd_terms(["data structures and algorithms", "leetcode", "distributed systems engineering", "c++", "rust", "golang backend"])),
    ("AWS-only Stack Required", _compile_jd_terms(["aws certified", "amazon web services required", "sagemaker", "aws bedrock", "amazon bedrock"])),
    ("Power BI / Tableau Mandatory", _compile_jd_terms(["power bi", "tableau"])),
    ("PhD / ML Research Heavy", _compile_jd_terms(["phd", "pytorch", "cuda", "model training from scratch", "fine-tuning weights"])),
]

_JD_TRACK_AI_SE = _compile_jd_terms([
    "solutions engineer", "solution engineer", "sales engineer", "solutions architect",
    "ai architect", "deployment engineer", "deployment strategist", "forward deployed", "pre-sales", "presales",
])
_JD_TRACK_EM = _compile_jd_terms(["engagement manager", "program manager", "tpm", "delivery manager"])
_JD_TRACK_TAM = _compile_jd_terms(["technical account", "tam", "gtm operations", "revops", "customer success", "strategy and operations"])


def _jd_any(patterns, text: str) -> bool:
    return any(p.search(text) for p in patterns)


def analyze_jd(company: str, role: str, jd_text: str):
    low = (jd_text or "").lower()
    role_low = (role or "").lower()
    combined = f"{role_low}\n{low}"

    prof = load_profile()
    matched = [label for label, pats in _JD_STRENGTH_CATALOG if _jd_any(pats, combined)]
    for sk in (prof.get("confirmed_skills") or []):
        sk_s = str(sk or "").strip()
        if sk_s and _jd_any(_compile_jd_terms([sk_s]), combined) and sk_s not in matched:
            matched.append(sk_s)

    inject = [label for label, pats in _JD_INJECTABLE_KEYWORDS if _jd_any(pats, combined)]
    red_flags = [label for label, pats in _JD_RED_FLAG_CATALOG if _jd_any(pats, combined)]
    for rf in (prof.get("red_flags") or []):
        rf_s = str(rf or "").strip()
        if rf_s and _jd_any(_compile_jd_terms([rf_s]), combined) and rf_s not in red_flags:
            red_flags.append(rf_s)

    raw_score = 42 + min(len(matched) * 8, 48) + min(len(inject) * 2, 8) - (len(red_flags) * 9)
    score = max(25, min(98, raw_score))

    if _jd_any(_JD_TRACK_AI_SE, role_low):
        track, track_label = "ai_se", "AI_Strategist_SE"
    elif _jd_any(_JD_TRACK_EM, role_low):
        track, track_label = "em", "Engagement_Manager"
    elif _jd_any(_JD_TRACK_TAM, role_low):
        track, track_label = "tam", "GTM_AI_Ops_TAM"
    elif _jd_any(_JD_TRACK_EM, combined):
        track, track_label = "em", "Engagement_Manager"
    elif _jd_any(_JD_TRACK_TAM, combined):
        track, track_label = "tam", "GTM_AI_Ops_TAM"
    else:
        track, track_label = "ai_se", "AI_Strategist_SE"

    if score >= 80:
        verdict = "SNIPER - APLICAR HOJE COM TAILOR CV"
        tier = "S-TIER"
    elif score >= 65:
        verdict = "FORTE - APLICAR (AJUSTAR KEYWORDS)"
        tier = "A-TIER"
    else:
        verdict = "CAUTELA - AVALIAR RED FLAGS ANTES"
        tier = "B-TIER"

    has_remote = bool(re.search(r"\b(remote|remoto)\b", combined)) and not bool(re.search(r"\b(not\s+remote|non[-\s]?remote)\b", combined))
    has_usd_marker = bool(re.search(r"\b(usd|latin\s+america|remote\s*-\s*americas|worldwide|contractor)\b|us\$", combined))
    has_local_br = bool(re.search(r"\b(clt|h[ií]brido|hybrid|presencial|s[aã]o\s+paulo)\b", combined))
    is_usd = has_remote and has_usd_marker and not has_local_br
    salary_hint = prof.get("salary_target_usd", "US$ 4.000 - 6.000+/mês Remote") if is_usd else prof.get("salary_target_brl", "R$ 15.000 - 25.000+ CLT")

    return {
        "company": strip_ai_dashes(company or "Target Company"),
        "role": strip_ai_dashes(role or "Target Role"),
        "score": score,
        "tier": tier,
        "verdict": verdict,
        "track": track,
        "track_label": track_label,
        "salary_hint": strip_ai_dashes(str(salary_hint)),
        "matched": matched[:10],
        "inject_keywords": inject[:6],
        "red_flags": red_flags[:8],
    }


def list_reports():
    reports = []
    if RADAR_DIR.exists():
        for p in sorted(RADAR_DIR.glob("radar_*.md"), reverse=True):
            try:
                if p.is_file() and is_within_dir(p, RADAR_DIR):
                    stat = p.stat()
                    reports.append({
                        "name": p.name,
                        "date": p.stem.replace("radar_", ""),
                        "size_kb": max(1, stat.st_size // 1024),
                        "modified": datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                    })
            except OSError:
                continue
    return reports


def compute_analytics():
    radar = {"jobs": [], "stats": {}, "generated_at": ""}
    if RADAR_LATEST.exists():
        try:
            loaded = json.loads(RADAR_LATEST.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                radar = loaded
        except Exception:
            pass
    raw_jobs = radar.get("jobs")
    jobs = [j for j in raw_jobs if isinstance(j, dict)] if isinstance(raw_jobs, list) else []
    pipeline = [p for p in load_pipeline() if isinstance(p, dict)]

    by_source = {}
    by_track = {}
    by_tier = {"S-TIER": 0, "A-TIER": 0, "B-TIER": 0}
    by_geo = {"Remote LATAM/BR": 0, "São Paulo / Híbrido": 0}
    score_sum = 0
    for j in jobs:
        src = str(j.get("source") or "Other")
        by_source[src] = by_source.get(src, 0) + 1
        tr = str(j.get("cv") or "AI_Strategist_SE")
        by_track[tr] = by_track.get(tr, 0) + 1
        try:
            sc = int(float(j.get("score") or 0))
        except (TypeError, ValueError):
            sc = 0
        score_sum += sc
        tier = "S-TIER" if sc >= 80 else ("A-TIER" if sc >= 70 else "B-TIER")
        by_tier[tier] += 1
        if j.get("remote"):
            by_geo["Remote LATAM/BR"] += 1
        else:
            by_geo["São Paulo / Híbrido"] += 1

    today = datetime.date.today()
    week_ago = today - datetime.timedelta(days=7)
    applied_this_week = 0
    followups_due = []

    funnel = {
        "Backlog": 0,
        "Referral / Aplicado": 0,
        "Em Entrevista": 0,
        "Offer": 0,
    }
    for p in pipeline:
        st = p.get("status", "Backlog")
        if st == "Backlog":
            funnel["Backlog"] += 1
        elif st in ("Referral Solicitado", "Aplicado", "Ping Enviado"):
            funnel["Referral / Aplicado"] += 1
        elif st in ("Triagem RH", "Entrevista Técnica / Case", "Final / HM"):
            funnel["Em Entrevista"] += 1
        elif st == "Offer":
            funnel["Offer"] += 1

        ap = str(p.get("applied_at") or "")
        if ap:
            try:
                d = datetime.date.fromisoformat(ap[:10])
                if d >= week_ago:
                    applied_this_week += 1
            except Exception:
                pass
        fu = str(p.get("next_followup") or "")
        if fu and st not in ("Offer", "Encerrado"):
            try:
                fd = datetime.date.fromisoformat(fu[:10])
                if fd <= today:
                    followups_due.append({"id": p.get("id"), "company": p.get("company"), "title": p.get("title"), "due": fu})
            except Exception:
                pass

    prof = load_profile()
    return {
        "generated_at": str(radar.get("generated_at", "")),
        "total_jobs": len(jobs),
        "avg_score": round(score_sum / len(jobs), 1) if jobs else 0,
        "by_source": sorted(by_source.items(), key=lambda x: -x[1]),
        "by_track": sorted(by_track.items(), key=lambda x: -x[1]),
        "by_tier": list(by_tier.items()),
        "by_geo": list(by_geo.items()),
        "funnel": list(funnel.items()),
        "weekly_applied": applied_this_week,
        "weekly_goal": int(prof.get("weekly_goal") or 10),
        "followups_due": followups_due,
        "reports": list_reports(),
    }


def list_resumes():
    base_pdfs = []
    tailored_pdfs = []
    if RESUMES_DIR.exists():
        for p in sorted(RESUMES_DIR.glob("*.pdf")):
            try:
                if p.is_file() and is_within_dir(p, RESUMES_DIR):
                    stat = p.stat()
                    base_pdfs.append({
                        "name": p.name,
                        "scope": "base",
                        "size_kb": max(1, stat.st_size // 1024),
                        "modified": datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                    })
            except OSError:
                continue
    if TAILORED_DIR.exists():
        entries = []
        for p in TAILORED_DIR.glob("*.pdf"):
            try:
                if p.is_file() and is_within_dir(p, TAILORED_DIR):
                    stat = p.stat()
                    entries.append((stat.st_mtime, p, stat))
            except OSError:
                continue
        entries.sort(key=lambda item: item[0], reverse=True)
        for _mtime, p, stat in entries:
            tailored_pdfs.append({
                "name": p.name,
                "scope": "tailored",
                "size_kb": max(1, stat.st_size // 1024),
                "modified": datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
            })
    return {"base": base_pdfs, "tailored": tailored_pdfs}


class CommandCenterHandler(BaseHTTPRequestHandler):
    server_version = "HeadhunterOS/2.1"

    def setup(self):
        super().setup()
        self._headers_sent = False
        self._send_body = True
        try:
            self.request.settimeout(30.0)
        except Exception:
            pass

    def log_message(self, format, *args):
        sys.stderr.write(f"[HeadhunterOS] {self.address_string()} {format % args}\n")

    def _safe_write(self, data: bytes):
        if not getattr(self, "_send_body", True) or getattr(self, "command", "") == "HEAD":
            return
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_security_headers(self, is_api=False):
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; media-src 'self' blob: data:; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self';",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(self), geolocation=()")
        if is_api:
            self.send_header("Cache-Control", "no-store")

    def send_error(self, code, message=None, explain=None):
        safe_msg = strip_ai_dashes(str(message or "Request error")).replace("\r", " ").replace("\n", " ").strip()[:180]
        body = json.dumps({"error": safe_msg or f"HTTP {code}"}, ensure_ascii=False).encode("utf-8")
        try:
            self._headers_sent = True
            self.send_response(int(code))
            self.send_security_headers(is_api=True)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if int(code) >= 200 and int(code) not in (204, 304):
                self._safe_write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def send_json(self, code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._headers_sent = True
        self.send_response(code)
        self.send_security_headers(is_api=True)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self._safe_write(body)

    def _check_local_origin(self, is_post: bool = False) -> bool:
        port = self.server.server_port
        allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", "127.0.0.1", "localhost"}
        host_hdr = (self.headers.get("Host") or "").strip().lower()
        if host_hdr not in allowed_hosts:
            self.send_json(403, {"error": "Forbidden host header"})
            return False

        if is_post:
            origin = (self.headers.get("Origin") or "").strip().lower()
            allowed_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
            if origin and origin not in allowed_origins:
                self.send_json(403, {"error": "Forbidden Origin"})
                return False

            sfs = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
            if sfs and sfs not in ("same-origin", "none"):
                self.send_json(403, {"error": "Forbidden cross-site request"})
                return False

            raw_cl = (self.headers.get("Content-Length") or "0").strip()
            try:
                cl = int(raw_cl)
            except ValueError:
                self.send_json(400, {"error": "Invalid Content-Length"})
                return False
            if cl < 0:
                self.send_json(400, {"error": "Invalid Content-Length"})
                return False
            if cl > 0:
                ct = (self.headers.get("Content-Type") or "").strip().lower()
                if not ct.startswith("application/json"):
                    self.send_json(415, {"error": "Content-Type must be application/json"})
                    return False
        return True

    def read_json_body(self, max_bytes: int = DEFAULT_MAX_BODY_BYTES, allow_empty: bool = False):
        raw_cl = (self.headers.get("Content-Length") or "0").strip()
        try:
            length = int(raw_cl)
        except ValueError:
            return None, "Invalid Content-Length", 400
        if length < 0:
            return None, "Invalid Content-Length", 400
        if length == 0:
            if allow_empty:
                return {}, None, 200
            return None, "Empty request body", 400
        if length > max_bytes:
            return None, "Payload too large", 413
        try:
            raw = self.rfile.read(length)
        except OSError:
            return None, "Failed to read request body", 400
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return None, "Malformed JSON payload", 400
        if not isinstance(data, dict):
            return None, "Expected JSON object", 400
        return data, None, 200

    def serve_static(self, filename: str, content_type: str):
        safe_name = os.path.basename(filename)
        try:
            target = (STATIC_DIR / safe_name).resolve()
            if not target.is_file() or not is_within_dir(target, STATIC_DIR):
                self.send_json(404, {"error": "Asset not found"})
                return
            data = target.read_bytes()
        except (ValueError, OSError):
            self.send_json(500, {"error": "Could not read asset"})
            return
        self._headers_sent = True
        self.send_response(200)
        self.send_security_headers(is_api=False)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self._safe_write(data)

    def do_HEAD(self):
        self._headers_sent = False
        self._send_body = False
        try:
            if not self._check_local_origin(is_post=False):
                return
            self._handle_get()
        except Exception:
            if not self._headers_sent:
                self.send_json(500, {"error": "Internal server error"})

    def do_OPTIONS(self):
        self._headers_sent = False
        self._send_body = False
        try:
            if not self._check_local_origin(is_post=False):
                return
            self._headers_sent = True
            self.send_response(204)
            self.send_security_headers(is_api=True)
            self.send_header("Allow", "GET, POST, HEAD, OPTIONS")
            self.send_header("Content-Length", "0")
            self.end_headers()
        except Exception:
            if not self._headers_sent:
                self.send_json(500, {"error": "Internal server error"})

    def do_GET(self):
        self._headers_sent = False
        self._send_body = True
        try:
            if not self._check_local_origin(is_post=False):
                return
            self._handle_get()
        except Exception:
            if not self._headers_sent:
                self.send_json(500, {"error": "Internal server error"})

    def _handle_get(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            return self.serve_static("index.html", "text/html; charset=utf-8")
        if path == "/styles.css":
            return self.serve_static("styles.css", "text/css; charset=utf-8")
        if path == "/app.js":
            return self.serve_static("app.js", "application/javascript; charset=utf-8")
        if path == "/favicon.svg":
            return self.serve_static("favicon.svg", "image/svg+xml")

        if path == "/api/radar":
            if RADAR_LATEST.exists():
                try:
                    data = json.loads(RADAR_LATEST.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        return self.send_json(200, data)
                except (OSError, ValueError):
                    return self.send_json(500, {"error": "Could not read radar snapshot"})
            return self.send_json(200, {"generated_at": "", "date": "", "stats": {}, "jobs": []})

        if path == "/api/pipeline":
            return self.send_json(200, {"items": load_pipeline()})

        if path == "/api/contacts":
            return self.send_json(200, {"items": load_contacts()})

        if path == "/api/setup":
            return self.send_json(200, {
                "configured": is_configured(),
                "profile": load_profile(),
                "has_gemini_key": bool(get_gemini_api_key()),
            })

        if path == "/api/profile/current":
            prof = load_profile()
            txt = f"Headline: {prof.get('headline', '')}\nLinkedIn: {prof.get('linkedin_url', '')}\n\n{prof.get('linkedin_summary', '')}\n\nTalking Points:\n{prof.get('talking_points', '')}"
            return self.send_json(200, {"text": strip_ai_dashes(txt.strip())})

        if path == "/api/resumes":
            return self.send_json(200, list_resumes())

        if path == "/api/analytics":
            return self.send_json(200, compute_analytics())

        if path == "/api/reports":
            raw_name = (qs.get("name", [""])[0] or "").strip()
            if not raw_name:
                return self.send_json(200, {"reports": list_reports()})
            if _BAD_PATH_CHARS_RE.search(raw_name):
                return self.send_json(400, {"error": "Invalid report name"})
            safe_name = os.path.basename(raw_name)
            if not (safe_name.startswith("radar_") and safe_name.endswith(".md")):
                return self.send_json(400, {"error": "Invalid report name"})
            try:
                target = (RADAR_DIR / safe_name).resolve()
                if not target.is_file() or not is_within_dir(target, RADAR_DIR):
                    return self.send_json(404, {"error": "Report not found"})
                content = target.read_text(encoding="utf-8")
            except (ValueError, OSError, UnicodeDecodeError):
                return self.send_json(500, {"error": "Could not read report"})
            return self.send_json(200, {"name": safe_name, "content": content})

        if path == "/api/pdf":
            scope = (qs.get("scope", ["base"])[0] or "base").strip()
            raw_name = (qs.get("name", [""])[0] or "").strip()
            if not raw_name or _BAD_PATH_CHARS_RE.search(raw_name):
                return self.send_json(400, {"error": "Invalid PDF filename"})
            safe_name = os.path.basename(raw_name)
            if not safe_name.lower().endswith(".pdf"):
                return self.send_json(400, {"error": "Only PDF files are permitted"})
            allowed_root = TAILORED_DIR if scope == "tailored" else RESUMES_DIR
            try:
                target = (allowed_root / safe_name).resolve()
                if not target.is_file() or not is_within_dir(target, allowed_root):
                    return self.send_json(404, {"error": "PDF not found"})
                data = target.read_bytes()
            except (ValueError, OSError):
                return self.send_json(500, {"error": "Could not read PDF"})

            ascii_fallback = re.sub(r"[^A-Za-z0-9._ -]+", "_", safe_name).replace('"', "").replace("\\", "").strip() or "resume.pdf"
            utf8_name = urllib.parse.quote(safe_name, safe="")
            self._headers_sent = True
            self.send_response(200)
            self.send_security_headers(is_api=True)
            self.send_header("Content-Type", "application/pdf")
            self.send_header(
                "Content-Disposition",
                f'inline; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_name}',
            )
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self._safe_write(data)
            return

        self.send_json(404, {"error": "Endpoint not found"})

    def do_POST(self):
        self._headers_sent = False
        self._send_body = True
        try:
            if not self._check_local_origin(is_post=True):
                return
            self._handle_post()
        except Exception:
            if not self._headers_sent:
                self.send_json(500, {"error": "Internal server error"})

    def _handle_post(self):
        global LAST_RADAR_RUN
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/radar/run":
            _, err, status_code = self.read_json_body(allow_empty=True)
            if err:
                return self.send_json(status_code, {"error": err})
            now = time.time()
            if not RADAR_LOCK.acquire(blocking=False):
                return self.send_json(429, {"error": "Radar scan already running"})
            try:
                if now - LAST_RADAR_RUN < RADAR_COOLDOWN_SEC:
                    return self.send_json(429, {"error": "Please wait a few seconds before scanning again"})
                if not RADAR_SCRIPT.is_file() or not is_within_dir(RADAR_SCRIPT, BASE_DIR):
                    return self.send_json(500, {"error": "Radar script unavailable"})
                proc = subprocess.run(
                    [sys.executable, str(RADAR_SCRIPT)],
                    cwd=str(BASE_DIR),
                    capture_output=True,
                    text=True,
                    timeout=90,
                    check=False,
                )
                LAST_RADAR_RUN = time.time()
                if proc.returncode != 0:
                    return self.send_json(500, {"error": "Radar execution failed"})
                if RADAR_LATEST.exists():
                    try:
                        data = json.loads(RADAR_LATEST.read_text(encoding="utf-8"))
                        if isinstance(data, dict):
                            return self.send_json(200, {"ok": True, "radar": data})
                    except (OSError, ValueError):
                        return self.send_json(500, {"error": "Could not read updated radar snapshot"})
                return self.send_json(200, {"ok": True})
            except subprocess.TimeoutExpired:
                return self.send_json(504, {"error": "Radar scan timed out"})
            except OSError:
                return self.send_json(500, {"error": "Radar execution error"})
            finally:
                RADAR_LOCK.release()

        if path == "/api/pipeline/upsert":
            body, err, status_code = self.read_json_body()
            if err:
                return self.send_json(status_code, {"error": err})
            company = clean_str(body.get("company"), 120)
            title = clean_str(body.get("title"), 180)
            if not company or not title:
                return self.send_json(400, {"error": "Company and title are required"})
            status = clean_str(body.get("status") or "Backlog", 40)
            if status not in ALLOWED_STATUSES:
                status = "Backlog"

            item_id = clean_str(body.get("id"), 80) or f"app-{uuid.uuid4().hex[:10]}"
            url = safe_url(body.get("url"))
            now_date = datetime.date.today().isoformat()
            applied_at = clean_str(body.get("applied_at"), 20)
            next_followup = clean_str(body.get("next_followup"), 20)
            if status in ("Aplicado", "Ping Enviado") and not applied_at:
                applied_at = now_date
                if not next_followup:
                    next_followup = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()

            record = {
                "id": item_id,
                "company": company,
                "title": title,
                "url": url,
                "location": clean_str(body.get("location"), 120),
                "cv": clean_str(body.get("cv") or "AI_Strategist_SE", 40),
                "salary_anchor": clean_str(body.get("salary_anchor"), 80),
                "contact": clean_str(body.get("contact"), 140),
                "status": status,
                "applied_at": applied_at,
                "next_followup": next_followup,
                "notes": clean_str(body.get("notes"), 500, multiline=True),
            }
            ensure_pipeline_file()

            def _mut_pipe(items):
                updated = False
                for idx, existing in enumerate(items):
                    if not isinstance(existing, dict):
                        continue
                    if existing.get("id") == item_id or (url and existing.get("url") == url):
                        record["id"] = existing.get("id", item_id)
                        items[idx] = record
                        updated = True
                        break
                if not updated:
                    items.insert(0, record)
                return items

            items = update_json_file(PIPELINE_FILE, list, _mut_pipe)
            return self.send_json(200, {"ok": True, "item": record, "items": items})

        if path == "/api/pipeline/delete":
            body, err, status_code = self.read_json_body()
            if err:
                return self.send_json(status_code, {"error": err})
            item_id = clean_str(body.get("id"), 80)
            url = safe_url(body.get("url"))
            if not item_id and not url:
                return self.send_json(400, {"error": "Missing item id or url"})
            ensure_pipeline_file()
            new_items = update_json_file(
                PIPELINE_FILE,
                list,
                lambda items: [
                    x for x in items
                    if isinstance(x, dict) and not ((item_id and x.get("id") == item_id) or (url and x.get("url") == url))
                ],
            )
            return self.send_json(200, {"ok": True, "items": new_items})

        if path == "/api/contacts/upsert":
            body, err, status_code = self.read_json_body()
            if err:
                return self.send_json(status_code, {"error": err})
            name = clean_str(body.get("name"), 120)
            company = clean_str(body.get("company"), 100)
            if not name or not company:
                return self.send_json(400, {"error": "Nome e empresa são obrigatórios"})
            ctype = clean_str(body.get("type") or "Hiring Manager", 40)
            if ctype not in ALLOWED_CONTACT_TYPES:
                ctype = "Hiring Manager"
            cstatus = clean_str(body.get("status") or "Mapear", 40)
            if cstatus not in ALLOWED_CONTACT_STATUSES:
                cstatus = "Mapear"
            cid = clean_str(body.get("id"), 80) or f"ct-{uuid.uuid4().hex[:10]}"
            rec = {
                "id": cid,
                "name": name,
                "company": company,
                "role": clean_str(body.get("role"), 140),
                "type": ctype,
                "status": cstatus,
                "url": safe_url(body.get("url")),
                "next_followup": clean_str(body.get("next_followup"), 20),
                "notes": clean_str(body.get("notes"), 400, multiline=True),
            }
            ensure_contacts_file()

            def _mut_ct(items):
                updated = False
                for i, ex in enumerate(items):
                    if isinstance(ex, dict) and ex.get("id") == cid:
                        items[i] = rec
                        updated = True
                        break
                if not updated:
                    items.insert(0, rec)
                return items

            items = update_json_file(CONTACTS_FILE, list, _mut_ct)
            return self.send_json(200, {"ok": True, "items": items})

        if path == "/api/contacts/delete":
            body, err, status_code = self.read_json_body()
            if err:
                return self.send_json(status_code, {"error": err})
            cid = clean_str(body.get("id"), 80)
            if not cid:
                return self.send_json(400, {"error": "Missing contact id"})
            ensure_contacts_file()
            items = update_json_file(
                CONTACTS_FILE,
                list,
                lambda cur: [x for x in cur if isinstance(x, dict) and x.get("id") != cid],
            )
            return self.send_json(200, {"ok": True, "items": items})

        if path == "/api/setup":
            body, err, status_code = self.read_json_body()
            if err:
                return self.send_json(status_code, {"error": err})
            name = clean_str(body.get("name"), 100)
            if not name:
                return self.send_json(400, {"error": "Informe seu nome para personalizar o Headhunter OS."})

            raw_key = body.get("gemini_api_key")
            if raw_key is not None and not isinstance(raw_key, str):
                return self.send_json(400, {"error": "gemini_api_key deve ser texto."})

            def parse_csv(val, fallback):
                if isinstance(val, list):
                    cleaned = [clean_str(x, 80) for x in val[:50]]
                    return [x for x in cleaned if x][:50]
                s = clean_str(val, 2000)
                return [x.strip()[:80] for x in s.split(",") if x.strip()][:50] if s else fallback

            cur = load_profile()
            first = re.sub(r"[^A-Za-z0-9]+", "", name.split()[0]).upper()[:12] or "USER"
            try:
                wg = max(1, min(50, int(body.get("weekly_goal") or cur.get("weekly_goal") or 10)))
            except (TypeError, ValueError):
                wg = 10

            new_prof = {
                "name": name,
                "brand_tag": first,
                "headline": clean_str(body.get("headline"), 180) or cur.get("headline", ""),
                "location": clean_str(body.get("location"), 100) or cur.get("location", "São Paulo, Brazil"),
                "timezone": clean_str(body.get("timezone"), 60) or cur.get("timezone", "UTC-3"),
                "geo_keywords": cur.get("geo_keywords") or ["brazil", "brasil", "sao paulo", "latam", "remote", "worldwide"],
                "linkedin_url": safe_url(body.get("linkedin_url")) or cur.get("linkedin_url", ""),
                "linkedin_summary": clean_str(body.get("linkedin_summary"), 6000, multiline=True) or cur.get("linkedin_summary", ""),
                "target_roles": parse_csv(body.get("target_roles"), cur.get("target_roles", [])),
                "negative_roles": parse_csv(body.get("negative_roles"), cur.get("negative_roles", ["intern", "junior"])),
                "confirmed_skills": parse_csv(body.get("confirmed_skills"), cur.get("confirmed_skills", [])),
                "red_flags": parse_csv(body.get("red_flags"), cur.get("red_flags", [])),
                "salary_target_brl": clean_str(body.get("salary_target_brl"), 80) or cur.get("salary_target_brl", ""),
                "salary_target_usd": clean_str(body.get("salary_target_usd"), 80) or cur.get("salary_target_usd", ""),
                "languages": parse_csv(body.get("languages"), cur.get("languages", ["Portuguese", "English"])),
                "weekly_goal": wg,
                "talking_points": clean_str(body.get("talking_points"), 3000, multiline=True) or cur.get("talking_points", ""),
            }
            save_profile(new_prof)
            if isinstance(raw_key, str) and raw_key.strip():
                save_gemini_key(raw_key)
            return self.send_json(200, {
                "ok": True,
                "configured": True,
                "profile": new_prof,
                "has_gemini_key": bool(get_gemini_api_key()),
            })

        if path == "/api/advisor":
            body, err, status_code = self.read_json_body()
            if err:
                return self.send_json(status_code, {"error": err})
            msg = clean_str(body.get("message"), 3000, multiline=True)
            history = body.get("history") if isinstance(body.get("history"), list) else []
            if not msg:
                return self.send_json(400, {"error": "Escreva sua pergunta para o Career Advisor."})
            reply, api_err = call_gemini_advisor(history, msg)
            if api_err:
                return self.send_json(502, {"error": strip_ai_dashes(api_err)})
            return self.send_json(200, {"ok": True, "reply": reply})

        if path == "/api/profile/audit":
            body, err, status_code = self.read_json_body()
            if err:
                return self.send_json(status_code, {"error": err})
            platform = clean_str(body.get("platform") or "LinkedIn", 60)
            if platform not in ALLOWED_PLATFORMS:
                platform = "LinkedIn"
            target_role = clean_str(body.get("target_role"), 140)
            profile_text = clean_str(body.get("text"), 12000, multiline=True)
            if len(profile_text) < 30:
                return self.send_json(400, {"error": "Cole o texto do perfil ou clique em 'Carregar Meu LinkedIn Atual'."})
            res, api_err = audit_profile(platform, target_role, profile_text)
            if api_err:
                return self.send_json(502, {"error": strip_ai_dashes(api_err)})
            return self.send_json(200, {"ok": True, "audit": res})

        if path == "/api/language/eval":
            body, err, status_code = self.read_json_body(max_bytes=MEDIA_MAX_BODY_BYTES)
            if err:
                return self.send_json(status_code, {"error": err})
            lang = clean_str(body.get("lang") or "en-US", 10)
            if lang not in ALLOWED_LANGS:
                lang = "en-US"
            topic = clean_str(body.get("topic") or "Executive pitch", 300)
            text_input = clean_str(body.get("text"), 4000, multiline=True)
            audio_b64 = normalize_audio_b64(body.get("audio_b64"))
            audio_mime = normalize_audio_mime(body.get("audio_mime"))
            if not audio_b64 and len(text_input) < 15:
                return self.send_json(400, {"error": "Grave um áudio ou escreva pelo menos 2 frases no idioma selecionado."})
            res, api_err = evaluate_language(lang, topic, text_input, audio_b64, audio_mime)
            if api_err:
                return self.send_json(502, {"error": strip_ai_dashes(api_err)})
            return self.send_json(200, {"ok": True, "result": res})

        if path == "/api/briefing":
            body, err, status_code = self.read_json_body()
            if err:
                return self.send_json(status_code, {"error": err})
            company = clean_str(body.get("company"), 100)
            role = clean_str(body.get("role"), 140)
            if not company:
                return self.send_json(400, {"error": "Informe a empresa para gerar o dossiê."})
            brief, api_err = call_gemini_briefing(company, role)
            if api_err:
                return self.send_json(502, {"error": strip_ai_dashes(api_err)})
            return self.send_json(200, {"ok": True, "briefing": brief})

        if path == "/api/interview/export":
            body, err, status_code = self.read_json_body()
            if err:
                return self.send_json(status_code, {"error": err})
            company = clean_str(body.get("company") or "Company", 80)
            role = clean_str(body.get("role") or "Role", 120)
            lang = clean_str(body.get("lang") or "en-US", 10)
            if lang not in ALLOWED_LANGS:
                lang = "en-US"
            mode = clean_str(body.get("mode") or "hm", 20)
            if mode not in ALLOWED_MODES:
                mode = "hm"
            history = body.get("history") if isinstance(body.get("history"), list) else []
            if not history:
                return self.send_json(400, {"error": "Nenhum diálogo na sessão para exportar."})

            now = datetime.datetime.now()
            safe_co = re.sub(r"[^A-Za-z0-9_-]+", "_", company).strip("_")[:40] or "Session"
            fname = f"interview_{now.strftime('%Y-%m-%d_%H%M%S')}_{safe_co}.md"
            INTERVIEWS_DIR.mkdir(parents=True, exist_ok=True)
            target = (INTERVIEWS_DIR / os.path.basename(fname)).resolve()
            if not is_within_dir(target, INTERVIEWS_DIR):
                return self.send_json(400, {"error": "Invalid filename"})

            cand_name = clean_str(load_profile().get("name"), 80) or "Candidato"
            lines = [
                f"# Mock Interview Transcript - {company} ({role})",
                "",
                f"- **Data:** {now.strftime('%Y-%m-%d %H:%M:%S')}",
                f"- **Idioma:** `{lang}` | **Modo:** `{mode}`",
                "",
                "---",
                "",
            ]
            for idx, m in enumerate(history[:200], 1):
                if not isinstance(m, dict):
                    continue
                who = "Entrevistador (Gemini AI)" if m.get("role") == "interviewer" else f"{cand_name} (Candidato)"
                txt = clean_str(m.get("text"), 6000, multiline=True)
                if txt:
                    lines.append(f"### {idx}. {who}")
                    lines.append("")
                    lines.append(txt)
                    lines.append("")

            md_content = "\n".join(lines).strip() + "\n"
            try:
                _atomic_write_text(target, md_content)
            except OSError:
                return self.send_json(500, {"error": "Failed to save interview transcript"})
            return self.send_json(200, {
                "ok": True,
                "filename": fname,
                "markdown": md_content,
            })

        if path == "/api/interview":
            body, err, status_code = self.read_json_body(max_bytes=MEDIA_MAX_BODY_BYTES)
            if err:
                return self.send_json(status_code, {"error": err})
            company = clean_str(body.get("company"), 100)
            role = clean_str(body.get("role"), 140)
            cv_track = clean_str(body.get("cv"), 40)
            lang = clean_str(body.get("lang") or "en-US", 10)
            if lang not in ALLOWED_LANGS:
                lang = "en-US"
            mode = clean_str(body.get("mode") or "hm", 20)
            if mode not in ALLOWED_MODES:
                mode = "hm"
            action = clean_str(body.get("action") or "reply", 20)
            if action not in ("start", "reply", "scorecard"):
                action = "reply"
            voice = clean_str(body.get("voice") or "Fenrir", 20)
            enable_tts = bool(body.get("enable_tts", True))
            audio_b64 = normalize_audio_b64(body.get("audio_b64"))
            audio_mime = normalize_audio_mime(body.get("audio_mime"))
            history = body.get("history") if isinstance(body.get("history"), list) else []
            reply, transcript, audio_out, used_model, api_err = call_gemini_interview(
                company, role, cv_track, lang, mode, history, action, audio_b64, audio_mime, voice, enable_tts
            )
            if api_err:
                return self.send_json(502, {"error": strip_ai_dashes(api_err)})
            return self.send_json(200, {
                "ok": True,
                "reply": reply,
                "transcript": transcript,
                "audio": audio_out,
                "model": used_model,
                "tts_model": audio_out.get("model") if isinstance(audio_out, dict) else None,
                "action": action,
            })

        if path == "/api/sniper":
            body, err, status_code = self.read_json_body()
            if err:
                return self.send_json(status_code, {"error": err})
            jd_url = safe_url(body.get("url"))
            jd_text = clean_str(body.get("jd"), 18000, multiline=True)
            company = clean_str(body.get("company"), 100)
            role = clean_str(body.get("role"), 140)
            fetched_from_url = False

            if jd_url and len(jd_text) < 20:
                g_co, g_role, fetched_text, fetch_err = fetch_jd_from_url(jd_url)
                if fetch_err:
                    return self.send_json(422, {"error": strip_ai_dashes(fetch_err)})
                jd_text = fetched_text or ""
                if not company and g_co:
                    company = g_co
                if not role and g_role:
                    role = g_role
                fetched_from_url = True

            if len(jd_text) < 20:
                return self.send_json(400, {"error": "Informe o link público da vaga OU cole o texto da Job Description."})
            result = analyze_jd(company, role, jd_text)
            result["fetched_from_url"] = fetched_from_url
            result["source_url"] = jd_url
            return self.send_json(200, result)

        if path == "/api/tailor":
            body, err, status_code = self.read_json_body()
            if err:
                return self.send_json(status_code, {"error": err})
            track = clean_str(body.get("track"), 20)
            cv_lang = clean_str(body.get("lang") or "en", 10).lower()
            if cv_lang not in ("en", "pt"):
                cv_lang = "en"
            company = clean_str(body.get("company"), 100)
            role = clean_str(body.get("role"), 140)
            headline = clean_str(body.get("headline"), 220)
            extra_skills = clean_str(body.get("extra_skills"), 240)

            if track not in ALLOWED_TRACKS:
                return self.send_json(400, {"error": "Invalid resume track"})
            if not company or not role:
                return self.send_json(400, {"error": "Company and role are required"})
            if not TAILOR_SCRIPT.is_file() or not is_within_dir(TAILOR_SCRIPT, BASE_DIR):
                return self.send_json(500, {"error": "Tailor script unavailable"})

            cmd = [
                sys.executable,
                str(TAILOR_SCRIPT),
                f"--track={track}",
                f"--lang={cv_lang}",
                f"--company={company}",
                f"--role={role}",
            ]
            if headline:
                cmd.append(f"--headline={headline}")
            if extra_skills:
                cmd.append(f"--extra-skills={extra_skills}")

            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(BASE_DIR),
                    capture_output=True,
                    text=True,
                    timeout=45,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return self.send_json(504, {"error": "CV generation timed out"})
            except OSError:
                return self.send_json(500, {"error": "CV generation error"})

            if proc.returncode != 0:
                err_txt = strip_ai_dashes((proc.stderr or proc.stdout or "").strip())
                return self.send_json(422 if "resumes/src/" in err_txt else 500, {"error": err_txt or "CV generation failed"})

            pdf_name = ""
            check_line = ""
            for line in proc.stdout.splitlines():
                if line.startswith("PDF: "):
                    pdf_name = os.path.basename(line[5:].strip())
                elif line.startswith("CHECK: "):
                    check_line = strip_ai_dashes(line[7:].strip())

            if not pdf_name or _BAD_PATH_CHARS_RE.search(pdf_name):
                return self.send_json(500, {"error": "CV generation produced no PDF"})
            pdf_target = (TAILORED_DIR / pdf_name).resolve()
            if not pdf_target.is_file() or not is_within_dir(pdf_target, TAILORED_DIR):
                return self.send_json(500, {"error": "Generated PDF not found"})

            return self.send_json(200, {
                "ok": True,
                "pdf_name": pdf_name,
                "check": check_line,
                "resumes": list_resumes(),
            })

        self.send_json(404, {"error": "Endpoint not found"})

    def do_PUT(self):
        self._headers_sent = False
        self._send_body = True
        if not self._check_local_origin(is_post=False):
            return
        self.send_json(405, {"error": "Method not allowed"})

    def do_DELETE(self):
        self._headers_sent = False
        self._send_body = True
        if not self._check_local_origin(is_post=False):
            return
        self.send_json(405, {"error": "Method not allowed"})

    def do_PATCH(self):
        self._headers_sent = False
        self._send_body = True
        if not self._check_local_origin(is_post=False):
            return
        self.send_json(405, {"error": "Method not allowed"})


class HighBacklogHTTPServer(ThreadingHTTPServer):
    request_queue_size = 64


def main():
    ensure_pipeline_file()
    server = HighBacklogHTTPServer((HOST, PORT), CommandCenterHandler)
    print(f"HEADHUNTER OS listening on http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
