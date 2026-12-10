# Agent Onboarding Playbook — Headhunter OS

> **Instruções para o Agente (Antigravity / AI Assistant):**
> Quando o usuário pedir para configurar o **Headhunter OS**, siga exatamente este roteiro de entrevista curta e configure o ambiente dele automaticamente.

---

## Passo 1 — Entrevista Rápida com o Usuário (faça tudo em 1 ou 2 mensagens curtas)

Pergunte ao usuário:
1. **Nome, Cidade/País e Preferência de Modelo:** (ex.: *São Paulo — Híbrido/Presencial ou Remoto LATAM/Global?*)
2. **Cargos-Alvo (3 a 6 títulos):** (ex.: *Product Manager, Senior Frontend Engineer, Solutions Engineer, Account Executive...*)
3. **Resumo do Perfil / LinkedIn:** Peça para ele colar o link do LinkedIn (ou o texto do "Sobre" + últimas 2 experiências) e suas **3 principais conquistas com métricas**.
4. **Skills Fortes vs. Red Flags:** O que ele domina de verdade vs. o que **não** quer ou **não** domina (para o JD Sniper e o Radar filtrarem com honestidade).
5. **Meta Salarial:** Faixa alvo em CLT (R$) e/ou Remote USD (US$/mês) + idiomas em que faz entrevista (PT / EN / ES).
6. **Gemini API Key (opcional, para Interview Sim em Voz, Profile Studio, Language Lab, Pre-Call Dossier e Career Advisor):** Pergunte se ele já tem uma chave do Google AI Studio (`https://aistudio.google.com/apikey`). Se ele mandar, salve **exclusivamente** em `dashboard/.env` com `chmod 600` (nunca hardcode em código!).

---

## Passo 2 — Gerar Arquivos Personalizados

1. Crie `config/profile.json` seguindo exatamente o schema de `config/profile.example.json`, preenchendo:
   - `name`, `brand_tag` (primeiro nome em maiúsculas), `headline`, `location`, `timezone`, `geo_keywords`
   - `linkedin_url`, `linkedin_summary`, `talking_points`
   - `target_roles`, `negative_roles`, `confirmed_skills`, `red_flags`
   - `salary_target_brl`, `salary_target_usd`, `languages`, `weekly_goal`
2. Se o usuário forneceu `GEMINI_API_KEY`, grave em `dashboard/.env` (`umask 077` / `chmod 600`):
   ```env
   GEMINI_API_KEY=<chave>
   ```
3. Se o usuário tiver um CV em PDF/DOCX/texto, opcionalmente ajude-o a criar 1 a 3 templates HTML ATS-safe em `resumes/src/` para o `tailor_cv.py`.

---

## Passo 3 — Rodar o 1º Radar & Subir o Dashboard

1. Execute a primeira varredura personalizada:
   ```bash
   python3 job_radar.py
   ```
2. Inicie o servidor local em background (`127.0.0.1:8787`):
   ```bash
   python3 dashboard/server.py
   ```
3. Informe o link `http://127.0.0.1:8787` ao usuário e recomende configurar um cron diário (`/schedule` às 08:30 de segunda a sexta) rodando `python3 job_radar.py`.
