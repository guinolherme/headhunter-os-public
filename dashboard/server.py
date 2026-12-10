#!/usr/bin/env python3
"""
LIRA // Career Command Center — Local Backend Server (127.0.0.1 only)
Serves the Dark Google ("Sith Edition") Career Dashboard, exposes JSON APIs for:
  - Live Radar feed (/api/radar) & manual scan trigger (/api/radar/run)
  - Interactive Pipeline CRM (/api/pipeline, /api/pipeline/upsert, /api/pipeline/delete)
  - Express CV Tailoring (/api/tailor) & Resume Inventory (/api/resumes, /api/pdf)

Zero third-party dependencies (Python stdlib only).

TODO(security): This server is intentionally scoped as a single-user localhost
(127.0.0.1) personal workstation tool. If ever deployed to a network or multi-user
environment, add OAuth2/OIDC authentication, HttpOnly/Secure session cookies,
synchronizer CSRF tokens, TLS termination, and per-user RBAC.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import datetime
import html as html_lib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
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
INTERVIEWS_DIR = (DASHBOARD_DIR / "interviews").resolve()
RESUMES_DIR = (BASE_DIR / "resumes").resolve()
TAILORED_DIR = (RESUMES_DIR / "tailored").resolve()


def is_configured() -> bool:
    return PROFILE_FILE.is_file()


def load_profile() -> dict:
    for p in (PROFILE_FILE, PROFILE_EXAMPLE):
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    return {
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
        "salary_target_brl": "R$ 15.000 – 25.000+ CLT",
        "salary_target_usd": "US$ 4.000 – 6.000+/mês Remote",
        "languages": ["Portuguese", "English"],
        "weekly_goal": 10,
        "talking_points": "",
    }


def save_profile(profile: dict):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    PROFILE_FILE.write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")


def save_gemini_key(api_key: str):
    key = clean_str(api_key, 200)
    if not key:
        return
    DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
    ENV_FILE.write_text(f"GEMINI_API_KEY={key}\n", encoding="utf-8")
    try:
        os.chmod(ENV_FILE, 0o600)
    except Exception:
        pass

ALLOWED_LANGS = {"en-US": "English", "pt-BR": "Portuguese (Brazil)", "es-ES": "Spanish"}
ALLOWED_MODES = {
    "recruiter": "Senior Executive Tech Recruiter (initial screening: pitch, motivation, comp expectations, logistics, role fit)",
    "hm": "Hiring Manager / Director of Solutions Engineering & AI Deployment (deep dive on C-level engagements, pre-sales discovery, PoCs, AI agent workflows, stakeholder management)",
    "bar_raiser": "Tough Bar Raiser Interviewer (challenging STAR behavioral questions, probing technical depth vs. business impact, handling objections smoothly)",
}


def get_gemini_api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key
    if ENV_FILE.is_file() and is_within_dir(ENV_FILE, DASHBOARD_DIR):
        try:
            for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("GEMINI_API_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
        except Exception:
            pass
    return ""


def call_gemini_tts(text: str, lang: str, voice: str = "Fenrir"):
    api_key = get_gemini_api_key()
    if not api_key or not text:
        return None
    if voice not in ALLOWED_VOICES:
        voice = "Fenrir"
    clean_text = re.sub(r"[*#`_]+", "", text).strip()[:1400]
    style_by_lang = {
        "en-US": "warm, confident senior tech interviewer in Silicon Valley, natural conversational pace and subtle pauses",
        "pt-BR": "entrevistador executivo brasileiro natural, acolhedor e confiante, ritmo conversacional realista sem parecer locutor",
        "es-ES": "entrevistador ejecutivo latinoamericano natural y cercano, ritmo conversacional realista",
    }
    payload = {
        "model": "gemini-3.8-flash-lite-tts",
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
    try:
        proc = subprocess.run(
            [
                "curl", "-sS", "--max-time", "30",
                "-X", "POST", "https://generativelanguage.googleapis.com/v1beta/interactions",
                "-H", "Content-Type: application/json",
                "-H", f"x-goog-api-key: {api_key}",
                "--data-binary", "@-",
            ],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=35,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None
        resp = json.loads(proc.stdout)
        for st in resp.get("steps", []):
            for c in st.get("content", []):
                if c.get("type") == "audio" and c.get("data"):
                    return {"data": c["data"], "mime_type": c.get("mime_type", "audio/wav")}
    except Exception:
        return None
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
        return None, None, "GEMINI_API_KEY não configurada no servidor local."

    lang_name = ALLOWED_LANGS.get(lang, "English")
    persona = ALLOWED_MODES.get(mode, ALLOWED_MODES["hm"])

    prof = load_profile()
    cand_name = prof.get("name") or "Candidate"
    cand_headline = prof.get("headline") or "Tech Professional"
    cand_skills = ", ".join(prof.get("confirmed_skills") or [])
    cand_flags = ", ".join(prof.get("red_flags") or [])
    tp_excerpt = f"{prof.get('linkedin_summary', '')}\n\n{prof.get('talking_points', '')}"[:3200]

    system_prompt = (
        f"You are acting as a {persona} interviewing {cand_name} ({cand_headline}) for the role of "
        f"'{role or 'Target Role'}' at '{company or 'a top global tech company'}' "
        f"(resume track submitted: {cv_track or 'Primary'}).\n"
        f"CRITICAL LANGUAGE RULE: Conduct the ENTIRE interview strictly in {lang_name}.\n"
        "CANDIDATE REAL BACKGROUND (use to probe authentically, do not invent fake facts):\n"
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
            "4. Spoken Fluency, Tone & Executive Presence note (evaluate pronunciation/pacing if audio was provided)\n"
            "5. One rewritten '10/10 Model Answer' upgrading the candidate's weakest answer.\n"
            "Be direct, constructive, and concise."
        )
    else:
        system_prompt += (
            "CONVERSATION RULES:\n"
            "- Speak naturally like a real human interviewer on a video call — NO robotic phrasing, NO bullet lists, NO markdown formatting.\n"
            "- Ask ONE sharp, realistic interview question at a time.\n"
            "- Keep each response concise (2 to 4 spoken sentences max) so it flows naturally as spoken audio.\n"
            "- React briefly and authentically to the candidate's previous answer (or spoken audio) before asking your follow-up or next question.\n"
            "- Never break character until a scorecard is requested."
        )

    steps = []
    for msg in history[-16:]:
        if not isinstance(msg, dict):
            continue
        step_type = "model_output" if msg.get("role") == "interviewer" else "user_input"
        txt = clean_str(msg.get("text"), 2500)
        if txt:
            steps.append({"type": step_type, "content": [{"type": "text", "text": txt}]})

    if audio_b64 and action == "reply":
        safe_mime = audio_mime.split(";")[0].strip().lower()
        if safe_mime not in ALLOWED_AUDIO_MIMES:
            safe_mime = "audio/webm"
        steps.append({
            "type": "user_input",
            "content": [
                {"type": "audio", "data": audio_b64, "mime_type": safe_mime},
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
    elif action == "scorecard":
        steps.append({
            "type": "user_input",
            "content": [{"type": "text", "text": f"Please end the interview now and provide my full Executive Scorecard in {lang_name}."}],
        })

    url = "https://generativelanguage.googleapis.com/v1beta/interactions"
    last_err = "Falha ao chamar a Gemini API."
    reply = ""
    used_model = INTERVIEW_MODEL_FALLBACKS[0]

    for model_name in INTERVIEW_MODEL_FALLBACKS:
        payload = {
            "model": model_name,
            "system_instruction": system_prompt,
            "input": steps,
            "generation_config": {"temperature": 0.75, "max_output_tokens": 900},
        }
        try:
            proc = subprocess.run(
                [
                    "curl", "-sS", "--max-time", "55",
                    "-X", "POST", url,
                    "-H", "Content-Type: application/json",
                    "-H", f"x-goog-api-key: {api_key}",
                    "--data-binary", "@-",
                ],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except subprocess.TimeoutExpired:
            last_err = f"Timeout em {model_name}."
            continue
        except Exception:
            last_err = f"Erro de transporte em {model_name}."
            continue

        if proc.returncode != 0 or not proc.stdout:
            last_err = f"Falha de rede em {model_name}."
            continue

        try:
            resp = json.loads(proc.stdout)
        except Exception:
            last_err = f"Resposta inválida de {model_name}."
            continue

        if "error" in resp:
            last_err = f"{model_name}: {resp['error'].get('message', 'Erro')}"
            continue

        reply_parts = []
        for st in resp.get("steps", []):
            if st.get("type") == "model_output":
                for c in st.get("content", []):
                    if c.get("type") == "text" and c.get("text"):
                        reply_parts.append(c["text"])
        candidate_reply = "\n".join(reply_parts).strip()
        if candidate_reply:
            reply = candidate_reply
            used_model = model_name
            break
        last_err = f"{model_name} não retornou texto."

    if not reply:
        return None, None, None, None, last_err

    transcript = ""
    if audio_b64 and "[REPLY]" in reply:
        parts = reply.split("[REPLY]", 1)
        transcript = parts[0].replace("[TRANSCRIPT]", "").strip()
        reply = parts[1].strip()

    audio_out = None
    if enable_tts and action != "scorecard":
        audio_out = call_gemini_tts(reply, lang, voice)

    return reply, transcript, audio_out, used_model, None

RADAR_SCRIPT = (BASE_DIR / "job_radar.py").resolve()
TAILOR_SCRIPT = (BASE_DIR / "tailor_cv.py").resolve()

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

MAX_BODY_BYTES = 20 * 1024 * 1024  # 20 MB cap (supports long multimodal voice recordings)
ALLOWED_VOICES = {"Fenrir", "Kore", "Aoede", "Charon", "Puck"}
ALLOWED_AUDIO_MIMES = {"audio/webm", "audio/mp4", "audio/ogg", "audio/wav", "audio/mpeg"}
INTERVIEW_MODEL_FALLBACKS = ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.1-flash-lite"]
RADAR_LOCK = threading.Lock()
LAST_RADAR_RUN = 0.0
RADAR_COOLDOWN_SEC = 10.0

SEED_PIPELINE = []


ALLOWED_CONTACT_TYPES = {"go/refer", "Hiring Manager", "Recruiter", "Executive / VP", "Peer / Mentor"}
ALLOWED_CONTACT_STATUSES = {"Mapear", "Convite Enviado", "Conversando", "Referral Feito", "Aguardando"}

SEED_CONTACTS = []


ALLOWED_PLATFORMS = {"LinkedIn", "Glassdoor", "Wellfound", "ATS Bio (Greenhouse/Ashby/Workday)", "GitHub / Portfolio"}


def call_gemini_json(prompt: str, audio_b64: str = "", audio_mime: str = "audio/webm"):
    api_key = get_gemini_api_key()
    if not api_key:
        return None, "GEMINI_API_KEY não configurada."

    content = []
    if audio_b64:
        safe_mime = audio_mime.split(";")[0].strip().lower()
        if safe_mime not in ALLOWED_AUDIO_MIMES:
            safe_mime = "audio/webm"
        content.append({"type": "audio", "data": audio_b64, "mime_type": safe_mime})
    content.append({"type": "text", "text": prompt})

    url = "https://generativelanguage.googleapis.com/v1beta/interactions"
    last_err = "Falha ao chamar Gemini API."
    for model_name in INTERVIEW_MODEL_FALLBACKS:
        payload = {
            "model": model_name,
            "input": [{"type": "user_input", "content": content}],
            "generation_config": {"temperature": 0.4, "max_output_tokens": 1400},
        }
        try:
            proc = subprocess.run(
                [
                    "curl", "-sS", "--max-time", "55",
                    "-X", "POST", url,
                    "-H", "Content-Type: application/json",
                    "-H", f"x-goog-api-key: {api_key}",
                    "--data-binary", "@-",
                ],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout:
                continue
            resp = json.loads(proc.stdout)
            if "error" in resp:
                last_err = resp["error"].get("message", last_err)
                continue
            parts = []
            for st in resp.get("steps", []):
                if st.get("type") == "model_output":
                    for c in st.get("content", []):
                        if c.get("type") == "text" and c.get("text"):
                            parts.append(c["text"])
            raw_txt = "\n".join(parts).strip()
            if not raw_txt:
                continue
            # Extract JSON block cleanly
            m = re.search(r"\{.*\}", raw_txt, re.S)
            if m:
                return json.loads(m.group(0)), None
        except Exception:
            continue
    return None, last_err


def call_gemini_advisor(history: list, message: str):
    api_key = get_gemini_api_key()
    if not api_key:
        return None, "GEMINI_API_KEY não configurada. Adicione em Meu Perfil / Setup."

    prof = load_profile()
    analytics = compute_analytics()
    pipe = load_pipeline()
    pipe_summary = ", ".join(f"{p.get('company')} ({p.get('status')})" for p in pipe[:10]) or "Nenhuma vaga no pipeline ainda"

    system_prompt = (
        f"Você é um Partner Sênior de Consultoria de Carreira Executiva aconselhando {prof.get('name', 'o candidato')} em Português (BR). "
        "Seja direto, estratégico, empático e 100% honesto (sem puxar saco).\n"
        "CONTEXTO REAL DO CLIENTE:\n"
        f"- Headline: {prof.get('headline', '')}\n"
        f"- Localização: {prof.get('location', '')} ({prof.get('timezone', '')})\n"
        f"- Cargos-alvo: {', '.join(prof.get('target_roles') or [])}\n"
        f"- Skills confirmadas: {', '.join(prof.get('confirmed_skills') or [])}\n"
        f"- Red flags / limites: {', '.join(prof.get('red_flags') or [])}\n"
        f"- Meta salarial: {prof.get('salary_target_brl', '')} | {prof.get('salary_target_usd', '')}\n"
        f"- Pipeline atual ({len(pipe)} vagas): {pipe_summary}\n"
        f"- Radar atual: {analytics.get('total_jobs', 0)} vagas com fit, score médio {analytics.get('avg_score', 0)}.\n"
        f"- Resumo / LinkedIn:\n{str(prof.get('linkedin_summary', ''))[:3000]}\n"
        f"- Talking Points:\n{str(prof.get('talking_points', ''))[:1500]}\n\n"
        "Use Markdown limpo (### títulos, **negrito**, bullets curtos) e sempre dê recomendações acionáveis (cursos, certificações, pivôs de cargo, prazos)."
    )

    steps = []
    for m in history[-14:]:
        if not isinstance(m, dict):
            continue
        st_type = "model_output" if m.get("role") == "advisor" else "user_input"
        t = clean_str(m.get("text"), 2500)
        if t:
            steps.append({"type": st_type, "content": [{"type": "text", "text": t}]})
    if message:
        steps.append({"type": "user_input", "content": [{"type": "text", "text": message}]})

    url = "https://generativelanguage.googleapis.com/v1beta/interactions"
    for model_name in INTERVIEW_MODEL_FALLBACKS:
        payload = {
            "model": model_name,
            "system_instruction": system_prompt,
            "input": steps,
            "generation_config": {"temperature": 0.65, "max_output_tokens": 1200},
        }
        try:
            proc = subprocess.run(
                [
                    "curl", "-sS", "--max-time", "40",
                    "-X", "POST", url,
                    "-H", "Content-Type: application/json",
                    "-H", f"x-goog-api-key: {api_key}",
                    "--data-binary", "@-",
                ],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout:
                continue
            resp = json.loads(proc.stdout)
            if "error" in resp:
                continue
            parts = []
            for st in resp.get("steps", []):
                if st.get("type") == "model_output":
                    for c in st.get("content", []):
                        if c.get("type") == "text" and c.get("text"):
                            parts.append(c["text"])
            out = "\n".join(parts).strip()
            if out:
                return out, None
        except Exception:
            continue
    return None, "Não foi possível consultar o Career Advisor agora."


def audit_profile(platform: str, target_role: str, profile_text: str):
    prompt = (
        f"Você é um Recruiter Executivo Sênior e Especialista em SEO de Perfis ({platform}).\n"
        f"Avalie o perfil abaixo para o cargo-alvo '{target_role or 'AI Solutions Engineer / Enterprise Engagement Manager'}' na plataforma '{platform}'.\n"
        "Responda APENAS com um JSON válido (sem markdown em volta) exatamente neste schema:\n"
        "{\n"
        '  "overall_score": 0-100,\n'
        '  "status": "100% READY" | "QUASE LÁ — AJUSTES FINOS" | "PRECISA OTIMIZAR",\n'
        '  "summary": "2 frases diretas avaliando o perfil",\n'
        '  "kpis": [\n'
        '    {"label": "ATS & Recruiter SEO", "score": 0-100},\n'
        '    {"label": "Impacto Executivo & Métricas", "score": 0-100},\n'
        '    {"label": "Clareza de Posicionamento", "score": 0-100},\n'
        '    {"label": "Readiness Internacional (EN/LATAM)", "score": 0-100},\n'
        '    {"label": "Credibilidade & Prova Social", "score": 0-100},\n'
        '    {"label": "Fit p/ Plataforma", "score": 0-100}\n'
        "  ],\n"
        '  "strengths": ["ponto forte 1", "ponto forte 2", "ponto forte 3"],\n'
        '  "improvements": ["ação concreta 1", "ação concreta 2", "ação concreta 3"],\n'
        '  "optimized_copy": "Versão pronta e otimizada de Headline + Bio/About adaptada para esta plataforma (pronta para copiar e colar)"\n'
        "}\n\n"
        f"PERFIL PARA AUDITORIA:\n{profile_text[:10000]}"
    )
    return call_gemini_json(prompt)


def evaluate_language(lang: str, topic: str, text_input: str = "", audio_b64: str = "", audio_mime: str = "audio/webm"):
    lang_name = ALLOWED_LANGS.get(lang, "English")
    prompt = (
        f"You are an International Executive Language Assessor (CEFR certified) evaluating a candidate's spoken/written fluency in {lang_name}.\n"
        f"Prompt given to candidate: '{topic}'.\n"
        "Listen carefully to the audio (if provided) or read the text below, and evaluate HONESTLY (do not flatter artificially).\n"
        "Return ONLY valid JSON (no markdown fences) in Portuguese (for the feedback labels) with this exact schema:\n"
        "{\n"
        '  "overall_score": 0-100,\n'
        '  "cefr": "B1" | "B2" | "C1" | "C2",\n'
        '  "interview_readiness": "Pronto p/ Big Tech Global" | "Pronto c/ Polimento" | "Treinar Fluência",\n'
        '  "transcript": "verbatim transcript of what the candidate said/wrote in the target language",\n'
        '  "kpis": [\n'
        '    {"label": "Pronúncia & Clareza", "score": 0-100},\n'
        '    {"label": "Vocabulário Executivo", "score": 0-100},\n'
        '    {"label": "Gramática & Estrutura", "score": 0-100},\n'
        '    {"label": "Ritmo & Confiança", "score": 0-100},\n'
        '    {"label": "Concisão Executiva", "score": 0-100}\n'
        "  ],\n"
        '  "strengths": ["acerto 1", "acerto 2"],\n'
        '  "upgrades": ["Você disse X -> Fale Y (explicação curta)", "ajuste 2", "ajuste 3"]\n'
        "}\n"
    )
    if text_input and not audio_b64:
        prompt += f"\nCANDIDATE TEXT ({lang_name}):\n{text_input[:4000]}"
    return call_gemini_json(prompt, audio_b64=audio_b64, audio_mime=audio_mime)


def load_contacts():
    DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
    if not CONTACTS_FILE.exists():
        CONTACTS_FILE.write_text(json.dumps(SEED_CONTACTS, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        data = json.loads(CONTACTS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_contacts(items):
    CONTACTS_FILE.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def call_gemini_briefing(company: str, role: str):
    api_key = get_gemini_api_key()
    if not api_key:
        return None, "GEMINI_API_KEY não configurada."
    prof = load_profile()
    prompt = (
        f"Você é um Headhunter Executivo preparando {prof.get('name', 'o candidato')} ({prof.get('headline', '')}, "
        f"skills: {', '.join(prof.get('confirmed_skills') or [])}) "
        f"para uma entrevista na empresa '{company}' para o cargo '{role or 'Target Role'}'.\n"
        "Gere um Dossiê Executivo Pré-Call direto, cirúrgico e em Português com estas 5 seções curtas:\n"
        "### 1. Contexto & Estratégia da Empresa\n"
        "### 2. Dores Prováveis do Hiring Manager\n"
        "### 3. Ponte de Valor (Como conectar a experiência do candidato à dor deles)\n"
        "### 4. 3 Perguntas Matadoras para Fazer no Final da Call (em Inglês e Português)\n"
        "### 5. 2 Objeções Prováveis & Como Neutralizar\n"
        "Seja conciso, tático e sem clichês."
    )
    url = "https://generativelanguage.googleapis.com/v1beta/interactions"
    for model_name in INTERVIEW_MODEL_FALLBACKS:
        payload = {
            "model": model_name,
            "input": [{"type": "user_input", "content": [{"type": "text", "text": prompt}]}],
            "generation_config": {"temperature": 0.65, "max_output_tokens": 1100},
        }
        try:
            proc = subprocess.run(
                [
                    "curl", "-sS", "--max-time", "30",
                    "-X", "POST", url,
                    "-H", "Content-Type: application/json",
                    "-H", f"x-goog-api-key: {api_key}",
                    "--data-binary", "@-",
                ],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                timeout=35,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout:
                continue
            resp = json.loads(proc.stdout)
            if "error" in resp:
                continue
            parts = []
            for st in resp.get("steps", []):
                if st.get("type") == "model_output":
                    for c in st.get("content", []):
                        if c.get("type") == "text" and c.get("text"):
                            parts.append(c["text"])
            out = "\n".join(parts).strip()
            if out:
                return out, None
        except Exception:
            continue
    return None, "Não foi possível gerar o dossiê agora. Tente novamente em instantes."


def ensure_pipeline_file():
    DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
    if not PIPELINE_FILE.exists():
        PIPELINE_FILE.write_text(json.dumps(SEED_PIPELINE, indent=2, ensure_ascii=False), encoding="utf-8")


def load_pipeline():
    ensure_pipeline_file()
    try:
        data = json.loads(PIPELINE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_pipeline(items):
    PIPELINE_FILE.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def clean_str(val, max_len=240):
    if val is None:
        return ""
    s = str(val).replace("\x00", "").strip()
    return s[:max_len]


def safe_url(val):
    s = clean_str(val, 600)
    if not s:
        return ""
    parsed = urllib.parse.urlparse(s)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return s
    return ""


def is_within_dir(target: Path, allowed_dir: Path) -> bool:
    resolved_target = target.resolve()
    resolved_dir = allowed_dir.resolve()
    return str(resolved_target).startswith(str(resolved_dir) + os.sep)


def list_reports():
    reports = []
    if RADAR_DIR.exists():
        for p in sorted(RADAR_DIR.glob("radar_*.md"), reverse=True):
            if p.is_file() and is_within_dir(p, RADAR_DIR):
                stat = p.stat()
                reports.append({
                    "name": p.name,
                    "date": p.stem.replace("radar_", ""),
                    "size_kb": max(1, stat.st_size // 1024),
                    "modified": datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                })
    return reports


def is_safe_public_url(url: str) -> bool:
    """SSRF defense: permit only public https/http URLs resolving to global IPs."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local") or host.endswith(".internal"):
        return False
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
                return False
    except Exception:
        return False
    return True


def fetch_jd_from_url(url: str):
    if not is_safe_public_url(url):
        return None, None, None, "URL bloqueada ou inválida (apenas links públicos HTTPS são permitidos)."

    # Auto-rewrite LinkedIn search/view URLs to the public guest jobPosting endpoint
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    fetch_url = url
    if "linkedin.com" in host:
        qs = urllib.parse.parse_qs(parsed.query)
        job_id = (qs.get("currentJobId", [""])[0] or "").strip()
        if not job_id:
            m_id = re.search(r"/jobs/view/(?:[^/?#]*-)?(\d+)", parsed.path)
            if m_id:
                job_id = m_id.group(1)
        if job_id and job_id.isdigit():
            fetch_url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"

    try:
        raw = subprocess.check_output(
            ["curl", "-sS", "-L", "--max-time", "12", "--max-filesize", "2000000", "-H", "User-Agent: Mozilla/5.0", fetch_url],
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except Exception:
        return None, None, None, "Não foi possível carregar o link (site protegido ou timeout). Cole o texto da JD manualmente."

    if not raw or len(raw) < 120:
        return None, None, None, "Página retornou conteúdo vazio. Cole o texto da JD manualmente."

    # Specialized clean extraction for LinkedIn guest jobPosting HTML
    if "jobs-guest/jobs/api/jobPosting/" in fetch_url:
        m_t = re.search(r'class="top-card-layout__title[^"]*"[^>]*>(.*?)</h2>', raw, re.S)
        m_c = re.search(r'class="topcard__org-name-link[^"]*"[^>]*>(.*?)</a>', raw, re.S)
        m_d = re.search(r'class="show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>', raw, re.S)
        g_role = html_lib.unescape(re.sub(r"<[^>]+>", " ", m_t.group(1))).strip() if m_t else ""
        g_co = html_lib.unescape(re.sub(r"<[^>]+>", " ", m_c.group(1))).strip() if m_c else ""
        jd_body = html_lib.unescape(re.sub(r"<[^>]+>", "\n", m_d.group(1))).strip() if m_d else ""
        if jd_body and len(jd_body) > 80:
            return g_co or "LinkedIn", re.sub(r"\s+", " ", g_role), jd_body[:16000], None
        return None, None, None, "O LinkedIn limitou a leitura automática deste link (authwall). Cole o texto da JD no campo abaixo para o match exato."

    m_title = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
    page_title = html_lib.unescape(re.sub(r"\s+", " ", m_title.group(1))).strip() if m_title else ""

    cleaned = re.sub(r"<script\b.*?</script>|<style\b.*?</style>|<noscript\b.*?</noscript>", " ", raw, flags=re.S | re.I)
    text = html_lib.unescape(re.sub(r"<[^>]+>", "\n", cleaned))
    lines = [re.sub(r"\s+", " ", l).strip() for l in text.splitlines() if len(l.strip()) > 20]
    jd_text = "\n".join(lines)[:16000]

    # Best-effort company & role extraction from title/URL
    host = (urllib.parse.urlparse(url).hostname or "").replace("www.", "")
    guess_company = host.split(".")[0].capitalize()
    guess_role = page_title[:120]
    if " at " in page_title:
        parts = page_title.split(" at ", 1)
        guess_role = parts[0].strip()
        guess_company = parts[1].split("|")[0].split("-")[0].strip()
    elif " - " in page_title:
        parts = [p.strip() for p in page_title.split(" - ") if p.strip()]
        if len(parts) >= 2:
            guess_role = parts[0]
            guess_company = parts[1]

    if "google.com" in host:
        guess_company = "Google"
    return guess_company, guess_role, jd_text, None


def analyze_jd(company: str, role: str, jd_text: str):
    low = (jd_text or "").lower()
    role_low = (role or "").lower()
    combined = f"{role_low}\n{low}"

    # Confirmed core strengths catalog
    strength_catalog = [
        ("Google Cloud / GCP", ["gcp", "google cloud", "bigquery", "cloud space", "google workspace"]),
        ("Agentic AI & LLMs", ["agentic", "ai agent", "llm", "genai", "generative ai", "prompt engineering", "mcp", "model context protocol", "rag", "evals"]),
        ("Solutions Engineering / Pre-Sales", ["solutions engineer", "sales engineer", "solutions consultant", "pre-sales", "presales", "poc", "proof of concept", "technical discovery", "demo"]),
        ("Enterprise / C-Level Engagement", ["c-level", "c-suite", "executive", "enterprise", "stakeholder", "briefing", "engagement manager", "qbr"]),
        ("GTM & Revenue Operations", ["gtm", "go-to-market", "revops", "revenue operations", "enablement", "pipeline", "adoption", "deployment strategist"]),
        ("CRM & BI Stack (Salesforce/HubSpot/Looker)", ["salesforce", "hubspot", "looker", "data studio", "bi ", "dashboard", "analytics"]),
        ("Work Management (Jira/Asana/Zendesk/Slack)", ["jira", "asana", "zendesk", "slack"]),
        ("Automation & Prototyping (Python/SQL/APIs)", ["python", "sql", "rest api", "api", "webhook", "automation", "workflow"]),
        ("LATAM / Bilingual (EN/PT/ES)", ["latam", "latin america", "brazil", "brasil", "são paulo", "sao paulo", "portuguese", "spanish", "remote"]),
    ]

    # Safe keywords worth injecting into tailored CV if mentioned in JD
    injectable_keywords = [
        ("Value Engineering", ["value engineering", "roi", "business case"]),
        ("Enterprise Search", ["enterprise search", "knowledge graph", "semantic search"]),
        ("RBAC & Security Governance", ["rbac", "sso", "soc2", "security", "governance", "compliance"]),
        ("Change Management", ["change management", "enablement", "rollout", "onboarding"]),
        ("Customer Success & Retention", ["customer success", "retention", "renewal", "expansion", "nps"]),
        ("Technical Account Management", ["technical account", "tam", "escalation"]),
        ("Workflow Orchestration", ["workflow", "orchestration", "integration", "webhooks"]),
        ("AI Evals & Guardrails", ["eval", "guardrail", "hallucination", "safety", "observability"]),
        ("Partner Ecosystem", ["partner", "alliances", "channel", "gsi"]),
    ]

    # Honest red flags catalog
    red_flag_catalog = [
        ("Deep Kubernetes / DevOps / Terraform", ["kubernetes", "gke", "eks", "terraform", "helm", "istio", "ci/cd pipeline"]),
        ("Hardcore SWE / Live Algorithms", ["data structures and algorithms", "leetcode", "distributed systems engineering", "c++", "rust", "golang backend"]),
        ("AWS-only Stack Required", ["aws certified", "amazon web services required", "sagemaker", "aws bedrock"]),
        ("Power BI / Tableau Mandatory", ["power bi", "tableau"]),
        ("PhD / ML Research Heavy", ["phd", "pytorch", "cuda", "model training from scratch", "fine-tuning weights"]),
    ]

    matched = []
    for label, terms in strength_catalog:
        if any(t in combined for t in terms):
            matched.append(label)

    inject = []
    for label, terms in injectable_keywords:
        if any(t in combined for t in terms):
            inject.append(label)

    red_flags = []
    for label, terms in red_flag_catalog:
        if any(t in combined for t in terms):
            red_flags.append(label)

    # Compute honest match score (0-98)
    raw_score = 42 + min(len(matched) * 8, 48) + min(len(inject) * 2, 8) - (len(red_flags) * 9)
    score = max(25, min(98, raw_score))

    # Track recommendation
    if any(k in combined for k in ["engagement manager", "program manager", "tpm", "delivery manager", "briefing"]):
        track = "em"
        track_label = "Engagement_Manager"
    elif any(k in combined for k in ["technical account", "tam", "gtm operations", "revops", "customer success", "strategy and operations"]):
        track = "tam"
        track_label = "GTM_AI_Ops_TAM"
    else:
        track = "ai_se"
        track_label = "AI_Strategist_SE"

    # Verdict & Salary anchor
    if score >= 80:
        verdict = "SNIPER — APLICAR HOJE COM TAILOR CV"
        tier = "S-TIER"
    elif score >= 65:
        verdict = "FORTE — APLICAR (AJUSTAR KEYWORDS)"
        tier = "A-TIER"
    else:
        verdict = "CAUTELA — AVALIAR RED FLAGS ANTES"
        tier = "B-TIER"

    is_usd = any(k in combined for k in ["usd", "us$", "latin america", "remote - americas", "worldwide", "contractor"])
    salary_hint = "US$ 4.500 – 6.000+/mês (Remote USD)" if is_usd else "R$ 16.000 – 25.000+ CLT / OTE (Piso R$ 15k)"

    return {
        "company": company or "Target Company",
        "role": role or "Target Role",
        "score": score,
        "tier": tier,
        "verdict": verdict,
        "track": track,
        "track_label": track_label,
        "salary_hint": salary_hint,
        "matched": matched,
        "inject_keywords": inject[:6],
        "red_flags": red_flags,
    }


def compute_analytics():
    radar = {"jobs": [], "stats": {}, "generated_at": ""}
    if RADAR_LATEST.exists():
        try:
            radar = json.loads(RADAR_LATEST.read_text(encoding="utf-8"))
        except Exception:
            pass
    jobs = radar.get("jobs") or []
    pipeline = load_pipeline()

    by_source = {}
    by_track = {}
    by_tier = {"S-TIER": 0, "A-TIER": 0, "B-TIER": 0}
    by_geo = {"Remote LATAM/BR": 0, "São Paulo / Híbrido": 0}
    for j in jobs:
        src = j.get("source") or "Other"
        by_source[src] = by_source.get(src, 0) + 1
        tr = j.get("cv") or "AI_Strategist_SE"
        by_track[tr] = by_track.get(tr, 0) + 1
        sc = int(j.get("score") or 0)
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

        ap = p.get("applied_at") or ""
        if ap:
            try:
                d = datetime.date.fromisoformat(ap[:10])
                if d >= week_ago:
                    applied_this_week += 1
            except Exception:
                pass
        fu = p.get("next_followup") or ""
        if fu and st not in ("Offer", "Encerrado"):
            try:
                fd = datetime.date.fromisoformat(fu[:10])
                if fd <= today:
                    followups_due.append({"id": p.get("id"), "company": p.get("company"), "title": p.get("title"), "due": fu})
            except Exception:
                pass

    return {
        "generated_at": radar.get("generated_at", ""),
        "total_jobs": len(jobs),
        "avg_score": round(sum(int(j.get("score") or 0) for j in jobs) / len(jobs), 1) if jobs else 0,
        "by_source": sorted(by_source.items(), key=lambda x: -x[1]),
        "by_track": sorted(by_track.items(), key=lambda x: -x[1]),
        "by_tier": list(by_tier.items()),
        "by_geo": list(by_geo.items()),
        "funnel": list(funnel.items()),
        "weekly_applied": applied_this_week,
        "weekly_goal": 10,
        "followups_due": followups_due,
        "reports": list_reports(),
    }


def list_resumes():
    base_pdfs = []
    tailored_pdfs = []
    if RESUMES_DIR.exists():
        for p in sorted(RESUMES_DIR.glob("*.pdf")):
            if p.is_file() and is_within_dir(p, RESUMES_DIR):
                stat = p.stat()
                base_pdfs.append({
                    "name": p.name,
                    "scope": "base",
                    "size_kb": max(1, stat.st_size // 1024),
                    "modified": datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                })
    if TAILORED_DIR.exists():
        for p in sorted(TAILORED_DIR.glob("*.pdf"), key=lambda x: x.stat().st_mtime, reverse=True):
            if p.is_file() and is_within_dir(p, TAILORED_DIR):
                stat = p.stat()
                tailored_pdfs.append({
                    "name": p.name,
                    "scope": "tailored",
                    "size_kb": max(1, stat.st_size // 1024),
                    "modified": datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                })
    return {"base": base_pdfs, "tailored": tailored_pdfs}


class CommandCenterHandler(BaseHTTPRequestHandler):
    server_version = "LiraCommandCenter/2.0"

    def log_message(self, format, *args):
        # Minimal clean server log without sensitive data
        sys.stderr.write(f"[CommandCenter] {self.address_string()} {format % args}\n")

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

    def send_json(self, code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_security_headers(is_api=True)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None, "Invalid Content-Length"
        if length <= 0 or length > MAX_BODY_BYTES:
            return None, "Payload size out of bounds"
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return None, "Malformed JSON payload"
        if not isinstance(data, dict):
            return None, "Expected JSON object"
        return data, None

    def serve_static(self, filename: str, content_type: str):
        safe_name = os.path.basename(filename)
        target = (STATIC_DIR / safe_name).resolve()
        if not target.is_file() or not is_within_dir(target, STATIC_DIR):
            self.send_json(404, {"error": "Asset not found"})
            return
        data = target.read_bytes()
        self.send_response(200)
        self.send_security_headers(is_api=False)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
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
                    return self.send_json(200, data)
                except Exception:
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
            return self.send_json(200, {"text": txt.strip()})

        if path == "/api/resumes":
            return self.send_json(200, list_resumes())

        if path == "/api/analytics":
            return self.send_json(200, compute_analytics())

        if path == "/api/reports":
            raw_name = (qs.get("name", [""])[0] or "").strip()
            if not raw_name:
                return self.send_json(200, {"reports": list_reports()})
            safe_name = os.path.basename(raw_name)
            if not (safe_name.startswith("radar_") and safe_name.endswith(".md")):
                return self.send_json(400, {"error": "Invalid report name"})
            target = (RADAR_DIR / safe_name).resolve()
            if not target.is_file() or not is_within_dir(target, RADAR_DIR):
                return self.send_json(404, {"error": "Report not found"})
            return self.send_json(200, {
                "name": safe_name,
                "content": target.read_text(encoding="utf-8"),
            })

        if path == "/api/pdf":
            scope = (qs.get("scope", ["base"])[0] or "base").strip()
            raw_name = (qs.get("name", [""])[0] or "").strip()
            safe_name = os.path.basename(raw_name)
            if not safe_name.lower().endswith(".pdf"):
                return self.send_json(400, {"error": "Only PDF files are permitted"})
            allowed_root = TAILORED_DIR if scope == "tailored" else RESUMES_DIR
            target = (allowed_root / safe_name).resolve()
            if not target.is_file() or not is_within_dir(target, allowed_root):
                return self.send_json(404, {"error": "PDF not found"})
            data = target.read_bytes()
            self.send_response(200)
            self.send_security_headers(is_api=True)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition", f'inline; filename="{safe_name}"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_json(404, {"error": "Endpoint not found"})

    def do_POST(self):
        global LAST_RADAR_RUN
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/radar/run":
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
                    data = json.loads(RADAR_LATEST.read_text(encoding="utf-8"))
                    return self.send_json(200, {"ok": True, "radar": data})
                return self.send_json(200, {"ok": True})
            except subprocess.TimeoutExpired:
                return self.send_json(504, {"error": "Radar scan timed out"})
            finally:
                RADAR_LOCK.release()

        if path == "/api/pipeline/upsert":
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
            company = clean_str(body.get("company"), 120)
            title = clean_str(body.get("title"), 180)
            if not company or not title:
                return self.send_json(400, {"error": "Company and title are required"})
            status = clean_str(body.get("status") or "Backlog", 40)
            if status not in ALLOWED_STATUSES:
                status = "Backlog"

            items = load_pipeline()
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
                "notes": clean_str(body.get("notes"), 500),
            }

            updated = False
            for idx, existing in enumerate(items):
                if existing.get("id") == item_id or (url and existing.get("url") == url):
                    record["id"] = existing.get("id", item_id)
                    items[idx] = record
                    updated = True
                    break
            if not updated:
                items.insert(0, record)

            save_pipeline(items)
            return self.send_json(200, {"ok": True, "item": record, "items": items})

        if path == "/api/pipeline/delete":
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
            item_id = clean_str(body.get("id"), 80)
            url = safe_url(body.get("url"))
            if not item_id and not url:
                return self.send_json(400, {"error": "Missing item id or url"})
            items = load_pipeline()
            new_items = [
                x for x in items
                if not ((item_id and x.get("id") == item_id) or (url and x.get("url") == url))
            ]
            save_pipeline(new_items)
            return self.send_json(200, {"ok": True, "items": new_items})

        if path == "/api/contacts/upsert":
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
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
            items = load_contacts()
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
                "notes": clean_str(body.get("notes"), 400),
            }
            updated = False
            for i, ex in enumerate(items):
                if ex.get("id") == cid:
                    items[i] = rec
                    updated = True
                    break
            if not updated:
                items.insert(0, rec)
            save_contacts(items)
            return self.send_json(200, {"ok": True, "items": items})

        if path == "/api/contacts/delete":
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
            cid = clean_str(body.get("id"), 80)
            if not cid:
                return self.send_json(400, {"error": "Missing contact id"})
            items = [x for x in load_contacts() if x.get("id") != cid]
            save_contacts(items)
            return self.send_json(200, {"ok": True, "items": items})

        if path == "/api/setup":
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
            name = clean_str(body.get("name"), 100)
            if not name:
                return self.send_json(400, {"error": "Informe seu nome para personalizar o Headhunter OS."})

            def parse_csv(val, fallback):
                if isinstance(val, list):
                    return [clean_str(x, 80) for x in val if clean_str(x, 80)]
                s = clean_str(val, 800)
                return [x.strip() for x in s.split(",") if x.strip()] if s else fallback

            cur = load_profile()
            first = re.sub(r"[^A-Za-z0-9]+", "", name.split()[0]).upper()[:12] or "USER"
            new_prof = {
                "name": name,
                "brand_tag": first,
                "headline": clean_str(body.get("headline"), 180) or cur.get("headline", ""),
                "location": clean_str(body.get("location"), 100) or cur.get("location", "São Paulo, Brazil"),
                "timezone": clean_str(body.get("timezone"), 60) or cur.get("timezone", "UTC-3"),
                "geo_keywords": cur.get("geo_keywords") or ["brazil", "brasil", "sao paulo", "latam", "remote", "worldwide"],
                "linkedin_url": safe_url(body.get("linkedin_url")),
                "linkedin_summary": clean_str(body.get("linkedin_summary"), 6000),
                "target_roles": parse_csv(body.get("target_roles"), cur.get("target_roles", [])),
                "negative_roles": parse_csv(body.get("negative_roles"), cur.get("negative_roles", ["intern", "junior"])),
                "confirmed_skills": parse_csv(body.get("confirmed_skills"), cur.get("confirmed_skills", [])),
                "red_flags": parse_csv(body.get("red_flags"), cur.get("red_flags", [])),
                "salary_target_brl": clean_str(body.get("salary_target_brl"), 80) or cur.get("salary_target_brl", ""),
                "salary_target_usd": clean_str(body.get("salary_target_usd"), 80) or cur.get("salary_target_usd", ""),
                "languages": parse_csv(body.get("languages"), ["Portuguese", "English"]),
                "weekly_goal": max(1, min(50, int(body.get("weekly_goal") or 10))),
                "talking_points": clean_str(body.get("talking_points"), 3000),
            }
            save_profile(new_prof)
            if body.get("gemini_api_key"):
                save_gemini_key(str(body.get("gemini_api_key")))
            return self.send_json(200, {
                "ok": True,
                "configured": True,
                "profile": new_prof,
                "has_gemini_key": bool(get_gemini_api_key()),
            })

        if path == "/api/advisor":
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
            msg = clean_str(body.get("message"), 3000)
            history = body.get("history") if isinstance(body.get("history"), list) else []
            if not msg:
                return self.send_json(400, {"error": "Escreva sua pergunta para o Career Advisor."})
            reply, api_err = call_gemini_advisor(history, msg)
            if api_err:
                return self.send_json(502, {"error": api_err})
            return self.send_json(200, {"ok": True, "reply": reply})

        if path == "/api/profile/audit":
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
            platform = clean_str(body.get("platform") or "LinkedIn", 60)
            if platform not in ALLOWED_PLATFORMS:
                platform = "LinkedIn"
            target_role = clean_str(body.get("target_role"), 140)
            profile_text = clean_str(body.get("text"), 12000)
            if len(profile_text) < 30:
                return self.send_json(400, {"error": "Cole o texto do perfil ou clique em 'Carregar Meu LinkedIn Atual'."})
            res, api_err = audit_profile(platform, target_role, profile_text)
            if api_err:
                return self.send_json(502, {"error": api_err})
            return self.send_json(200, {"ok": True, "audit": res})

        if path == "/api/language/eval":
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
            lang = clean_str(body.get("lang") or "en-US", 10)
            if lang not in ALLOWED_LANGS:
                lang = "en-US"
            topic = clean_str(body.get("topic") or "Executive pitch", 300)
            text_input = clean_str(body.get("text"), 4000)
            audio_b64 = str(body.get("audio_b64") or "").strip()
            audio_mime = clean_str(body.get("audio_mime") or "audio/webm", 40)
            if not audio_b64 and len(text_input) < 15:
                return self.send_json(400, {"error": "Grave um áudio ou escreva pelo menos 2 frases no idioma selecionado."})
            res, api_err = evaluate_language(lang, topic, text_input, audio_b64, audio_mime)
            if api_err:
                return self.send_json(502, {"error": api_err})
            return self.send_json(200, {"ok": True, "result": res})

        if path == "/api/briefing":
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
            company = clean_str(body.get("company"), 100)
            role = clean_str(body.get("role"), 140)
            if not company:
                return self.send_json(400, {"error": "Informe a empresa para gerar o dossiê."})
            brief, api_err = call_gemini_briefing(company, role)
            if api_err:
                return self.send_json(502, {"error": api_err})
            return self.send_json(200, {"ok": True, "briefing": brief})

        if path == "/api/interview/export":
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
            company = clean_str(body.get("company") or "Company", 80)
            role = clean_str(body.get("role") or "Role", 120)
            lang = clean_str(body.get("lang") or "en-US", 10)
            mode = clean_str(body.get("mode") or "hm", 20)
            history = body.get("history") if isinstance(body.get("history"), list) else []
            if not history:
                return self.send_json(400, {"error": "Nenhum diálogo na sessão para exportar."})

            now = datetime.datetime.now()
            safe_co = re.sub(r"[^A-Za-z0-9_-]+", "_", company).strip("_")[:40] or "Session"
            fname = f"interview_{now.strftime('%Y-%m-%d_%H%M')}_{safe_co}.md"
            INTERVIEWS_DIR.mkdir(parents=True, exist_ok=True)
            target = (INTERVIEWS_DIR / os.path.basename(fname)).resolve()
            if not is_within_dir(target, INTERVIEWS_DIR):
                return self.send_json(400, {"error": "Invalid filename"})

            lines = [
                f"# Mock Interview Transcript — {company} ({role})",
                "",
                f"- **Data:** {now.strftime('%Y-%m-%d %H:%M')}",
                f"- **Idioma:** `{lang}` | **Modo:** `{mode}`",
                "",
                "---",
                "",
            ]
            for idx, m in enumerate(history, 1):
                if not isinstance(m, dict):
                    continue
                cand_name = load_profile().get("name") or "Candidato"
                who = "Entrevistador (Gemini AI)" if m.get("role") == "interviewer" else f"{cand_name} (Candidato)"
                txt = str(m.get("text") or "").strip()
                if txt:
                    lines.append(f"### {idx}. {who}")
                    lines.append("")
                    lines.append(txt)
                    lines.append("")

            md_content = "\n".join(lines).strip() + "\n"
            target.write_text(md_content, encoding="utf-8")
            return self.send_json(200, {
                "ok": True,
                "filename": fname,
                "saved_path": str(target),
                "markdown": md_content,
            })

        if path == "/api/interview":
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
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
            audio_b64 = str(body.get("audio_b64") or "").strip()
            audio_mime = clean_str(body.get("audio_mime") or "audio/webm", 40)
            history = body.get("history") if isinstance(body.get("history"), list) else []
            reply, transcript, audio_out, used_model, api_err = call_gemini_interview(
                company, role, cv_track, lang, mode, history, action, audio_b64, audio_mime, voice, enable_tts
            )
            if api_err:
                return self.send_json(502, {"error": api_err})
            return self.send_json(200, {
                "ok": True,
                "reply": reply,
                "transcript": transcript,
                "audio": audio_out,
                "model": used_model,
                "tts_model": "gemini-3.8-flash-lite-tts",
                "action": action,
            })

        if path == "/api/sniper":
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
            jd_url = safe_url(body.get("url"))
            jd_text = clean_str(body.get("jd"), 18000)
            company = clean_str(body.get("company"), 100)
            role = clean_str(body.get("role"), 140)
            fetched_from_url = False

            if jd_url and len(jd_text) < 20:
                g_co, g_role, fetched_text, fetch_err = fetch_jd_from_url(jd_url)
                if fetch_err:
                    return self.send_json(422, {"error": fetch_err})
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
            body, err = self.read_json_body()
            if err:
                return self.send_json(400, {"error": err})
            track = clean_str(body.get("track"), 20)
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
                "--track", track,
                "--company", company,
                "--role", role,
            ]
            if headline:
                cmd.extend(["--headline", headline])
            if extra_skills:
                cmd.extend(["--extra-skills", extra_skills])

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

            if proc.returncode != 0:
                return self.send_json(500, {"error": "CV generation failed"})

            pdf_name = ""
            check_line = ""
            for line in proc.stdout.splitlines():
                if line.startswith("PDF: "):
                    pdf_name = os.path.basename(line[5:].strip())
                elif line.startswith("CHECK: "):
                    check_line = line[7:].strip()

            return self.send_json(200, {
                "ok": True,
                "pdf_name": pdf_name,
                "check": check_line,
                "resumes": list_resumes(),
            })

        self.send_json(404, {"error": "Endpoint not found"})

    def do_PUT(self):
        self.send_json(405, {"error": "Method not allowed"})

    def do_DELETE(self):
        self.send_json(405, {"error": "Method not allowed"})

    def do_PATCH(self):
        self.send_json(405, {"error": "Method not allowed"})


def main():
    ensure_pipeline_file()
    server = ThreadingHTTPServer((HOST, PORT), CommandCenterHandler)
    print(f"LIRA // Career Command Center listening on http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
