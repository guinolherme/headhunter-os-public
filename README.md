# HEADHUNTER OS — Executive Career Intelligence Platform

Plataforma **100% local, privada e multimodal** de inteligência de carreira: varredura paralela em **87+ ATS globais** (Ashby, Greenhouse, Lever, Google Careers, Workday, LinkedIn), **JD Sniper por URL**, **CRM Kanban + Referrals CRM**, **Express CV Tailoring em PDF (2 páginas)**, **Profile Studio (0–100)**, **Language Lab (EN/ES/PT)**, **Pre-Call Dossier + Calculadora CLT vs. USD PJ**, **Career Advisor IA** e **Simulador de Entrevistas Multimodal com Voz Neural Gemini 3.8 TTS**.

Zero dependências externas (apenas Python 3 stdlib + `curl` + Google Chrome).

---

## Setup Automático via Antigravity (Recomendado — 3 minutos)

Se você usa o **Antigravity**, não precisa configurar nada na mão. Basta abrir esta pasta no Antigravity e colar o prompt abaixo:

```text
Acabei de clonar o Headhunter OS. Leia o arquivo AGENT_ONBOARDING.md, faça a entrevista rápida de onboarding comigo (perfil, LinkedIn, cargos-alvo, localização, faixa salarial, skills fortes, red flags e Gemini API key), gere meu config/profile.json personalizado, rode o primeiro radar e suba o dashboard em http://127.0.0.1:8787.
```

O Antigravity vai te entrevistar, customizar o sistema inteiro para o **seu perfil** e deixar o app pronto rodando no seu navegador.

---

## Setup Manual Rápido (Sem Antigravity)

1. **Inicie o servidor local:**
   ```bash
   python3 dashboard/server.py
   ```
2. **Abra no navegador:**
   `http://127.0.0.1:8787`
3. **Preencha a Splash Screen de Onboarding:**
   Na primeira vez que abrir (sem `config/profile.json`), uma **Splash Screen** em 3 passos vai pedir seu nome, LinkedIn, cargos-alvo, skills, red flags e (opcional) sua `GEMINI_API_KEY` gratuita do Google AI Studio (`https://aistudio.google.com/apikey`).
4. **Clique em "Ativar Meu Headhunter OS":**
   O sistema salva tudo localmente (`config/profile.json` + `dashboard/.env` com permissão `600`) e já dispara o primeiro scan nos 87+ ATS filtrados para você.

---

## Os 12 Módulos Integrados

| Módulo | O que faz |
| :--- | :--- |
| **1. Radar Live** | Varre 87+ ATS em ~9s com Score Ring explicável (`0–99`), Job Dossier lateral e `⌘K` Command Palette. |
| **2. Pipeline CRM** | Kanban + Lista com âncora salarial, status e lembrete automático de follow-up `D+5`. |
| **3. JD Sniper** | Cole a URL pública ou texto de qualquer vaga → Match %, keywords seguras e red flags honestos. |
| **4. Interview Sim (3x)** | Simulador multimodal em **PT / EN / ES**: ouve sua voz real (32kbps Opus), responde em **Voz Neural Gemini 3.8 TTS**, transcreve sua fala e gera Executive Scorecard + exportação `.md`. |
| **5. Métricas & Reports** | Gráficos SVG clicáveis, AI Insights diários, Simulador de Previsão de Oferta e histórico de reports. |
| **6. Arsenal de CVs** | Motor `tailor_cv.py` gera PDFs ATS-safe (2 páginas exatas) via Chrome Headless. |
| **7. Outbound Scripts** | Templates `<300 chars` para Recruiter, Hiring Manager, Referral e Follow-up `D+5`. |
| **8. Referrals CRM** | Funil dedicado a Pessoas-Chave (indicações internas, HMs, recruiters). |
| **9. Pre-Call & Offer** | Dossiê pré-entrevista por IA + Calculadora comparativa **CLT Brasil vs. Remote USD PJ**. |
| **10. Profile Studio** | Auditoria `0–100` em 6 KPIs para LinkedIn, Glassdoor, Wellfound, ATS Bio e GitHub. |
| **11. Language Lab** | Teste multimodal de fluência (`0–100` + nível CEFR `B1–C2`) em Inglês, Espanhol e Português. |
| **12. Career Advisor** | Consultor estratégico conectado ao seu perfil, Radar e Pipeline. |

---

## Segurança & Privacidade
- Roda estritamente em `127.0.0.1:8787` (nunca exposto à rede).
- `config/profile.json`, `dashboard/.env`, `pipeline.json`, `contacts.json` e seus PDFs estão no `.gitignore` para nunca vazarem em commits.
- Headers de segurança estritos (CSP sem `unsafe-inline`, proteção SSRF no JD Sniper, path-traversal guard e zero `innerHTML`).
