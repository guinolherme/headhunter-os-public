(() => {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";

  const STATUS_LIST = [
    "Backlog",
    "Referral Solicitado",
    "Aplicado",
    "Ping Enviado",
    "Triagem RH",
    "Entrevista Técnica / Case",
    "Final / HM",
    "Offer",
    "Encerrado",
  ];

  const VIEW_TITLES = {
    radar: "Radar Live",
    pipeline: "Pipeline CRM",
    sniper: "JD Sniper",
    interview: "Interview Simulator (PT / EN / ES)",
    analytics: "Métricas & Reports",
    resumes: "Arsenal de CVs",
    outbound: "Outbound Scripts",
    referrals: "Referrals & Networking CRM",
    executive: "Pre-Call Dossier & Offer Calculator",
    profile: "Profile Studio - LinkedIn & Multi-Platform",
    languages: "Language Lab - Fluência EN / ES / PT (0-100)",
    advisor: "Career Advisor - Consultor Estratégico",
  };

  const OUTBOUND_SCRIPTS = [
    {
      title: "Conexão Recruiter (< 300 chars - EN)",
      tag: "D+0 • Remote LATAM / Global",
      body: "Hi [Name], I just applied for the [Role] role at [Company]. I bring [X]+ yrs of experience in [Your Core Domain] in UTC-3 (ET/CT overlap). Would love to connect!",
    },
    {
      title: "Conexão Hiring Manager (< 300 chars - EN)",
      tag: "D+0 • Direct HM",
      body: "Hi [Name], saw your team at [Company] is hiring for [Role]. I specialize in [Your Core Skills / Impact]. Applied today and would love to share a quick 2-min overview of my work.",
    },
    {
      title: "Pedido de Referral Interno (PT)",
      tag: "Antes de aplicar no site",
      body: "Fala [Nome], tudo bem? Vi que abriu a vaga [Role] e meu background em [Sua Experiência Principal] bate muito com o escopo. Se fizer sentido pra você, topa me indicar internamente antes de eu aplicar no site? Já te mando meu CV atualizado + 3 bullets de fit!",
    },
    {
      title: "Follow-up Curto (D+5 - EN)",
      tag: "D+5 • Pós-conexão aceita",
      body: "Hi [Name], thanks for connecting! Just floating my application for [Role] at [Company] back to the top of your inbox - happy to jump on a quick 10-min intro whenever convenient this week.",
    },
  ];

  const DEMO_JD = `Senior AI Solutions Engineer - Enterprise LATAM (Remote Brazil / São Paulo)
We are looking for a Senior Solutions Engineer to partner with Enterprise Account Executives on technical discovery, C-level executive briefings, and live Proof of Concept (PoC) deployments of Agentic AI workflows and Enterprise Search.
Requirements:
- 5+ years in Pre-Sales, Solutions Engineering, or Enterprise Engagement Management
- Strong experience with Google Cloud (GCP), BigQuery, Looker, and REST APIs
- Hands-on prototyping with Python, SQL, LLMs, Prompt Engineering, MCP, and AI Evals & Guardrails
- Experience integrating with Salesforce CRM, HubSpot, Zendesk, Jira, and Slack
- Fluent English and Portuguese (Spanish is a plus)
- Nice to have: Value Engineering, RBAC & Security Governance, Change Management`;

  const state = {
    radar: { generated_at: "", date: "", stats: {}, jobs: [] },
    pipeline: [],
    contacts: [],
    resumes: { base: [], tailored: [] },
    analytics: null,
    profile: null,
    pipeViewMode: "kanban",
    contactTypeFilter: "all",
    cmdSelected: 0,
    cmdItems: [],
    advisorEpoch: 0,
    interview: { active: false, history: [], recorder: null, stream: null, recording: false, cancelled: false, starting: false, chunks: [], currentAudio: null, recTimer: null, recSec: 0 },
    langTest: { recorder: null, stream: null, recording: false, cancelled: false, starting: false, chunks: [], timer: null, sec: 0 },
    advisorHistory: [],
    filters: {
      search: "",
      geo: "all",
      track: "all",
      source: "all",
      tier: "all",
      onlyNew: false,
      pipeStatus: "all",
    },
  };

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined) continue;
      if (k === "className") node.className = v;
      else if (k === "textContent") node.textContent = v;
      else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
      else node.setAttribute(k, String(v));
    }
    for (const child of children) {
      if (child === null || child === undefined) continue;
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    }
    return node;
  }

  function svgEl(tag, attrs = {}, children = []) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) {
      node.setAttribute(k, String(v));
    }
    for (const child of children) {
      if (child) node.appendChild(child);
    }
    return node;
  }

  function scoreColor(score) {
    if (score >= 80) return "#FF294B";
    if (score >= 70) return "#FFB020";
    return "#3B82FF";
  }

  function buildScoreRing(score, size = 40, stroke = 3.2) {
    const r = (size - stroke * 2) / 2;
    const c = 2 * Math.PI * r;
    const pct = Math.max(0, Math.min(100, Number(score) || 0)) / 100;
    const offset = c * (1 - pct);
    const color = scoreColor(score);

    const svg = svgEl("svg", { width: size, height: size, viewBox: `0 0 ${size} ${size}` }, [
      svgEl("circle", {
        cx: size / 2,
        cy: size / 2,
        r,
        fill: "none",
        stroke: "rgba(255,255,255,0.08)",
        "stroke-width": stroke,
      }),
      svgEl("circle", {
        cx: size / 2,
        cy: size / 2,
        r,
        fill: "none",
        stroke: color,
        "stroke-width": stroke,
        "stroke-linecap": "round",
        "stroke-dasharray": c.toFixed(2),
        "stroke-dashoffset": offset.toFixed(2),
      }),
    ]);

    const wrap = el("div", { className: "score-ring-wrap" }, [
      svg,
      el("span", { className: "score-ring-num", textContent: String(Number(score) || 0) }),
    ]);
    wrap.style.width = `${size}px`;
    wrap.style.height = `${size}px`;
    wrap.querySelector(".score-ring-num").style.color = color;
    if (size >= 60) {
      wrap.querySelector(".score-ring-num").style.fontSize = "19px";
    }
    return wrap;
  }

  function buildDonutChart(containerId, slices, centerLabel) {
    const target = document.getElementById(containerId);
    target.replaceChildren();
    const total = slices.reduce((acc, s) => acc + s.value, 0) || 1;
    const size = 92;
    const stroke = 11;
    const r = (size - stroke) / 2;
    const c = 2 * Math.PI * r;

    const svg = svgEl("svg", { width: size, height: size, viewBox: `0 0 ${size} ${size}` });
    svg.style.transform = "rotate(-90deg)";
    svg.style.flexShrink = "0";
    svg.appendChild(
      svgEl("circle", { cx: size / 2, cy: size / 2, r, fill: "none", stroke: "rgba(255,255,255,0.06)", "stroke-width": stroke })
    );

    let accum = 0;
    for (const s of slices) {
      if (s.value <= 0) continue;
      const frac = s.value / total;
      const dash = frac * c;
      const gap = c - dash;
      const circle = svgEl("circle", {
        cx: size / 2,
        cy: size / 2,
        r,
        fill: "none",
        stroke: s.color,
        "stroke-width": stroke,
        "stroke-dasharray": `${dash.toFixed(2)} ${gap.toFixed(2)}`,
        "stroke-dashoffset": (-accum * c).toFixed(2),
      });
      svg.appendChild(circle);
      accum += frac;
    }

    const legend = el(
      "div",
      { className: "donut-legend" },
      [
        el("div", { className: "card-sub", textContent: centerLabel }),
        ...slices.map((s) => {
          const sw = el("span", { className: "legend-swatch" });
          sw.style.background = s.color;
          return el(
            "div",
            {
              className: typeof s.onClick === "function" ? "legend-row clickable" : "legend-row",
              onClick: s.onClick || null,
            },
            [
              sw,
              el("span", { textContent: `${s.label}: ` }),
              el("strong", { textContent: String(s.value) }),
            ]
          );
        }),
      ]
    );

    target.appendChild(svg);
    target.appendChild(legend);
  }

  function safeHref(url) {
    if (!url || typeof url !== "string") return "";
    const trimmed = url.trim();
    if (!/^https?:\/\//i.test(trimmed)) return "";
    try {
      const u = new URL(trimmed);
      if (u.protocol === "https:" || u.protocol === "http:") return u.href;
    } catch (_) {
      return "";
    }
    return "";
  }

  function cvTrackToCli(cv) {
    if (cv === "Engagement_Manager") return "em";
    if (cv === "GTM_AI_Ops_TAM") return "tam";
    return "ai_se";
  }

  function toast(msg, opts = {}) {
    const stack = document.getElementById("toast-stack");
    const node = el("div", { className: opts.ok ? "toast toast-ok" : "toast" }, [
      el("span", { textContent: msg }),
    ]);
    if (typeof opts.onUndo === "function") {
      node.appendChild(
        el("button", {
          type: "button",
          className: "toast-undo",
          textContent: "Desfazer",
          onClick: async () => {
            node.remove();
            await opts.onUndo();
          },
        })
      );
    }
    stack.appendChild(node);
    window.setTimeout(() => node.remove(), 4800);
  }

  async function apiGet(path, timeoutMs = 20000) {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeoutMs);
    try {
      const res = await fetch(path, { cache: "no-store", signal: controller.signal });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `Falha ao consultar API (HTTP ${res.status})`);
      return data;
    } catch (err) {
      if (err && err.name === "AbortError") {
        throw new Error("Tempo esgotado aguardando a API (timeout).");
      }
      throw err;
    } finally {
      window.clearTimeout(timer);
    }
  }

  async function apiPost(path, body = {}, timeoutMs = 95000) {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeoutMs);
    try {
      const res = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body ?? {}),
        signal: controller.signal,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || "Erro na requisição");
      return data;
    } catch (err) {
      if (err && err.name === "AbortError") {
        throw new Error("Tempo esgotado aguardando a API (timeout). Tente reenviar.");
      }
      throw err;
    } finally {
      window.clearTimeout(timer);
    }
  }

  function switchView(viewName) {
    stopNeuralAudio();
    cancelInterviewRecording();
    cancelLangRecording();
    document.querySelectorAll(".nav-item[data-view]").forEach((b) => {
      const active = b.getAttribute("data-view") === viewName;
      b.classList.toggle("active", active);
      if (active) b.setAttribute("aria-current", "page");
      else b.removeAttribute("aria-current");
    });
    document.querySelectorAll(".view").forEach((v) => {
      v.classList.toggle("active", v.id === `view-${viewName}`);
    });
    document.getElementById("view-title").textContent = VIEW_TITLES[viewName] || "Headhunter OS";
    hideScorePopover();
  }

  /* SCORE POPOVER */
  function showScorePopover(job, anchorEl) {
    const pop = document.getElementById("score-popover");
    const tierLabel = job.score >= 80 ? "S-TIER • SNIPER" : job.score >= 70 ? "A-TIER • FORTE" : "B-TIER • EXPLORAR";
    const breakdown = Array.isArray(job.score_breakdown) && job.score_breakdown.length
      ? job.score_breakdown
      : [{ label: "Score composto", pts: job.score }];

    const rows = breakdown.map((b) =>
      el("div", { className: "pop-row" }, [
        el("span", { textContent: b.label }),
        el("span", {
          className: b.pts < 0 ? "pop-pts neg" : "pop-pts",
          textContent: b.pts >= 0 ? `+${b.pts}` : String(b.pts),
        }),
      ])
    );

    pop.replaceChildren(
      el("div", { className: "pop-top" }, [
        el("span", { className: "pop-tier", textContent: tierLabel }),
        el("span", { className: "pop-total", textContent: `${job.score}/99` }),
      ]),
      el("div", { className: "pop-rows" }, rows),
      el("div", { className: "pop-foot", textContent: `CV: ${job.cv || "AI_Strategist_SE"} • Clique na linha p/ dossiê` })
    );

    const rect = anchorEl.getBoundingClientRect();
    pop.classList.remove("hidden");
    const popRect = pop.getBoundingClientRect();
    let top = rect.top - 6;
    if (top + popRect.height > window.innerHeight - 12) top = window.innerHeight - popRect.height - 12;
    const left = Math.min(rect.right + 12, window.innerWidth - popRect.width - 12);
    pop.style.top = `${Math.max(12, top)}px`;
    pop.style.left = `${left}px`;
  }

  function hideScorePopover() {
    document.getElementById("score-popover").classList.add("hidden");
  }

  /* SLIDE-OVER JOB INSPECTOR DRAWER */
  function openJobDrawer(job) {
    hideScorePopover();
    const pipeUrls = new Set(state.pipeline.map((p) => safeHref(p.url)).filter(Boolean));
    const href = safeHref(job.url);
    const inPipe = Boolean(href && pipeUrls.has(href));
    const tierLabel = job.score >= 80 ? "S-TIER • SNIPER" : job.score >= 70 ? "A-TIER • FORTE" : "B-TIER • EXPLORAR";

    document.getElementById("drawer-kicker").textContent = `${tierLabel} • ${job.source || "ATS"}`;
    document.getElementById("drawer-company").textContent = job.company || "-";

    const body = document.getElementById("drawer-body");
    const breakdown = Array.isArray(job.score_breakdown) ? job.score_breakdown : [];

    const myHeadline = (state.profile && state.profile.headline) || "enterprise tech & AI deployment";
    const personalizedMsg = `Hi [Name], I just applied for the ${job.title} role at ${job.company}. I specialize in ${myHeadline} (UTC-3 / Americas overlap). Would love to connect!`;

    body.replaceChildren(
      el("div", { className: "drawer-score-hero" }, [
        buildScoreRing(job.score, 68, 5),
        el("div", {}, [
          el("div", { className: "drawer-hero-title", textContent: job.title }),
          el("div", { className: "pill-cloud" }, [
            el("span", { className: job.remote ? "pill-tag pill-remote" : "pill-tag pill-sp", textContent: job.geo_bucket || "BR" }),
            el("span", { className: "pill-tag", textContent: job.cv || "AI_Strategist_SE" }),
            job.salary ? el("span", { className: "pill-tag pill-amber", textContent: job.salary }) : null,
          ]),
        ]),
      ]),
      el("div", {}, [
        el("div", { className: "drawer-section-title", textContent: "COMPOSIÇÃO DO SCORE" }),
        el(
          "div",
          { className: "pop-rows" },
          breakdown.map((b) =>
            el("div", { className: "pop-row" }, [
              el("span", { textContent: b.label }),
              el("span", { className: b.pts < 0 ? "pop-pts neg" : "pop-pts", textContent: b.pts >= 0 ? `+${b.pts}` : String(b.pts) }),
            ])
          )
        ),
      ]),
      el("div", { className: "drawer-actions" }, [
        href
          ? el("a", { className: "btn btn-primary", href, target: "_blank", rel: "noopener noreferrer", textContent: "Abrir Vaga Oficial" })
          : el("span", { className: "btn btn-glass", textContent: "Sem URL" }),
        el("button", {
          type: "button",
          className: inPipe ? "btn btn-in-crm" : "btn btn-glass",
          textContent: inPipe ? "Remover do CRM" : "+ Salvar no CRM",
          onClick: async (e) => {
            const btn = e.currentTarget;
            btn.disabled = true;
            try {
              if (inPipe) await removeJobFromPipeline(job);
              else await addJobToPipeline(job);
              const drawer = document.getElementById("job-drawer");
              if (drawer && !drawer.classList.contains("hidden")) {
                openJobDrawer(job);
              }
            } finally {
              btn.disabled = false;
            }
          },
        }),
        el("button", {
          type: "button",
          className: "btn btn-glass",
          textContent: "Tailor CV (2 págs)",
          onClick: () => {
            closeJobDrawer();
            openTailorModal(job.company, job.title, cvTrackToCli(job.cv));
          },
        }),
        el("button", {
          type: "button",
          className: "btn btn-glass",
          textContent: "Copiar Ping LinkedIn",
          onClick: async () => {
            try {
              await navigator.clipboard.writeText(personalizedMsg);
              toast(`Mensagem personalizada p/ ${job.company} copiada!`, { ok: true });
            } catch (_) {
              toast("Não foi possível copiar.");
            }
          },
        }),
      ]),
      el("div", {}, [
        el("div", { className: "drawer-section-title", textContent: "PING PERSONALIZADO PRONTO (< 300 CHARS)" }),
        el("pre", { className: "script-body", textContent: personalizedMsg }),
      ])
    );

    document.getElementById("drawer-backdrop").classList.remove("hidden");
    document.getElementById("job-drawer").classList.remove("hidden");
  }

  function closeJobDrawer() {
    document.getElementById("drawer-backdrop").classList.add("hidden");
    document.getElementById("job-drawer").classList.add("hidden");
  }

  /* COMMAND PALETTE (Cmd+K) */
  function openCmdPalette() {
    const bd = document.getElementById("cmd-backdrop");
    const inp = document.getElementById("cmd-input");
    bd.classList.remove("hidden");
    inp.value = "";
    renderCmdResults("");
    inp.focus();
  }

  function closeCmdPalette() {
    document.getElementById("cmd-backdrop").classList.add("hidden");
  }

  function renderCmdResults(query) {
    const q = (query || "").toLowerCase().trim();
    const actions = [
      { label: "Rodar Varredura nos 87+ ATS Agora", sub: "Ação • Radar", run: () => document.getElementById("btn-run-radar").click() },
      { label: "Abrir JD Sniper (Analisador de Match)", sub: "Aba • AI Match", run: () => switchView("sniper") },
      { label: "Abrir Interview Simulator (PT / EN / ES + Voz)", sub: "Aba • Gemini Live", run: () => switchView("interview") },
      { label: "Gerar CV Sob Medida (Express Tailor)", sub: "Modal • PDF 2 págs", run: () => openTailorModal() },
      { label: "Abrir Pipeline CRM (Kanban)", sub: "Aba • CRM", run: () => switchView("pipeline") },
      { label: "Ver Métricas & Relatórios Diários", sub: "Aba • Analytics", run: () => switchView("analytics") },
      { label: "Ver Outbound Scripts (LinkedIn / Referral)", sub: "Aba • Scripts", run: () => switchView("outbound") },
      { label: "Abrir Referrals & Networking CRM", sub: "Aba • Pessoas-Chave", run: () => switchView("referrals") },
      { label: "Abrir Pre-Call Dossier & Calculadora de Oferta", sub: "Aba • Executive", run: () => switchView("executive") },
      { label: "Abrir Profile Studio (LinkedIn / Glassdoor / Wellfound)", sub: "Aba • Auditoria 0-100", run: () => switchView("profile") },
      { label: "Abrir Language Lab (Teste de Fluência EN / ES / PT)", sub: "Aba • Voz 0-100", run: () => switchView("languages") },
      { label: "Abrir Career Advisor (Consultor de Carreira IA)", sub: "Aba • Estratégia", run: () => switchView("advisor") },
    ];

    const jobMatches = (state.radar.jobs || [])
      .filter((j) => !q || `${j.company} ${j.title} ${j.location} ${j.source}`.toLowerCase().includes(q))
      .slice(0, 8)
      .map((j) => ({
        label: `${j.company} - ${j.title}`,
        sub: `Score ${j.score} • ${j.geo_bucket} • ${j.source}`,
        run: () => {
          switchView("radar");
          openJobDrawer(j);
        },
      }));

    const filteredActions = actions.filter((a) => !q || `${a.label} ${a.sub}`.toLowerCase().includes(q));
    state.cmdItems = [...filteredActions, ...jobMatches].slice(0, 12);
    state.cmdSelected = 0;

    const list = document.getElementById("cmd-results");
    list.replaceChildren();
    if (!state.cmdItems.length) {
      list.appendChild(el("div", { className: "empty", textContent: "Nenhum resultado encontrado." }));
      return;
    }

    state.cmdItems.forEach((item, idx) => {
      list.appendChild(
        el("button", {
          type: "button",
          className: idx === 0 ? "cmd-item selected" : "cmd-item",
          onClick: () => {
            closeCmdPalette();
            item.run();
          },
        }, [
          el("span", { textContent: item.label }),
          el("span", { className: "cmd-item-sub", textContent: item.sub }),
        ])
      );
    });
  }

  function renderMetrics() {
    const jobs = state.radar.jobs || [];
    const s = state.radar.stats || {};
    const total = s.total ?? jobs.length;
    const remote = s.remote ?? jobs.filter((j) => j.remote).length;
    const sp = s.sp ?? jobs.filter((j) => !j.remote).length;
    const stier = jobs.filter((j) => (j.score || 0) >= 80).length;
    const newN = s.new ?? jobs.filter((j) => j.is_new).length;
    const boards = s.total_boards ?? 87;

    document.getElementById("m-total").textContent = String(total);
    document.getElementById("m-geo-split").textContent = `${remote} Remoto • ${sp} São Paulo`;
    document.getElementById("m-stier").textContent = String(stier);
    document.getElementById("m-new").textContent = String(newN);

    const pipeTotal = state.pipeline.length;
    const inInterview = state.pipeline.filter((x) =>
      ["Triagem RH", "Entrevista Técnica / Case", "Final / HM", "Offer"].includes(x.status)
    ).length;
    document.getElementById("m-pipe").textContent = String(pipeTotal);
    document.getElementById("m-pipe-sub").textContent = `${inInterview} em entrevista`;

    document.getElementById("nav-count-radar").textContent = String(total);
    document.getElementById("nav-count-pipeline").textContent = String(pipeTotal);
    document.getElementById("nav-count-resumes").textContent = String(
      (state.resumes?.base || []).length + (state.resumes?.tailored || []).length
    );
    document.getElementById("nav-count-reports").textContent = String(
      state.analytics && state.analytics.reports ? state.analytics.reports.length : 0
    );
    const ctNav = document.getElementById("nav-count-contacts");
    if (ctNav) ctNav.textContent = String(state.contacts.length);

    if (state.analytics) {
      const wDone = state.analytics.weekly_applied || 0;
      const wGoal = state.analytics.weekly_goal || 10;
      document.getElementById("weekly-ratio").textContent = `${wDone} / ${wGoal}`;
      document.getElementById("weekly-fill").style.width = `${Math.min(100, Math.round((wDone / wGoal) * 100))}%`;
      const due = (state.analytics.followups_due || []).length;
      const fuEl = document.getElementById("followup-alert");
      fuEl.textContent = due > 0 ? `${due} follow-up(s) D+5 vencendo hoje` : "0 follow-ups D+5 vencendo hoje";
      fuEl.classList.toggle("alert", due > 0);
    }

    document.getElementById("sidebar-last-scan").textContent = `Scan: ${state.radar.generated_at || "-"}`;
    document.getElementById("header-meta").textContent = `${boards} ATS Boards • Google Careers BR • LinkedIn 7d`;
  }

  function renderRadar() {
    const tbody = document.getElementById("radar-tbody");
    tbody.replaceChildren();

    const q = state.filters.search.toLowerCase();
    const filtered = (state.radar.jobs || []).filter((j) => {
      if (state.filters.onlyNew && !j.is_new) return false;
      if (state.filters.geo === "remote" && !j.remote) return false;
      if (state.filters.geo === "sp" && j.remote) return false;
      if (state.filters.geo === "google" && (j.company || "").toLowerCase() !== "google") return false;
      if (state.filters.track !== "all" && j.cv !== state.filters.track) return false;
      if (state.filters.source !== "all" && j.source !== state.filters.source) return false;
      const sc = Number(j.score) || 0;
      if (state.filters.tier === "S" && sc < 80) return false;
      if (state.filters.tier === "A" && (sc < 70 || sc >= 80)) return false;
      if (state.filters.tier === "B" && sc >= 70) return false;
      if (q) {
        const hay = `${j.company} ${j.title} ${j.location} ${j.source} ${j.cv}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (!filtered.length) {
      tbody.appendChild(
        el("tr", {}, [el("td", { colspan: "6", className: "empty", textContent: "Nenhuma vaga encontrada com esses filtros." })])
      );
      return;
    }

    const pipeUrls = new Set(state.pipeline.map((p) => safeHref(p.url)).filter(Boolean));

    for (const j of filtered) {
      const href = safeHref(j.url);
      const inPipe = Boolean(href && pipeUrls.has(href));

      const ring = buildScoreRing(j.score, 40, 3.2);
      ring.addEventListener("mouseenter", (e) => showScorePopover(j, e.currentTarget));
      ring.addEventListener("mouseleave", hideScorePopover);

      const jobHead = el("div", { className: "job-head" }, [
        el("span", { className: "job-co", textContent: j.company || "-" }),
        j.is_new ? el("span", { className: "badge-new", textContent: "NEW" }) : null,
      ]);

      const titleLink = href
        ? el("a", {
            className: "job-title",
            href,
            target: "_blank",
            rel: "noopener noreferrer",
            textContent: j.title || "Sem título",
            onClick: (e) => e.stopPropagation(),
          })
        : el("span", { className: "job-title", textContent: j.title || "Sem título" });

      const toggleBtn = el("button", {
        type: "button",
        className: inPipe ? "btn btn-in-crm btn-xs" : "btn btn-glass btn-xs",
        textContent: inPipe ? "No CRM" : "+ Pipeline",
        onMouseenter: (e) => {
          if (inPipe) e.currentTarget.textContent = "Remover";
        },
        onMouseleave: (e) => {
          if (inPipe) e.currentTarget.textContent = "No CRM";
        },
        onClick: async (e) => {
          e.stopPropagation();
          const btn = e.currentTarget;
          btn.disabled = true;
          try {
            if (inPipe) await removeJobFromPipeline(j);
            else await addJobToPipeline(j);
          } finally {
            btn.disabled = false;
          }
        },
      });

      const tailorBtn = el("button", {
        type: "button",
        className: "btn btn-glass btn-xs",
        textContent: "Tailor CV",
        onClick: (e) => {
          e.stopPropagation();
          openTailorModal(j.company, j.title, cvTrackToCli(j.cv));
        },
      });

      const tr = el("tr", { onClick: () => openJobDrawer(j) }, [
        el("td", {}, [ring]),
        el("td", {}, [jobHead, titleLink]),
        el("td", {}, [
          el("span", {
            className: j.remote ? "pill-tag pill-remote" : "pill-tag pill-sp",
            textContent: j.geo_bucket || (j.remote ? "Remote" : "São Paulo"),
          }),
          el("span", { className: "loc-detail", textContent: j.location || "" }),
        ]),
        el("td", {}, [el("span", { className: "pill-tag", textContent: j.cv || "AI_Strategist_SE" })]),
        el("td", {}, [el("span", { className: "pill-tag", textContent: j.source || "ATS" })]),
        el("td", {}, [el("div", { className: "row-actions" }, [toggleBtn, tailorBtn])]),
      ]);
      tbody.appendChild(tr);
    }
  }

  async function addJobToPipeline(j) {
    try {
      const res = await apiPost("/api/pipeline/upsert", {
        company: j.company,
        title: j.title,
        url: j.url,
        location: j.location,
        cv: j.cv,
        salary_anchor: j.salary || "",
        status: "Backlog",
        notes: `Score ${j.score}/99 (${j.source})`,
      });
      state.pipeline = res.items || state.pipeline;
      await refreshAnalytics();
      renderMetrics();
      renderRadar();
      renderPipeline();
      populateInterviewPicker();
      toast(`${j.company} adicionado ao Pipeline.`, { ok: true, onUndo: () => removeJobFromPipeline(j) });
    } catch (err) {
      toast(err.message);
    }
  }

  async function removeJobFromPipeline(j) {
    try {
      const res = await apiPost("/api/pipeline/delete", { url: j.url });
      state.pipeline = res.items || [];
      await refreshAnalytics();
      renderMetrics();
      renderRadar();
      renderPipeline();
      populateInterviewPicker();
      toast(`${j.company} removido do Pipeline.`, { onUndo: () => addJobToPipeline(j) });
    } catch (err) {
      toast(err.message);
    }
  }

  /* JD SNIPER RENDERER */
  function renderSniperResult(data) {
    const out = document.getElementById("sniper-output");
    const matchedPills = (data.matched || []).length
      ? data.matched.map((m) => el("span", { className: "pill-tag pill-remote", textContent: m }))
      : [el("span", { className: "card-sub", textContent: "Nenhuma skill principal detectada." })];

    const injectPills = (data.inject_keywords || []).length
      ? data.inject_keywords.map((k) => el("span", { className: "pill-tag pill-amber", textContent: k }))
      : [el("span", { className: "card-sub", textContent: "CV base já cobre os termos principais." })];

    const flagPills = (data.red_flags || []).length
      ? data.red_flags.map((f) => el("span", { className: "pill-tag pill-red", textContent: f }))
      : [el("span", { className: "pill-tag pill-remote", textContent: "Zero red flags técnicos detectados" })];

    out.replaceChildren(
      el("div", { className: "drawer-score-hero" }, [
        buildScoreRing(data.score, 74, 5.5),
        el("div", {}, [
          el("span", { className: "modal-kicker", textContent: `${data.tier} • ${data.track_label}` }),
          el("div", { className: "drawer-hero-title", textContent: data.verdict }),
          el("div", { className: "card-sub", textContent: `Âncora sugerida: ${data.salary_hint}` }),
        ]),
      ]),
      el("div", { className: "mt-16" }, [
        el("div", { className: "drawer-section-title", textContent: "PONTOS FORTES QUE BATEM COM SEU PERFIL" }),
        el("div", { className: "pill-cloud" }, matchedPills),
      ]),
      el("div", { className: "mt-16" }, [
        el("div", { className: "drawer-section-title", textContent: "KEYWORDS SEGURAS PARA INJETAR NO CV" }),
        el("div", { className: "pill-cloud" }, injectPills),
      ]),
      el("div", { className: "mt-16" }, [
        el("div", { className: "drawer-section-title", textContent: "RED FLAGS / PONTOS DE ATENÇÃO" }),
        el("div", { className: "pill-cloud" }, flagPills),
      ]),
      el("div", { className: "modal-actions mt-20" }, [
        el("button", {
          type: "button",
          className: "btn btn-primary btn-full",
          textContent: "Gerar CV Sob Medida com essas Keywords",
          onClick: () => {
            openTailorModal(
              data.company,
              data.role,
              data.track,
              (data.inject_keywords || []).join(", ")
            );
          },
        }),
      ])
    );
  }

  function renderPipeline() {
    const container = document.getElementById("pipeline-container");
    container.replaceChildren();

    const filtered = state.pipeline.filter((item) => {
      if (state.filters.pipeStatus === "all") return true;
      return item.status === state.filters.pipeStatus;
    });

    if (state.pipeViewMode === "kanban") {
      const columns = [
        { key: "backlog", title: "BACKLOG", statuses: ["Backlog"] },
        { key: "applied", title: "REFERRAL / APLICADO", statuses: ["Referral Solicitado", "Aplicado", "Ping Enviado"] },
        { key: "interview", title: "EM ENTREVISTA", statuses: ["Triagem RH", "Entrevista Técnica / Case", "Final / HM"] },
        { key: "offer", title: "OFFER / FECHADO", statuses: ["Offer", "Encerrado"] },
      ];

      const board = el("div", { className: "kanban-board" });
      for (const col of columns) {
        const colItems = filtered.filter((x) => col.statuses.includes(x.status));
        const colEl = el("div", { className: "kanban-col" }, [
          el("div", { className: "kanban-col-head" }, [
            el("span", { className: "kanban-col-title", textContent: col.title }),
            el("span", { className: "kanban-col-count", textContent: String(colItems.length) }),
          ]),
        ]);
        if (!colItems.length) colEl.appendChild(el("div", { className: "empty", textContent: "Vazio" }));
        else for (const item of colItems) colEl.appendChild(buildKanbanCard(item));
        board.appendChild(colEl);
      }
      container.appendChild(board);
      return;
    }

    const wrap = el("div", { className: "surface-table" });
    const tbody = el("tbody");
    if (!filtered.length) {
      tbody.appendChild(el("tr", {}, [el("td", { colspan: "6", className: "empty", textContent: "Nenhuma candidatura." })]));
    } else {
      for (const item of filtered) {
        const href = safeHref(item.url);
        tbody.appendChild(
          el("tr", {}, [
            el("td", {}, [
              el("div", { className: "job-co", textContent: item.company }),
              href
                ? el("a", { className: "job-title", href, target: "_blank", rel: "noopener noreferrer", textContent: item.title })
                : el("span", { className: "job-title", textContent: item.title }),
            ]),
            el("td", {}, [buildStatusSelect(item)]),
            el("td", {}, [el("span", { className: "pill-tag", textContent: item.salary_anchor || "-" })]),
            el("td", {}, [el("span", { className: "pill-tag", textContent: item.cv || "AI_Strategist_SE" })]),
            el("td", {}, [el("span", { className: "loc-detail", textContent: item.contact || "-" })]),
            el("td", {}, [
              el("div", { className: "row-actions" }, [
                el("button", { type: "button", className: "btn btn-glass btn-xs", textContent: "Editar", onClick: () => openAppModal(item) }),
                el("button", {
                  type: "button",
                  className: "btn btn-glass btn-xs",
                  textContent: "Remover",
                  onClick: async (e) => {
                    const btn = e.currentTarget;
                    btn.disabled = true;
                    try {
                      await deletePipelineById(item);
                    } finally {
                      btn.disabled = false;
                    }
                  },
                }),
              ]),
            ]),
          ])
        );
      }
    }
    wrap.appendChild(
      el("table", { className: "table" }, [
        el("thead", {}, [
          el("tr", {}, [
            el("th", { textContent: "EMPRESA & CARGO" }),
            el("th", { textContent: "STATUS" }),
            el("th", { textContent: "ÂNCORA" }),
            el("th", { textContent: "CV" }),
            el("th", { textContent: "CONTATO" }),
            el("th", { className: "col-actions", textContent: "AÇÕES" }),
          ]),
        ]),
        tbody,
      ])
    );
    container.appendChild(wrap);
  }

  function buildStatusSelect(item) {
    const sel = el("select", {
      className: "status-mini",
      "aria-label": "Alterar status",
      onChange: async (e) => {
        const selectEl = e.currentTarget;
        const prevStatus = item.status;
        const updated = { ...item, status: selectEl.value };
        selectEl.disabled = true;
        try {
          const res = await apiPost("/api/pipeline/upsert", updated);
          state.pipeline = res.items || state.pipeline;
          await refreshAnalytics();
          renderMetrics();
          renderPipeline();
          toast(`${item.company} -> ${updated.status}`, { ok: true });
        } catch (err) {
          selectEl.value = prevStatus;
          toast(err.message);
        } finally {
          selectEl.disabled = false;
        }
      },
    });
    for (const st of STATUS_LIST) {
      const opt = el("option", { value: st, textContent: st });
      if (st === item.status) opt.selected = true;
      sel.appendChild(opt);
    }
    return sel;
  }

  function buildKanbanCard(item) {
    const href = safeHref(item.url);
    const meta = [];
    if (item.salary_anchor) meta.push(el("span", { className: "pill-tag pill-remote", textContent: item.salary_anchor }));
    if (item.cv) meta.push(el("span", { className: "pill-tag", textContent: item.cv }));

    const children = [
      el("div", { className: "k-co", textContent: item.company }),
      href
        ? el("a", { className: "k-title", href, target: "_blank", rel: "noopener noreferrer", textContent: item.title })
        : el("div", { className: "k-title", textContent: item.title }),
      el("div", { className: "k-meta" }, meta),
    ];
    if (item.notes) children.push(el("div", { className: "k-notes", textContent: item.notes }));
    children.push(
      el("div", { className: "k-foot" }, [
        buildStatusSelect(item),
        el("div", { className: "row-actions" }, [
          el("button", { type: "button", className: "btn btn-glass btn-xs", textContent: "Editar", onClick: () => openAppModal(item) }),
          el("button", {
            type: "button",
            className: "btn btn-glass btn-xs",
            textContent: "×",
            "aria-label": "Remover",
            onClick: async (e) => {
              const btn = e.currentTarget;
              btn.disabled = true;
              try {
                await deletePipelineById(item);
              } finally {
                btn.disabled = false;
              }
            },
          }),
        ]),
      ])
    );
    return el("article", { className: "k-card" }, children);
  }

  async function deletePipelineById(item) {
    try {
      const res = await apiPost("/api/pipeline/delete", { id: item.id });
      state.pipeline = res.items || [];
      await refreshAnalytics();
      renderMetrics();
      renderRadar();
      renderPipeline();
      populateInterviewPicker();
      toast(`${item.company} removido do CRM.`, {
        onUndo: async () => {
          try {
            const r2 = await apiPost("/api/pipeline/upsert", item);
            state.pipeline = r2.items || state.pipeline;
            await refreshAnalytics();
            renderMetrics();
            renderRadar();
            renderPipeline();
            populateInterviewPicker();
          } catch (undoErr) {
            toast(undoErr.message);
          }
        },
      });
    } catch (err) {
      toast(err.message);
    }
  }

  function renderBarChart(elId, entries, colorClass = "", onRowClick = null) {
    const target = document.getElementById(elId);
    target.replaceChildren();
    if (!entries || !entries.length) {
      target.appendChild(el("div", { className: "empty", textContent: "Sem dados." }));
      return;
    }
    const maxVal = Math.max(1, ...entries.map(([, v]) => Number(v) || 0));
    for (const [label, rawVal] of entries) {
      const val = Number(rawVal) || 0;
      const pct = Math.max(0, Math.min(100, Math.round((val / maxVal) * 100)));
      const fill = el("div", { className: `bar-fill ${colorClass}` });
      fill.style.width = `${pct}%`;
      target.appendChild(
        el(
          "div",
          {
            className: typeof onRowClick === "function" ? "bar-row clickable" : "bar-row",
            onClick: typeof onRowClick === "function" ? () => onRowClick(label) : null,
          },
          [
            el("span", { className: "bar-label", textContent: label }),
            el("div", { className: "bar-track" }, [fill]),
            el("span", { className: "bar-val", textContent: String(val) }),
          ]
        )
      );
    }
  }

  function updateForecast() {
    const appsPerWeek = Number(document.getElementById("sim-apps").value || 10);
    const refPct = Number(document.getElementById("sim-ref").value || 40) / 100;
    document.getElementById("sim-apps-val").textContent = String(appsPerWeek);
    document.getElementById("sim-ref-val").textContent = `${Math.round(refPct * 100)}%`;

    // Realist executive headhunter conversion model: Cold ~4.5%, Referral/Direct Outbound ~22%
    const blendedConv = (1 - refPct) * 0.045 + refPct * 0.22;
    const interviewsPerMonth = Math.max(0.5, appsPerWeek * 4.2 * blendedConv);
    const weeksToOffer = Math.max(3, Math.round((4.5 / (interviewsPerMonth / 4.2)) + 2.5));
    const expectedOffers12w = (appsPerWeek * 12 * blendedConv) / 4.5;
    const probMar = Math.min(97, Math.round((1 - Math.exp(-expectedOffers12w)) * 100));

    document.getElementById("sim-interviews").textContent = `${interviewsPerMonth.toFixed(1)} / mês`;
    document.getElementById("sim-weeks").textContent = `~${weeksToOffer} sem.`;
    document.getElementById("sim-prob").textContent = `${probMar}%`;
  }

  function renderAiInsights() {
    const box = document.getElementById("ai-insights-list");
    box.replaceChildren();
    const jobs = state.radar.jobs || [];
    const sTierJobs = jobs.filter((j) => (j.score || 0) >= 80);
    const wDone = (state.analytics && state.analytics.weekly_applied) || 0;
    const topRemote = jobs.find((j) => j.remote);
    const items = [];

    if (sTierJobs.length > 0) {
      items.push({
        cls: "insight-item",
        text: `Você tem ${sTierJobs.length} vagas S-Tier (80+) abertas agora (topo: ${sTierJobs[0].company} - ${sTierJobs[0].title}). Priorize aplicar com Tailor CV + ping direto no HM.`,
      });
    }
    if (wDone < 5) {
      items.push({
        cls: "insight-item insight-blue",
        text: `Ritmo semanal atual: ${wDone}/10 aplicações. Subir para 8-10/semana com 40% via referral/outbound eleva sua chance de oferta até Mar/2027 para >80%.`,
      });
    }
    if (topRemote) {
      items.push({
        cls: "insight-item insight-green",
        text: `Melhor oportunidade Remoto LATAM/USD ativa: ${topRemote.company} - ${topRemote.title} (Score ${topRemote.score}).`,
      });
    }

    for (const it of items) {
      box.appendChild(el("div", { className: it.cls, textContent: it.text }));
    }
  }

  function jumpToRadarFilter(patch) {
    state.filters = { ...state.filters, search: "", geo: "all", track: "all", source: "all", tier: "all", onlyNew: false, ...patch };
    const trackSel = document.getElementById("filter-track");
    const sourceSel = document.getElementById("filter-source");
    if (trackSel) {
      const hasTrack = Array.from(trackSel.options).some((o) => o.value === state.filters.track);
      trackSel.value = hasTrack ? state.filters.track : "all";
      if (!hasTrack) state.filters.track = "all";
    }
    if (sourceSel) {
      const hasSource = Array.from(sourceSel.options).some((o) => o.value === state.filters.source);
      if (hasSource) {
        sourceSel.value = state.filters.source;
      } else {
        sourceSel.value = "all";
        if (state.filters.source && state.filters.source !== "all") {
          state.filters.search = state.filters.source;
        }
        state.filters.source = "all";
      }
    }
    document.getElementById("radar-search").value = state.filters.search;
    document.getElementById("filter-only-new").checked = state.filters.onlyNew;
    document.querySelectorAll("#geo-pills .seg-btn").forEach((x) =>
      x.classList.toggle("active", x.getAttribute("data-geo") === state.filters.geo)
    );
    switchView("radar");
    renderRadar();
    if (state.filters.tier && state.filters.tier !== "all") {
      const tierLabel = state.filters.tier === "S" ? "S-Tier (80+)" : state.filters.tier === "A" ? "A-Tier (70-79)" : "B-Tier (<70)";
      toast(`Filtrando Radar: ${tierLabel} (clique em "Todas" para limpar)`);
    }
  }

  async function loadReportContent(name) {
    const viewer = document.getElementById("report-viewer");
    if (!name) {
      viewer.textContent = "Nenhum relatório disponível.";
      return;
    }
    viewer.textContent = "Carregando relatório...";
    try {
      const data = await apiGet(`/api/reports?name=${encodeURIComponent(name)}`);
      viewer.textContent = data.content || "";
    } catch (_) {
      viewer.textContent = "Erro ao carregar relatório.";
    }
  }

  function renderAnalytics() {
    if (!state.analytics) return;
    document.getElementById("an-avg-score").textContent = `Score médio do pool: ${state.analytics?.avg_score ?? 0}/99`;

    const geoMap = Object.fromEntries(state.analytics.by_geo || []);
    buildDonutChart(
      "donut-geo",
      [
        { label: "Remoto LATAM/BR", value: geoMap["Remote LATAM/BR"] || 0, color: "#10E58B", onClick: () => jumpToRadarFilter({ geo: "remote" }) },
        { label: "São Paulo", value: geoMap["São Paulo / Híbrido"] || 0, color: "#3B82FF", onClick: () => jumpToRadarFilter({ geo: "sp" }) },
      ],
      "GEOGRAFIA"
    );

    const tierMap = Object.fromEntries(state.analytics.by_tier || []);
    buildDonutChart(
      "donut-tiers",
      [
        { label: "S-Tier (80+)", value: tierMap["S-TIER"] || 0, color: "#FF294B", onClick: () => jumpToRadarFilter({ tier: "S" }) },
        { label: "A-Tier (70-79)", value: tierMap["A-TIER"] || 0, color: "#FFB020", onClick: () => jumpToRadarFilter({ tier: "A" }) },
        { label: "B-Tier (<70)", value: tierMap["B-TIER"] || 0, color: "#3B82FF", onClick: () => jumpToRadarFilter({ tier: "B" }) },
      ],
      "QUALIDADE"
    );

    renderBarChart("chart-sources", state.analytics.by_source, "", (src) => jumpToRadarFilter({ source: src }));
    renderBarChart("chart-funnel", state.analytics.funnel, "fill-green", () => switchView("pipeline"));
    renderBarChart("chart-tracks", state.analytics.by_track, "fill-amber", (tr) => jumpToRadarFilter({ track: tr }));
    renderAiInsights();
    updateForecast();

    const sel = document.getElementById("report-selector");
    const prev = sel.value;
    sel.replaceChildren();
    const reports = state.analytics.reports || [];
    for (const r of reports) {
      sel.appendChild(el("option", { value: r.name, textContent: `${r.date} (${r.size_kb} KB)` }));
    }
    if (reports.length) {
      sel.value = reports.some((r) => r.name === prev) ? prev : reports[0].name;
      loadReportContent(sel.value);
    } else {
      loadReportContent("");
    }
  }

  function renderResumes() {
    const baseList = document.getElementById("base-resumes-list");
    const tailList = document.getElementById("tailored-resumes-list");
    baseList.replaceChildren();
    tailList.replaceChildren();

    const buildRow = (r) => {
      const pdfUrl = `/api/pdf?scope=${encodeURIComponent(r.scope)}&name=${encodeURIComponent(r.name)}`;
      return el("div", { className: "resume-row" }, [
        el("div", {}, [
          el("div", { className: "resume-name", textContent: r.name }),
          el("div", { className: "resume-meta", textContent: `${r.size_kb} KB • ${r.modified}` }),
        ]),
        el("a", {
          className: "btn btn-glass btn-xs",
          href: pdfUrl,
          target: "_blank",
          rel: "noopener noreferrer",
          textContent: "Abrir PDF",
        }),
      ]);
    };

    const baseItems = state.resumes?.base || [];
    const tailoredItems = state.resumes?.tailored || [];
    if (!baseItems.length) {
      baseList.appendChild(el("div", { className: "empty", textContent: "Nenhum CV base encontrado." }));
    } else {
      for (const r of baseItems) baseList.appendChild(buildRow(r));
    }
    if (!tailoredItems.length) {
      tailList.appendChild(
        el("div", { className: "empty", textContent: "Nenhum CV sob medida gerado ainda. Use 'Tailor CV' ou 'JD Sniper'." })
      );
    } else {
      for (const r of tailoredItems) tailList.appendChild(buildRow(r));
    }
  }

  function renderOutbound() {
    const grid = document.getElementById("outbound-grid");
    grid.replaceChildren();
    for (const sc of OUTBOUND_SCRIPTS) {
      grid.appendChild(
        el("article", { className: "script-card" }, [
          el("div", { className: "card-head" }, [
            el("div", {}, [
              el("h2", { textContent: sc.title }),
              el("span", { className: "card-sub", textContent: sc.tag }),
            ]),
            el("button", {
              type: "button",
              className: "btn btn-glass btn-xs",
              textContent: "Copiar",
              onClick: async () => {
                try {
                  await navigator.clipboard.writeText(sc.body);
                  toast("Template copiado!", { ok: true });
                } catch (_) {
                  toast("Não foi possível copiar.");
                }
              },
            }),
          ]),
          el("pre", { className: "script-body", textContent: sc.body }),
        ])
      );
    }
  }

  /* TRILINGUAL INTERVIEW SIMULATOR */
  function candidateDisplayLabel() {
    const first = (state.profile?.name || "").trim().split(/\s+/)[0];
    const tag = (first || state.profile?.brand_tag || "CANDIDATO").toUpperCase();
    return `VOCÊ (${tag})`;
  }

  function pickAudioMimeType() {
    if (typeof MediaRecorder === "undefined" || typeof MediaRecorder.isTypeSupported !== "function") {
      return "";
    }
    const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus", "audio/ogg"];
    for (const c of candidates) {
      try {
        if (MediaRecorder.isTypeSupported(c)) return c;
      } catch (_) {}
    }
    return "";
  }

  function cancelInterviewRecording() {
    const iv = state.interview;
    if (iv.recTimer) {
      window.clearInterval(iv.recTimer);
      iv.recTimer = null;
    }
    if (iv.recording || iv.recorder) {
      iv.cancelled = true;
      try {
        if (iv.recorder && iv.recorder.state !== "inactive") iv.recorder.stop();
      } catch (_) {}
    }
    if (iv.stream) {
      try {
        iv.stream.getTracks().forEach((t) => t.stop());
      } catch (_) {}
      iv.stream = null;
    }
    iv.recording = false;
    iv.starting = false;
    iv.recorder = null;
    iv.chunks = [];
    const micBtn = document.getElementById("btn-iv-mic");
    const micLbl = document.getElementById("iv-mic-label");
    if (micBtn) micBtn.classList.remove("recording", "recording-warn");
    if (micLbl) micLbl.textContent = "Gravar Voz";
  }

  function cancelLangRecording() {
    const lt = state.langTest;
    if (lt.timer) {
      window.clearInterval(lt.timer);
      lt.timer = null;
    }
    if (lt.recording || lt.recorder) {
      lt.cancelled = true;
      try {
        if (lt.recorder && lt.recorder.state !== "inactive") lt.recorder.stop();
      } catch (_) {}
    }
    if (lt.stream) {
      try {
        lt.stream.getTracks().forEach((t) => t.stop());
      } catch (_) {}
      lt.stream = null;
    }
    lt.recording = false;
    lt.starting = false;
    lt.recorder = null;
    lt.chunks = [];
    const btn = document.getElementById("btn-lg-mic");
    const lbl = document.getElementById("lg-mic-label");
    if (btn) btn.classList.remove("recording");
    if (lbl) lbl.textContent = "Gravar Teste de Voz";
  }

  function populateInterviewPicker() {
    const sel = document.getElementById("iv-job-picker");
    if (!sel) return;
    sel.replaceChildren(el("option", { value: "", textContent: "- Selecionar vaga do Radar / Pipeline -" }));
    const combined = [
      ...state.pipeline.map((p) => ({ company: p.company || "", title: p.title || "", cv: p.cv || "AI_Strategist_SE", tag: "CRM" })),
      ...(state.radar.jobs || []).slice(0, 20).map((j) => ({ company: j.company || "", title: j.title || "", cv: j.cv || "AI_Strategist_SE", tag: `Score ${j.score ?? 0}` })),
    ];
    combined.forEach((item) => {
      sel.appendChild(
        el("option", {
          value: JSON.stringify({ company: item.company, title: item.title, cv: item.cv }),
          textContent: `[${item.tag}] ${item.company} - ${(item.title || "").slice(0, 52)}`,
        })
      );
    });
  }

  function stopNeuralAudio() {
    if (state.interview.currentAudio) {
      try {
        state.interview.currentAudio.pause();
        state.interview.currentAudio.currentTime = 0;
      } catch (_) {}
      state.interview.currentAudio = null;
    }
  }

  function playNeuralAudio(audioObj) {
    if (!audioObj || !audioObj.data) return;
    stopNeuralAudio();
    const mime = audioObj.mime_type || "audio/wav";
    const audio = new Audio(`data:${mime};base64,${audioObj.data}`);
    state.interview.currentAudio = audio;
    audio.play().catch(() => {});
  }

  function renderInlineBold(text) {
    const frag = document.createDocumentFragment();
    const parts = String(text || "").split(/(\*\*[^*]+\*\*)/g);
    for (const p of parts) {
      if (p.startsWith("**") && p.endsWith("**") && p.length > 4) {
        frag.appendChild(el("strong", { textContent: p.slice(2, -2) }));
      } else if (p) {
        frag.appendChild(document.createTextNode(p.replace(/^\*|\*$/g, "")));
      }
    }
    return frag;
  }

  function renderFormattedMarkdown(text) {
    const wrap = el("div", { className: "md-body" });
    for (const rawLine of String(text || "").split("\n")) {
      const line = rawLine.trim();
      if (!line) continue;
      if (/^-{3,}$/.test(line)) {
        wrap.appendChild(el("hr", { className: "md-hr" }));
      } else if (/^#{1,4}\s+/.test(line)) {
        const clean = line.replace(/^#{1,4}\s+/, "").replace(/\*\*/g, "");
        wrap.appendChild(el("div", { className: "md-h", textContent: clean }));
      } else if (line.startsWith(">")) {
        const q = el("div", { className: "md-quote" });
        q.appendChild(renderInlineBold(line.replace(/^>\s*/, "")));
        wrap.appendChild(q);
      } else {
        const p = el("div", { className: "md-p" });
        p.appendChild(renderInlineBold(line.replace(/^\*\s+/, "• ")));
        wrap.appendChild(p);
      }
    }
    return wrap;
  }

  function appendChatBubble(role, text, isScorecard = false, audioObj = null) {
    const feed = document.getElementById("iv-chat-feed");
    if (feed.querySelector(".empty")) feed.replaceChildren();
    const labelMap = {
      interviewer: isScorecard ? "EXECUTIVE SCORECARD • GEMINI AI" : "ENTREVISTADOR • GEMINI AI",
      candidate: candidateDisplayLabel(),
    };
    const cls = isScorecard ? "chat-msg scorecard" : `chat-msg ${role}`;
    const bodyNode = isScorecard ? renderFormattedMarkdown(text) : el("span", { className: "chat-body-text", textContent: text });
    const children = [
      el("span", { className: "chat-role-label", textContent: labelMap[role] || role }),
      bodyNode,
    ];
    if (audioObj && audioObj.data) {
      children.push(
        el("div", { className: "mt-16" }, [
          el("button", {
            type: "button",
            className: "btn btn-glass btn-xs",
            textContent: "Ouvir áudio neural novamente",
            onClick: () => playNeuralAudio(audioObj),
          }),
        ])
      );
    }
    const bubble = el("div", { className: cls }, children);
    feed.appendChild(bubble);
    feed.scrollTop = feed.scrollHeight;
    return bubble;
  }

  async function runInterviewTurn(action, candidateText = "", audioPayload = null) {
    const company = document.getElementById("iv-company").value.trim() || "Target Tech Company";
    const role = document.getElementById("iv-role").value.trim() || "Enterprise AI Solutions Engineer";
    const cv = document.getElementById("iv-cv").value;
    const lang = document.getElementById("iv-lang").value;
    const mode = document.getElementById("iv-mode").value;
    const voice = document.getElementById("iv-voice").value || "Fenrir";
    const enableTts = document.getElementById("iv-tts").checked;

    const sendBtn = document.getElementById("btn-iv-send");
    const startBtn = document.getElementById("btn-iv-start");
    const scoreBtn = document.getElementById("btn-iv-scorecard");
    const micBtn = document.getElementById("btn-iv-mic");
    const ivInput = document.getElementById("iv-input");
    sendBtn.disabled = true;
    startBtn.disabled = true;
    scoreBtn.disabled = true;
    micBtn.disabled = true;
    ivInput.disabled = true;
    cancelInterviewRecording();
    stopNeuralAudio();

    let pendingCandidateBubble = null;
    let pendingHistoryIdx = -1;
    if (action === "start") {
      state.interview.history = [];
      state.interview.active = false;
      document.getElementById("btn-iv-export").disabled = true;
      document.getElementById("iv-chat-feed").replaceChildren(
        el("div", { className: "empty", textContent: "Conectando ao Gemini + Neural TTS 3.8..." })
      );
      document.getElementById("iv-arena-title").textContent = `${company} - ${role}`;
      document.getElementById("iv-arena-sub").textContent = `Gemini 3.5 Flash-Lite + Neural TTS 3.8 • Voz ${voice} • ${lang}`;
    } else if (action === "reply") {
      const durTag = audioPayload && audioPayload.duration ? ` (${audioPayload.duration})` : "";
      if (audioPayload) {
        pendingHistoryIdx = state.interview.history.length;
        state.interview.history.push({ role: "candidate", text: `[Áudio multimodal${durTag}]` });
        pendingCandidateBubble = appendChatBubble("candidate", `Áudio multimodal enviado${durTag} - transcrevendo e analisando...`);
      } else if (candidateText) {
        pendingHistoryIdx = state.interview.history.length;
        state.interview.history.push({ role: "candidate", text: candidateText });
        pendingCandidateBubble = appendChatBubble("candidate", candidateText);
      }
    }

    const sendLblPrev = sendBtn.textContent;
    sendBtn.textContent = "Ouvindo...";

    try {
      const reqBody = {
        company,
        role,
        cv,
        lang,
        mode,
        voice,
        enable_tts: enableTts,
        action,
        history: state.interview.history,
      };
      if (audioPayload) {
        reqBody.audio_b64 = audioPayload.data;
        reqBody.audio_mime = audioPayload.mime;
      }

      const res = await apiPost("/api/interview", reqBody, 95000);
      const reply = res.reply || "";
      if (res.transcript && pendingCandidateBubble) {
        const durTag = audioPayload && audioPayload.duration ? ` [${audioPayload.duration}]` : "";
        const bodySpan = pendingCandidateBubble.querySelector(".chat-body-text");
        if (bodySpan) bodySpan.textContent = `${res.transcript}${durTag}`;
        if (pendingHistoryIdx >= 0 && state.interview.history[pendingHistoryIdx]) {
          state.interview.history[pendingHistoryIdx].text = res.transcript;
        }
      }
      state.interview.history.push({ role: "interviewer", text: reply });
      const isCard = action === "scorecard";
      state.interview.active = !isCard;
      if (res.model) {
        document.getElementById("iv-arena-sub").textContent = `${res.model} + Neural TTS 3.8 • Voz ${voice} • ${lang}`;
      }
      appendChatBubble("interviewer", reply, isCard, res.audio || null);
      if (!isCard && res.audio) playNeuralAudio(res.audio);
      document.getElementById("btn-iv-export").disabled = state.interview.history.length === 0;
      ivInput.disabled = isCard;
      micBtn.disabled = isCard;
      sendBtn.disabled = isCard;
      scoreBtn.disabled = isCard;
      if (!isCard) ivInput.focus();
    } catch (err) {
      toast(err.message);
      if (pendingHistoryIdx >= 0 && state.interview.history[pendingHistoryIdx]) {
        state.interview.history.splice(pendingHistoryIdx, 1);
      }
      if (action === "start") {
        state.interview.active = false;
        document.getElementById("iv-chat-feed").replaceChildren(
          el("div", { className: "empty", textContent: `Falha ao iniciar entrevista: ${err.message}` })
        );
        document.getElementById("iv-arena-sub").textContent = "Selecione a vaga, o idioma e clique em Iniciar Entrevista";
      } else if (pendingCandidateBubble && audioPayload) {
        const bodySpan = pendingCandidateBubble.querySelector(".chat-body-text");
        if (bodySpan) {
          bodySpan.textContent = `Falha ao processar áudio: ${err.message}`;
        }
        const retryWrap = el("div", { className: "mt-16" }, [
          el("button", {
            type: "button",
            className: "btn btn-primary btn-xs",
            textContent: "Reenviar áudio sem gravar de novo",
            onClick: () => {
              pendingCandidateBubble.remove();
              runInterviewTurn("reply", "", audioPayload);
            },
          }),
        ]);
        pendingCandidateBubble.appendChild(retryWrap);
      } else if (pendingCandidateBubble && candidateText) {
        pendingCandidateBubble.remove();
        if (!ivInput.value) ivInput.value = candidateText;
      }
      ivInput.disabled = !state.interview.active;
      sendBtn.disabled = !state.interview.active;
      micBtn.disabled = !state.interview.active;
      scoreBtn.disabled = !state.interview.active;
      document.getElementById("btn-iv-export").disabled = state.interview.history.length === 0;
    } finally {
      startBtn.disabled = false;
      sendBtn.textContent = sendLblPrev;
    }
  }

  async function exportInterviewTranscript() {
    if (!state.interview.history.length) return;
    const btn = document.getElementById("btn-iv-export");
    if (btn) btn.disabled = true;
    try {
      const res = await apiPost("/api/interview/export", {
        company: document.getElementById("iv-company").value.trim() || "Company",
        role: document.getElementById("iv-role").value.trim() || "Role",
        lang: document.getElementById("iv-lang").value,
        mode: document.getElementById("iv-mode").value,
        history: state.interview.history,
      });
      const blob = new Blob([res.markdown || ""], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = el("a", { href: url, download: res.filename || "interview_transcript.md" });
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast(`Transcript salvo em dashboard/interviews/${res.filename}`, { ok: true });
    } catch (err) {
      toast(err.message);
    } finally {
      if (btn) btn.disabled = state.interview.history.length === 0;
    }
  }

  function fmtSec(s) {
    const m = String(Math.floor(s / 60)).padStart(2, "0");
    const r = String(s % 60).padStart(2, "0");
    return `${m}:${r}`;
  }

  async function toggleVoiceRecording() {
    const micBtn = document.getElementById("btn-iv-mic");
    const micLbl = document.getElementById("iv-mic-label");

    if (state.interview.recording && state.interview.recorder) {
      try {
        if (state.interview.recorder.state !== "inactive") state.interview.recorder.stop();
      } catch (_) {}
      return;
    }
    if (state.interview.starting) return;

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      toast("Microfone indisponível neste navegador.");
      return;
    }

    state.interview.starting = true;
    state.interview.cancelled = false;
    let stream = null;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const preferredMime = pickAudioMimeType();
      const recOpts = preferredMime
        ? { mimeType: preferredMime, audioBitsPerSecond: 32000 }
        : { audioBitsPerSecond: 32000 };
      let rec;
      try {
        rec = new MediaRecorder(stream, recOpts);
      } catch (_) {
        rec = new MediaRecorder(stream);
      }
      const actualMime = rec.mimeType || preferredMime || "audio/webm";

      state.interview.chunks = [];
      state.interview.stream = stream;
      state.interview.recorder = rec;
      state.interview.recording = true;
      state.interview.recSec = 0;
      micBtn.classList.add("recording");
      micLbl.textContent = "00:00 • Parar";
      state.interview.recTimer = window.setInterval(() => {
        state.interview.recSec += 1;
        const warn = state.interview.recSec >= 120;
        micBtn.classList.toggle("recording-warn", warn);
        micLbl.textContent = warn
          ? `${fmtSec(state.interview.recSec)} • Concluir`
          : `${fmtSec(state.interview.recSec)} • Parar`;
      }, 1000);

      rec.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) state.interview.chunks.push(e.data);
      };

      rec.onerror = () => {
        if (state.interview.recTimer) {
          window.clearInterval(state.interview.recTimer);
          state.interview.recTimer = null;
        }
        state.interview.recording = false;
        state.interview.recorder = null;
        state.interview.stream = null;
        micBtn.classList.remove("recording", "recording-warn");
        micLbl.textContent = "Gravar Voz";
        try {
          stream.getTracks().forEach((t) => t.stop());
        } catch (_) {}
        toast("Erro ao gravar áudio no navegador.");
      };

      rec.onstop = () => {
        if (state.interview.recTimer) {
          window.clearInterval(state.interview.recTimer);
          state.interview.recTimer = null;
        }
        const durStr = fmtSec(state.interview.recSec);
        const wasCancelled = state.interview.cancelled;
        state.interview.cancelled = false;
        state.interview.recording = false;
        state.interview.recorder = null;
        state.interview.stream = null;
        micBtn.classList.remove("recording", "recording-warn");
        micLbl.textContent = "Gravar Voz";
        try {
          stream.getTracks().forEach((t) => t.stop());
        } catch (_) {}
        if (wasCancelled) return;

        const finalMime = rec.mimeType || actualMime || "audio/webm";
        const blob = new Blob(state.interview.chunks, { type: finalMime });
        if (!blob || blob.size < 200) {
          toast("Áudio muito curto ou vazio. Fale por pelo menos 2 segundos.");
          return;
        }
        const reader = new FileReader();
        reader.onloadend = () => {
          const dataUrl = String(reader.result || "");
          const b64 = dataUrl.includes(",") ? dataUrl.split(",")[1] : "";
          if (b64) {
            runInterviewTurn("reply", "", { data: b64, mime: finalMime.split(";")[0], duration: durStr });
          } else {
            toast("Não foi possível ler o áudio gravado.");
          }
        };
        reader.onerror = () => {
          toast("Não foi possível ler o áudio gravado.");
        };
        reader.readAsDataURL(blob);
      };

      rec.start(1000);
    } catch (_) {
      if (stream) {
        try {
          stream.getTracks().forEach((t) => t.stop());
        } catch (_) {}
      }
      state.interview.recording = false;
      state.interview.recorder = null;
      state.interview.stream = null;
      micBtn.classList.remove("recording", "recording-warn");
      micLbl.textContent = "Gravar Voz";
      toast("Permissão de microfone negada ou formato de áudio não suportado.");
    } finally {
      state.interview.starting = false;
    }
  }

  /* REFERRALS CRM + PRE-CALL BRIEFING + OFFER CALCULATOR */
  const CONTACT_STATUSES = ["Mapear", "Convite Enviado", "Conversando", "Referral Feito", "Aguardando"];

  function renderContacts() {
    const grid = document.getElementById("contacts-grid");
    if (!grid) return;
    grid.replaceChildren();
    const list = state.contacts.filter((c) => state.contactTypeFilter === "all" || c.type === state.contactTypeFilter);
    if (!list.length) {
      grid.appendChild(el("div", { className: "empty", textContent: "Nenhum contato neste filtro." }));
      return;
    }
    for (const c of list) {
      const sel = el("select", {
        className: "status-mini",
        "aria-label": "Status do contato",
        onChange: async (e) => {
          const selectEl = e.currentTarget;
          const prevStatus = c.status;
          selectEl.disabled = true;
          try {
            const res = await apiPost("/api/contacts/upsert", { ...c, status: selectEl.value });
            state.contacts = res.items || state.contacts;
            renderMetrics();
            renderContacts();
            toast(`${c.name} -> ${selectEl.value}`, { ok: true });
          } catch (err) {
            selectEl.value = prevStatus;
            toast(err.message);
          } finally {
            selectEl.disabled = false;
          }
        },
      });
      for (const st of CONTACT_STATUSES) {
        const opt = el("option", { value: st, textContent: st });
        if (st === c.status) opt.selected = true;
        sel.appendChild(opt);
      }
      const href = safeHref(c.url);
      grid.appendChild(
        el("article", { className: "script-card" }, [
          el("div", { className: "card-head" }, [
            el("div", {}, [
              el("h2", { textContent: c.name }),
              el("span", { className: "card-sub", textContent: `${c.company} • ${c.role || c.type}` }),
            ]),
            sel,
          ]),
          el("div", { className: "k-meta" }, [
            el("span", { className: "pill-tag pill-amber", textContent: c.type }),
            c.next_followup ? el("span", { className: "pill-tag", textContent: `Follow-up: ${c.next_followup}` }) : null,
          ]),
          c.notes ? el("div", { className: "k-notes", textContent: c.notes }) : null,
          el("div", { className: "k-foot" }, [
            href
              ? el("a", { className: "btn btn-glass btn-xs", href, target: "_blank", rel: "noopener noreferrer", textContent: "LinkedIn" })
              : el("span", { className: "card-sub", textContent: "Sem link" }),
            el("div", { className: "row-actions" }, [
              el("button", { type: "button", className: "btn btn-glass btn-xs", textContent: "Editar", onClick: () => openContactModal(c) }),
              el("button", {
                type: "button",
                className: "btn btn-glass btn-xs",
                textContent: "Remover",
                onClick: async (e) => {
                  const btn = e.currentTarget;
                  btn.disabled = true;
                  try {
                    const res = await apiPost("/api/contacts/delete", { id: c.id });
                    state.contacts = res.items || [];
                    renderMetrics();
                    renderContacts();
                    toast("Contato removido.");
                  } catch (err) {
                    toast(err.message);
                  } finally {
                    btn.disabled = false;
                  }
                },
              }),
            ]),
          ]),
        ])
      );
    }
  }

  function openContactModal(c = null) {
    document.getElementById("c-id").value = c ? c.id || "" : "";
    document.getElementById("c-name").value = c ? c.name || "" : "";
    document.getElementById("c-company").value = c ? c.company || "" : "";
    document.getElementById("c-type").value = c ? c.type || "go/refer" : "go/refer";
    document.getElementById("c-status").value = c ? c.status || "Mapear" : "Mapear";
    document.getElementById("c-role").value = c ? c.role || "" : "";
    document.getElementById("c-url").value = c ? c.url || "" : "";
    document.getElementById("c-followup").value = c ? c.next_followup || "" : "";
    document.getElementById("c-notes").value = c ? c.notes || "" : "";
    document.getElementById("modal-contact").classList.remove("hidden");
  }

  function fmtBRL(n) {
    return "R$ " + Math.round(n).toLocaleString("pt-BR");
  }

  function safeNum(id, fallback = 0, min = 0, max = Infinity) {
    const node = document.getElementById(id);
    const raw = node ? String(node.value).trim() : "";
    if (raw === "") return fallback;
    const n = Number(raw);
    if (!Number.isFinite(n)) return fallback;
    return Math.min(max, Math.max(min, n));
  }

  function computeOfferComparison() {
    const base = safeNum("clt-base", 0, 0);
    const bonusPct = safeNum("clt-bonus", 0, 0, 500) / 100;
    const ben = safeNum("clt-ben", 0, 0);
    const rsu = safeNum("clt-rsu", 0, 0);

    // Progressive BR CLT net (INSS cap ~951.63 + progressive IRRF table)
    const inss = Math.min(951.63, base * 0.14);
    const irBase = Math.max(0, base - inss);
    let irrf = 0;
    if (irBase > 4664.68) irrf = irBase * 0.275 - 896.0;
    else if (irBase > 3751.05) irrf = irBase * 0.225 - 662.77;
    else if (irBase > 2826.65) irrf = irBase * 0.15 - 381.44;
    else if (irBase > 2259.2) irrf = irBase * 0.075 - 169.44;
    irrf = Math.max(0, irrf);
    const netSalaryOnly = Math.max(0, base - inss - irrf);
    const cltNetMonthly = netSalaryOnly + ben;
    const cltNetAnnualTc = netSalaryOnly * 13.33 + base * 12 * 0.08 + base * 12 * bonusPct * 0.725 + ben * 12 + rsu * 0.725;

    const usd = safeNum("pj-usd", 0, 0);
    const fx = safeNum("pj-fx", 5.75, 0.01, 100);
    const tax = safeNum("pj-tax", 8, 0, 95) / 100;
    const pjBonusUsd = safeNum("pj-bonus", 0, 0);

    const pjGrossMonth = usd * fx;
    const pjNetMonthly = pjGrossMonth * (1 - tax);
    const pjAnnualTc = (pjGrossMonth * 12 + pjBonusUsd * fx) * (1 - tax);

    document.getElementById("out-clt-net").textContent = fmtBRL(cltNetMonthly) + "/mês";
    document.getElementById("out-clt-tc").textContent = fmtBRL(cltNetAnnualTc) + "/ano líq.";
    document.getElementById("out-pj-net").textContent = fmtBRL(pjNetMonthly) + "/mês";
    document.getElementById("out-pj-tc").textContent = fmtBRL(pjAnnualTc) + "/ano líq.";

    const verdict = document.getElementById("offer-verdict");
    if (cltNetAnnualTc <= 0 && pjAnnualTc <= 0) {
      verdict.textContent = "Informe os valores da oferta CLT e/ou Remote USD (PJ) acima para comparar líquido mensal e pacote anual.";
      return;
    }

    const diffNet = pjNetMonthly - cltNetMonthly;
    const diffYear = pjAnnualTc - cltNetAnnualTc;
    const netSign = diffNet >= 0 ? `+${fmtBRL(diffNet)}` : `-${fmtBRL(Math.abs(diffNet))}`;
    if (diffYear >= 0) {
      verdict.textContent = `Remote USD/PJ vence no pacote anual líquido por +${fmtBRL(diffYear)}/ano (${netSign}/mês líquido vs CLT com 13º, férias e FGTS). Piso de contraproposta CLT equivalente: ${fmtBRL(pjNetMonthly * 1.38)}/mês bruto.`;
    } else {
      const cltDiffNet = cltNetMonthly - pjNetMonthly;
      const cltNetLabel = cltDiffNet >= 0 ? `+${fmtBRL(cltDiffNet)}/mês líquido a mais no CLT` : `PJ paga +${fmtBRL(Math.abs(cltDiffNet))}/mês no caixa, mas CLT supera no ano`;
      verdict.textContent = `CLT Brasil vence no pacote anual líquido por +${fmtBRL(Math.abs(diffYear))}/ano (${cltNetLabel}, somando 13º, férias, FGTS, benefícios e RSU).`;
    }
  }

  /* PROFILE STUDIO + LANGUAGE LAB */
  const LANG_PROMPTS = {
    "en-US": [
      "Pitch your core experience and explain how you connect executive strategy with measurable delivery in 60 seconds.",
      "A Fortune 500 CFO asks why they should invest in an agentic AI PoC right now instead of waiting 12 months. How do you respond?",
      "Walk through a real operational bottleneck you automated using AI workflows and how you measured ROI for leadership.",
    ],
    "es-ES": [
      "Preséntate en 60 segundos explicando tu experiencia principal y tu mayor logro reciente con métricas concretas.",
      "Un CTO en México o Colombia está preocupado por la privacidad de datos y las alucinaciones en agentes de IA. ¿Cómo le respondes?",
      "Explica cómo traduces necesidades de negocio complejas en prototipos funcionales de IA sin prometer de más.",
    ],
    "pt-BR": [
      "Faça seu pitch executivo de 60 segundos destacando sua trajetória principal, entregas com métricas e por que você é o melhor fit para sua próxima vaga.",
      "Um diretor de TI questiona se sua experiência é mais estratégica ou técnica. Como você se posiciona com autoridade e transparência?",
    ],
  };

  function renderKpiBars(kpis) {
    const wrap = el("div", { className: "bar-chart mt-16" });
    for (const k of kpis || []) {
      const sc = Math.max(0, Math.min(100, Number(k.score) || 0));
      const cls = sc >= 85 ? "fill-green" : sc >= 70 ? "fill-amber" : "fill-red";
      const fill = el("div", { className: `bar-fill ${cls}` });
      fill.style.width = `${sc}%`;
      wrap.appendChild(
        el("div", { className: "bar-row" }, [
          el("span", { className: "bar-label", textContent: k.label || "KPI" }),
          el("div", { className: "bar-track" }, [fill]),
          el("span", { className: "bar-val", textContent: `${sc}` }),
        ])
      );
    }
    return wrap;
  }

  function renderProfileAudit(audit) {
    const out = document.getElementById("profile-output");
    const score = Number(audit.overall_score) || 0;
    const copyText = audit.optimized_copy || "";

    out.replaceChildren(
      el("div", { className: "drawer-score-hero" }, [
        buildScoreRing(score, 74, 5.5),
        el("div", {}, [
          el("span", { className: "modal-kicker", textContent: audit.status || "AUDITORIA" }),
          el("div", { className: "drawer-hero-title", textContent: audit.summary || "" }),
        ]),
      ]),
      el("div", { className: "mt-16" }, [
        el("div", { className: "drawer-section-title", textContent: "SCORECARD POR KPI (0-100)" }),
        renderKpiBars(audit.kpis),
      ]),
      el("div", { className: "mt-16" }, [
        el("div", { className: "drawer-section-title", textContent: "PONTOS FORTES" }),
        el("div", { className: "pill-cloud" }, (audit.strengths || []).map((s) => el("span", { className: "pill-tag pill-remote", textContent: s }))),
      ]),
      el("div", { className: "mt-16" }, [
        el("div", { className: "drawer-section-title", textContent: "O QUE MELHORAR AGORA" }),
        el("div", { className: "insights-list" }, (audit.improvements || []).map((i) => el("div", { className: "insight-item", textContent: i }))),
      ]),
      copyText
        ? el("div", { className: "mt-16" }, [
            el("div", { className: "card-head" }, [
              el("span", { className: "drawer-section-title", textContent: "VERSÃO OTIMIZADA PRONTA PRA COPIAR" }),
              el("button", {
                type: "button",
                className: "btn btn-glass btn-xs",
                textContent: "Copiar",
                onClick: async () => {
                  try {
                    await navigator.clipboard.writeText(copyText);
                    toast("Perfil otimizado copiado!", { ok: true });
                  } catch (_) {}
                },
              }),
            ]),
            el("pre", { className: "script-body", textContent: copyText }),
          ])
        : null
    );
  }

  function renderLanguageResult(res) {
    const out = document.getElementById("language-output");
    const score = Number(res.overall_score) || 0;
    out.replaceChildren(
      el("div", { className: "drawer-score-hero" }, [
        buildScoreRing(score, 74, 5.5),
        el("div", {}, [
          el("span", { className: "modal-kicker", textContent: `NÍVEL CEFR: ${res.cefr || "-"}` }),
          el("div", { className: "drawer-hero-title", textContent: res.interview_readiness || "Avaliação Concluída" }),
        ]),
      ]),
      el("div", { className: "mt-16" }, [
        el("div", { className: "drawer-section-title", textContent: "KPIs DE FLUÊNCIA (0-100)" }),
        renderKpiBars(res.kpis),
      ]),
      res.transcript
        ? el("div", { className: "mt-16" }, [
            el("div", { className: "drawer-section-title", textContent: "TRANSCRIÇÃO DA SUA FALA" }),
            el("pre", { className: "script-body", textContent: res.transcript }),
          ])
        : null,
      el("div", { className: "mt-16" }, [
        el("div", { className: "drawer-section-title", textContent: "UPGRADES CIRÚRGICOS (SOAR NATIVO / EXECUTIVO)" }),
        el("div", { className: "insights-list" }, (res.upgrades || []).map((u) => el("div", { className: "insight-item insight-blue", textContent: u }))),
      ])
    );
  }

  async function runLanguageEval(textInput = "", audioPayload = null) {
    const cleanText = String(textInput || "").trim();
    if (!audioPayload && cleanText.length < 15) {
      toast("Escreva pelo menos 15 caracteres ou grave sua voz acima.");
      return;
    }
    if (!audioPayload) cancelLangRecording();
    const out = document.getElementById("language-output");
    const micBtn = document.getElementById("btn-lg-mic");
    const evalBtn = document.getElementById("btn-lg-eval-text");
    if (micBtn) micBtn.disabled = true;
    if (evalBtn) evalBtn.disabled = true;
    out.replaceChildren(el("div", { className: "empty", textContent: "Avaliando pronúncia, vocabulário e fluência na Gemini..." }));
    try {
      const body = {
        lang: document.getElementById("lg-lang").value,
        topic: document.getElementById("lg-topic").textContent,
        text: cleanText,
      };
      if (audioPayload) {
        body.audio_b64 = audioPayload.data;
        body.audio_mime = audioPayload.mime;
      }
      const res = await apiPost("/api/language/eval", body);
      renderLanguageResult(res.result || {});
      toast("Laudo de fluência gerado!", { ok: true });
    } catch (err) {
      out.replaceChildren(el("div", { className: "empty", textContent: err.message }));
      toast(err.message);
    } finally {
      if (micBtn) micBtn.disabled = false;
      if (evalBtn) evalBtn.disabled = false;
    }
  }

  async function toggleLangRecording() {
    const btn = document.getElementById("btn-lg-mic");
    const lbl = document.getElementById("lg-mic-label");
    if (state.langTest.recording && state.langTest.recorder) {
      try {
        if (state.langTest.recorder.state !== "inactive") state.langTest.recorder.stop();
      } catch (_) {}
      return;
    }
    if (state.langTest.starting) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      toast("Microfone indisponível neste navegador.");
      return;
    }
    state.langTest.starting = true;
    state.langTest.cancelled = false;
    let stream = null;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const preferredMime = pickAudioMimeType();
      const recOpts = preferredMime
        ? { mimeType: preferredMime, audioBitsPerSecond: 32000 }
        : { audioBitsPerSecond: 32000 };
      let rec;
      try {
        rec = new MediaRecorder(stream, recOpts);
      } catch (_) {
        rec = new MediaRecorder(stream);
      }
      const actualMime = rec.mimeType || preferredMime || "audio/webm";

      state.langTest.chunks = [];
      state.langTest.stream = stream;
      state.langTest.recorder = rec;
      state.langTest.recording = true;
      state.langTest.sec = 0;
      btn.classList.add("recording");
      lbl.textContent = "00:00 • Parar & Avaliar";
      state.langTest.timer = window.setInterval(() => {
        state.langTest.sec += 1;
        lbl.textContent = `${fmtSec(state.langTest.sec)} • Parar & Avaliar`;
      }, 1000);
      rec.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) state.langTest.chunks.push(e.data);
      };
      rec.onerror = () => {
        if (state.langTest.timer) {
          window.clearInterval(state.langTest.timer);
          state.langTest.timer = null;
        }
        state.langTest.recording = false;
        state.langTest.recorder = null;
        state.langTest.stream = null;
        btn.classList.remove("recording");
        lbl.textContent = "Gravar Teste de Voz";
        try {
          stream.getTracks().forEach((t) => t.stop());
        } catch (_) {}
        toast("Erro ao gravar áudio no navegador.");
      };
      rec.onstop = () => {
        if (state.langTest.timer) {
          window.clearInterval(state.langTest.timer);
          state.langTest.timer = null;
        }
        const wasCancelled = state.langTest.cancelled;
        state.langTest.cancelled = false;
        state.langTest.recording = false;
        state.langTest.recorder = null;
        state.langTest.stream = null;
        btn.classList.remove("recording");
        lbl.textContent = "Gravar Teste de Voz";
        try {
          stream.getTracks().forEach((t) => t.stop());
        } catch (_) {}
        if (wasCancelled) return;

        const finalMime = rec.mimeType || actualMime || "audio/webm";
        const blob = new Blob(state.langTest.chunks, { type: finalMime });
        if (!blob || blob.size < 200) {
          toast("Áudio muito curto ou vazio.");
          return;
        }
        const reader = new FileReader();
        reader.onloadend = () => {
          const dataUrl = String(reader.result || "");
          const b64 = dataUrl.includes(",") ? dataUrl.split(",")[1] : "";
          if (b64) runLanguageEval("", { data: b64, mime: finalMime.split(";")[0] });
          else toast("Não foi possível ler o áudio.");
        };
        reader.onerror = () => {
          toast("Não foi possível ler o áudio.");
        };
        reader.readAsDataURL(blob);
      };
      rec.start(1000);
    } catch (_) {
      if (stream) {
        try {
          stream.getTracks().forEach((t) => t.stop());
        } catch (_) {}
      }
      state.langTest.recording = false;
      state.langTest.recorder = null;
      state.langTest.stream = null;
      btn.classList.remove("recording");
      lbl.textContent = "Gravar Teste de Voz";
      toast("Permissão de microfone negada ou formato de áudio não suportado.");
    } finally {
      state.langTest.starting = false;
    }
  }

  async function sendAdvisorMessage(msg) {
    const text = String(msg || "").trim();
    if (!text) return;
    const feed = document.getElementById("adv-chat-feed");
    const btn = document.getElementById("btn-adv-send");
    const inp = document.getElementById("adv-input");
    const promptBtns = document.querySelectorAll("[data-adv-prompt]");
    if (btn && btn.disabled) return;
    const myEpoch = state.advisorEpoch;
    if (feed.querySelector(".empty")) feed.replaceChildren();

    const userBubble = el("div", { className: "chat-msg candidate" }, [
      el("span", { className: "chat-role-label", textContent: candidateDisplayLabel() }),
      el("span", { textContent: text }),
    ]);
    feed.appendChild(userBubble);
    feed.scrollTop = feed.scrollHeight;

    btn.disabled = true;
    btn.textContent = "Pensando...";
    if (inp) inp.disabled = true;
    promptBtns.forEach((b) => { b.disabled = true; });

    try {
      const res = await apiPost("/api/advisor", {
        message: text,
        history: state.advisorHistory,
      });
      if (myEpoch !== state.advisorEpoch) return;
      const reply = res.reply || "";
      state.advisorHistory.push({ role: "user", text });
      state.advisorHistory.push({ role: "advisor", text: reply });
      feed.appendChild(
        el("div", { className: "chat-msg interviewer" }, [
          el("span", { className: "chat-role-label", textContent: "CAREER ADVISOR • PARTNER IA" }),
          renderFormattedMarkdown(reply),
        ])
      );
      feed.scrollTop = feed.scrollHeight;
    } catch (err) {
      if (myEpoch === state.advisorEpoch) {
        userBubble.remove();
        if (inp && !inp.value) inp.value = text;
        toast(err.message);
      }
    } finally {
      btn.disabled = false;
      btn.textContent = "Enviar";
      if (inp) inp.disabled = false;
      promptBtns.forEach((b) => { b.disabled = false; });
    }
  }

  function applyProfileBranding(prof) {
    if (!prof) return;
    const tag = (prof.brand_tag || "HEADHUNTER").toUpperCase();
    const bn = document.getElementById("brand-name");
    if (bn) bn.textContent = tag;
  }

  function openSetupSplash(prof) {
    const p = prof || state.profile || {};
    document.getElementById("su-name").value = p.name || "";
    document.getElementById("su-location").value = p.location || "";
    document.getElementById("su-headline").value = p.headline || "";
    document.getElementById("su-linkedin").value = p.linkedin_url || "";
    document.getElementById("su-roles").value = (p.target_roles || []).join(", ");
    document.getElementById("su-skills").value = (p.confirmed_skills || []).join(", ");
    document.getElementById("su-flags").value = (p.red_flags || []).join(", ");
    document.getElementById("su-salary").value = p.salary_target_brl || "";
    document.getElementById("su-summary").value = p.linkedin_summary || "";
    document.getElementById("su-key").value = "";
    document.getElementById("splash-backdrop").classList.remove("hidden");
  }

  function openTailorModal(company = "", role = "", track = "ai_se", extraSkills = "") {
    document.getElementById("t-company").value = company;
    document.getElementById("t-role").value = role;
    document.getElementById("t-track").value = track;
    const langSel = document.getElementById("t-lang");
    if (langSel) langSel.value = "en";
    document.getElementById("t-headline").value = "";
    document.getElementById("t-skills").value = extraSkills;
    const box = document.getElementById("tailor-result");
    box.replaceChildren();
    box.classList.add("hidden");
    document.getElementById("modal-tailor").classList.remove("hidden");
  }

  function openAppModal(item = null) {
    document.getElementById("a-id").value = item ? item.id || "" : "";
    document.getElementById("a-company").value = item ? item.company || "" : "";
    document.getElementById("a-title").value = item ? item.title || "" : "";
    document.getElementById("a-url").value = item ? item.url || "" : "";
    document.getElementById("a-location").value = item ? item.location || "" : "";
    document.getElementById("a-salary").value = item ? item.salary_anchor || "" : "";
    document.getElementById("a-cv").value = item ? item.cv || "AI_Strategist_SE" : "AI_Strategist_SE";
    document.getElementById("a-contact").value = item ? item.contact || "" : "";
    document.getElementById("a-status").value = item ? item.status || "Backlog" : "Backlog";
    document.getElementById("a-followup").value = item ? item.next_followup || "" : "";
    document.getElementById("a-notes").value = item ? item.notes || "" : "";
    document.getElementById("modal-app").classList.remove("hidden");
  }

  async function refreshAnalytics() {
    try {
      state.analytics = await apiGet("/api/analytics");
      renderAnalytics();
    } catch (_) {}
  }

  function applyTheme(theme) {
    const t = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", t);
    const lbl = document.getElementById("theme-label");
    if (lbl) lbl.textContent = t === "light" ? "Escuro" : "Claro";
    try {
      window.localStorage.setItem("hos_theme", t);
    } catch (_) {}
  }

  function initTheme() {
    let saved = "dark";
    try {
      saved = window.localStorage.getItem("hos_theme") || "dark";
    } catch (_) {}
    applyTheme(saved);
    const btn = document.getElementById("btn-theme-toggle");
    if (btn) {
      btn.addEventListener("click", () => {
        const cur = document.documentElement.getAttribute("data-theme") || "dark";
        applyTheme(cur === "light" ? "dark" : "light");
      });
    }
  }

  function bindEvents() {
    initTheme();
    window.addEventListener("beforeunload", () => {
      stopNeuralAudio();
      cancelInterviewRecording();
      cancelLangRecording();
    });

    // Sidebar nav
    document.querySelectorAll(".nav-item[data-view]").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.getAttribute("data-view")));
    });

    // Global Cmd+K / Ctrl+K + Esc
    document.getElementById("btn-open-cmd").addEventListener("click", openCmdPalette);
    document.getElementById("cmd-backdrop").addEventListener("click", (e) => {
      if (e.target === e.currentTarget) closeCmdPalette();
    });
    document.getElementById("cmd-input").addEventListener("input", (e) => renderCmdResults(e.target.value));
    document.getElementById("cmd-input").addEventListener("keydown", (e) => {
      const nodes = document.querySelectorAll("#cmd-results .cmd-item");
      if (!nodes.length) return;
      if (e.key === "ArrowDown") {
        e.preventDefault();
        state.cmdSelected = (state.cmdSelected + 1) % nodes.length;
        nodes.forEach((n, i) => n.classList.toggle("selected", i === state.cmdSelected));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        state.cmdSelected = (state.cmdSelected - 1 + nodes.length) % nodes.length;
        nodes.forEach((n, i) => n.classList.toggle("selected", i === state.cmdSelected));
      } else if (e.key === "Enter") {
        e.preventDefault();
        const item = state.cmdItems[state.cmdSelected];
        if (item) {
          closeCmdPalette();
          item.run();
        }
      }
    });

    document.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        openCmdPalette();
      } else if (e.key === "Escape") {
        hideScorePopover();
        closeCmdPalette();
        closeJobDrawer();
        ["modal-tailor", "modal-app", "modal-contact", "splash-backdrop"].forEach((id) => {
          const node = document.getElementById(id);
          if (node) node.classList.add("hidden");
        });
      }
    });

    ["modal-tailor", "modal-app", "modal-contact", "splash-backdrop"].forEach((id) => {
      const node = document.getElementById(id);
      if (node) {
        node.addEventListener("click", (e) => {
          if (e.target === e.currentTarget) node.classList.add("hidden");
        });
      }
    });

    // Drawer close
    document.getElementById("close-drawer").addEventListener("click", closeJobDrawer);
    document.getElementById("drawer-backdrop").addEventListener("click", closeJobDrawer);

    // Radar filters
    document.getElementById("radar-search").addEventListener("input", (e) => {
      state.filters.search = e.target.value;
      renderRadar();
    });
    document.querySelectorAll("#geo-pills .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.filters.geo = b.getAttribute("data-geo");
        if (state.filters.geo === "all") state.filters.tier = "all";
        document.querySelectorAll("#geo-pills .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        renderRadar();
      });
    });
    document.getElementById("filter-track").addEventListener("change", (e) => {
      state.filters.track = e.target.value;
      renderRadar();
    });
    document.getElementById("filter-source").addEventListener("change", (e) => {
      state.filters.source = e.target.value;
      renderRadar();
    });
    document.getElementById("filter-only-new").addEventListener("change", (e) => {
      state.filters.onlyNew = e.target.checked;
      renderRadar();
    });

    // Pipeline mode + filter
    document.querySelectorAll("#pipe-view-mode .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.pipeViewMode = b.getAttribute("data-mode");
        document.querySelectorAll("#pipe-view-mode .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        renderPipeline();
      });
    });
    document.querySelectorAll("#status-pills .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.filters.pipeStatus = b.getAttribute("data-status");
        document.querySelectorAll("#status-pills .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        renderPipeline();
      });
    });

    // JD Sniper (URL-first or manual JD)
    document.getElementById("btn-sniper-demo").addEventListener("click", () => {
      document.getElementById("s-url").value = "";
      document.getElementById("s-company").value = "Glean";
      document.getElementById("s-role").value = "Senior AI Solutions Engineer, LATAM";
      document.getElementById("s-jd").value = DEMO_JD;
    });
    document.getElementById("form-sniper").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("btn-sniper-run");
      btn.disabled = true;
      btn.textContent = "Analisando...";
      try {
        const res = await apiPost("/api/sniper", {
          url: document.getElementById("s-url").value,
          company: document.getElementById("s-company").value,
          role: document.getElementById("s-role").value,
          jd: document.getElementById("s-jd").value,
        });
        renderSniperResult(res);
        if (res.fetched_from_url) {
          toast("JD puxada diretamente do link com sucesso!", { ok: true });
        }
      } catch (err) {
        toast(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "Puxar & Analisar Fit";
      }
    });

    // Forecast sliders
    document.getElementById("sim-apps").addEventListener("input", updateForecast);
    document.getElementById("sim-ref").addEventListener("input", updateForecast);

    // Interview Simulator events
    document.getElementById("iv-job-picker").addEventListener("change", (e) => {
      if (!e.target.value) return;
      try {
        const j = JSON.parse(e.target.value);
        document.getElementById("iv-company").value = j.company || "";
        document.getElementById("iv-role").value = j.title || "";
        document.getElementById("iv-cv").value = j.cv || "AI_Strategist_SE";
      } catch (_) {}
    });
    document.getElementById("btn-iv-start").addEventListener("click", () => runInterviewTurn("start"));
    document.getElementById("btn-iv-scorecard").addEventListener("click", () => runInterviewTurn("scorecard"));
    document.getElementById("btn-iv-export").addEventListener("click", exportInterviewTranscript);
    document.getElementById("btn-iv-stop-tts").addEventListener("click", stopNeuralAudio);
    document.getElementById("btn-iv-mic").addEventListener("click", toggleVoiceRecording);
    document.getElementById("form-iv-reply").addEventListener("submit", (e) => {
      e.preventDefault();
      const inp = document.getElementById("iv-input");
      const text = inp.value.trim();
      if (!text) return;
      inp.value = "";
      runInterviewTurn("reply", text);
    });

    // Reports selector
    document.getElementById("report-selector").addEventListener("change", (e) => loadReportContent(e.target.value));

    // Run Radar
    document.getElementById("btn-run-radar").addEventListener("click", async () => {
      const btn = document.getElementById("btn-run-radar");
      const label = document.getElementById("btn-run-radar-label");
      const spin = document.getElementById("scan-spinner");
      btn.disabled = true;
      label.textContent = "Varrendo ATS...";
      spin.classList.add("spin");
      try {
        const res = await apiPost("/api/radar/run", {}, 120000);
        if (res.radar) {
          state.radar = res.radar;
          await refreshAnalytics();
          renderMetrics();
          renderRadar();
          populateInterviewPicker();
          const stats = res.radar?.stats || {};
          const totalCount = stats.total ?? (res.radar.jobs || []).length;
          const newCount = stats.new ?? (res.radar.jobs || []).filter((j) => j.is_new).length;
          toast(`Varredura concluída: ${totalCount} vagas (${newCount} novas).`, { ok: true });
        }
      } catch (err) {
        toast(err.message);
      } finally {
        btn.disabled = false;
        label.textContent = "Rodar Varredura";
        spin.classList.remove("spin");
      }
    });

    // Referrals CRM events
    document.querySelectorAll("#contact-type-pills .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.contactTypeFilter = b.getAttribute("data-ctype");
        document.querySelectorAll("#contact-type-pills .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        renderContacts();
      });
    });
    document.getElementById("btn-new-contact").addEventListener("click", () => openContactModal());
    document.getElementById("close-contact").addEventListener("click", () =>
      document.getElementById("modal-contact").classList.add("hidden")
    );
    document.getElementById("cancel-contact").addEventListener("click", () =>
      document.getElementById("modal-contact").classList.add("hidden")
    );
    document.getElementById("form-contact").addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = e.currentTarget.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      try {
        const res = await apiPost("/api/contacts/upsert", {
          id: document.getElementById("c-id").value,
          name: document.getElementById("c-name").value,
          company: document.getElementById("c-company").value,
          type: document.getElementById("c-type").value,
          status: document.getElementById("c-status").value,
          role: document.getElementById("c-role").value,
          url: document.getElementById("c-url").value,
          next_followup: document.getElementById("c-followup").value,
          notes: document.getElementById("c-notes").value,
        });
        state.contacts = res.items || state.contacts;
        renderMetrics();
        renderContacts();
        document.getElementById("modal-contact").classList.add("hidden");
        toast("Contato salvo no Referrals CRM!", { ok: true });
      } catch (err) {
        toast(err.message);
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });

    // Pre-Call Briefing
    document.getElementById("form-briefing").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("btn-br-run");
      const out = document.getElementById("briefing-output");
      btn.disabled = true;
      btn.textContent = "Gerando dossiê...";
      out.replaceChildren(el("div", { className: "empty", textContent: "Gemini montando seu briefing executivo..." }));
      try {
        const res = await apiPost("/api/briefing", {
          company: document.getElementById("br-company").value,
          role: document.getElementById("br-role").value,
        });
        out.replaceChildren(renderFormattedMarkdown(res.briefing || ""));
      } catch (err) {
        out.replaceChildren(el("div", { className: "empty", textContent: err.message }));
        toast(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "Gerar Dossiê Pré-Call";
      }
    });

    // Offer Calculator
    ["clt-base", "clt-bonus", "clt-ben", "clt-rsu", "pj-usd", "pj-fx", "pj-tax", "pj-bonus"].forEach((id) => {
      document.getElementById(id).addEventListener("input", computeOfferComparison);
    });
    document.getElementById("btn-copy-counter").addEventListener("click", async () => {
      const script = "Thank you so much for the offer - I'm genuinely excited about the team and scope. Based on my track record of delivering high-impact outcomes and competing opportunities I'm evaluating, would there be flexibility to bring the total package closer to [Target Comp] (via base or sign-on/equity)? If we can align there, I'm ready to sign immediately.";
      try {
        await navigator.clipboard.writeText(script);
        toast("Roteiro de contraproposta executiva copiado!", { ok: true });
      } catch (_) {}
    });

    // Profile Studio events
    document.getElementById("btn-pf-load").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await apiGet("/api/profile/current");
        document.getElementById("pf-text").value = res.text || "";
        toast("Seu LinkedIn atual foi carregado!", { ok: true });
      } catch (err) {
        toast(err.message);
      } finally {
        btn.disabled = false;
      }
    });
    document.getElementById("form-profile").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("btn-pf-run");
      const out = document.getElementById("profile-output");
      btn.disabled = true;
      btn.textContent = "Auditando...";
      out.replaceChildren(el("div", { className: "empty", textContent: "Auditando perfil em 6 KPIs executivos..." }));
      try {
        const res = await apiPost("/api/profile/audit", {
          platform: document.getElementById("pf-platform").value,
          target_role: document.getElementById("pf-role").value,
          text: document.getElementById("pf-text").value,
        });
        renderProfileAudit(res.audit || {});
        toast("Auditoria de perfil concluída!", { ok: true });
      } catch (err) {
        out.replaceChildren(el("div", { className: "empty", textContent: err.message }));
        toast(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "Auditar & Otimizar (0-100)";
      }
    });

    // Language Lab events
    document.getElementById("lg-lang").addEventListener("change", () => {
      const list = LANG_PROMPTS[document.getElementById("lg-lang").value] || LANG_PROMPTS["en-US"];
      document.getElementById("lg-topic").textContent = list[0];
    });
    document.getElementById("btn-lg-prompt").addEventListener("click", () => {
      const list = LANG_PROMPTS[document.getElementById("lg-lang").value] || LANG_PROMPTS["en-US"];
      const topicEl = document.getElementById("lg-topic");
      const curIdx = list.indexOf(topicEl.textContent);
      const nextIdx = curIdx >= 0 ? (curIdx + 1) % list.length : 0;
      topicEl.textContent = list[nextIdx];
    });
    document.getElementById("btn-lg-mic").addEventListener("click", toggleLangRecording);
    document.getElementById("btn-lg-eval-text").addEventListener("click", () => {
      runLanguageEval(document.getElementById("lg-text").value.trim(), null);
    });

    // Career Advisor events
    document.querySelectorAll("[data-adv-prompt]").forEach((btn) => {
      btn.addEventListener("click", () => sendAdvisorMessage(btn.getAttribute("data-adv-prompt")));
    });
    document.getElementById("btn-adv-clear").addEventListener("click", () => {
      state.advisorEpoch += 1;
      state.advisorHistory = [];
      document.getElementById("adv-chat-feed").replaceChildren(
        el("div", { className: "empty", textContent: "Chat limpo. Mande sua próxima dúvida estratégica." })
      );
    });
    document.getElementById("form-adv").addEventListener("submit", (e) => {
      e.preventDefault();
      const inp = document.getElementById("adv-input");
      const val = inp.value.trim();
      if (!val) return;
      inp.value = "";
      sendAdvisorMessage(val);
    });

    // Onboarding Splash Screen events
    document.getElementById("btn-open-setup").addEventListener("click", () => openSetupSplash(state.profile));
    document.getElementById("close-splash").addEventListener("click", () =>
      document.getElementById("splash-backdrop").classList.add("hidden")
    );
    document.getElementById("btn-splash-skip").addEventListener("click", () =>
      document.getElementById("splash-backdrop").classList.add("hidden")
    );
    document.getElementById("form-setup").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("btn-splash-save");
      btn.disabled = true;
      btn.textContent = "Salvando & Ativando...";
      try {
        const res = await apiPost("/api/setup", {
          name: document.getElementById("su-name").value,
          location: document.getElementById("su-location").value,
          headline: document.getElementById("su-headline").value,
          linkedin_url: document.getElementById("su-linkedin").value,
          target_roles: document.getElementById("su-roles").value,
          confirmed_skills: document.getElementById("su-skills").value,
          red_flags: document.getElementById("su-flags").value,
          salary_target_brl: document.getElementById("su-salary").value,
          linkedin_summary: document.getElementById("su-summary").value,
          gemini_api_key: document.getElementById("su-key").value,
        });
        state.profile = res.profile;
        applyProfileBranding(res.profile);
        document.getElementById("splash-backdrop").classList.add("hidden");
        toast("Perfil salvo! Disparando seu 1º Radar personalizado...", { ok: true });
        document.getElementById("btn-run-radar").click();
      } catch (err) {
        toast(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "Ativar Meu Headhunter OS";
      }
    });

    // Modals
    document.getElementById("btn-open-tailor").addEventListener("click", () => openTailorModal());
    document.getElementById("btn-tailor-from-tab").addEventListener("click", () => openTailorModal());
    document.getElementById("close-tailor").addEventListener("click", () =>
      document.getElementById("modal-tailor").classList.add("hidden")
    );
    document.getElementById("cancel-tailor").addEventListener("click", () =>
      document.getElementById("modal-tailor").classList.add("hidden")
    );

    document.getElementById("form-tailor").addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = document.getElementById("submit-tailor");
      submitBtn.disabled = true;
      submitBtn.textContent = "Gerando PDF...";
      try {
        const res = await apiPost("/api/tailor", {
          company: document.getElementById("t-company").value,
          role: document.getElementById("t-role").value,
          track: document.getElementById("t-track").value,
          lang: document.getElementById("t-lang") ? document.getElementById("t-lang").value : "en",
          headline: document.getElementById("t-headline").value,
          extra_skills: document.getElementById("t-skills").value,
        });
        if (res.resumes) {
          state.resumes = res.resumes;
          renderMetrics();
          renderResumes();
        }
        const box = document.getElementById("tailor-result");
        const tailorChildren = [el("span", { textContent: res.check || "PDF gerado com sucesso" })];
        if (res.pdf_name) {
          tailorChildren.push(
            el("a", {
              className: "btn btn-glass btn-xs",
              href: `/api/pdf?scope=tailored&name=${encodeURIComponent(res.pdf_name)}`,
              target: "_blank",
              rel: "noopener noreferrer",
              textContent: "Abrir PDF",
            })
          );
        }
        box.replaceChildren(...tailorChildren);
        box.classList.remove("hidden");
        toast("CV sob medida gerado!", { ok: true });
      } catch (err) {
        toast(err.message);
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Gerar PDF 2 Páginas";
      }
    });

    document.getElementById("btn-new-app-top").addEventListener("click", () => openAppModal());
    document.getElementById("close-app").addEventListener("click", () =>
      document.getElementById("modal-app").classList.add("hidden")
    );
    document.getElementById("cancel-app").addEventListener("click", () =>
      document.getElementById("modal-app").classList.add("hidden")
    );
    document.getElementById("form-app").addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = e.currentTarget.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      try {
        const res = await apiPost("/api/pipeline/upsert", {
          id: document.getElementById("a-id").value,
          company: document.getElementById("a-company").value,
          title: document.getElementById("a-title").value,
          url: document.getElementById("a-url").value,
          location: document.getElementById("a-location").value,
          salary_anchor: document.getElementById("a-salary").value,
          cv: document.getElementById("a-cv").value,
          contact: document.getElementById("a-contact").value,
          status: document.getElementById("a-status").value,
          next_followup: document.getElementById("a-followup").value,
          notes: document.getElementById("a-notes").value,
        });
        state.pipeline = res.items || state.pipeline;
        await refreshAnalytics();
        renderMetrics();
        renderRadar();
        renderPipeline();
        populateInterviewPicker();
        document.getElementById("modal-app").classList.add("hidden");
        toast("Candidatura salva no Pipeline.", { ok: true });
      } catch (err) {
        toast(err.message);
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });
  }

  async function init() {
    bindEvents();
    renderOutbound();
    try {
      const [setup, radar, pipe, contacts, resumes, analytics] = await Promise.all([
        apiGet("/api/setup"),
        apiGet("/api/radar"),
        apiGet("/api/pipeline"),
        apiGet("/api/contacts"),
        apiGet("/api/resumes"),
        apiGet("/api/analytics"),
      ]);
      state.profile = setup.profile || {};
      applyProfileBranding(state.profile);
      state.radar = radar;
      state.pipeline = pipe.items || [];
      state.contacts = contacts.items || [];
      state.resumes = resumes;
      state.analytics = analytics;
      renderMetrics();
      renderRadar();
      renderPipeline();
      renderContacts();
      renderResumes();
      renderAnalytics();
      populateInterviewPicker();
      computeOfferComparison();
      const urlView = new URLSearchParams(window.location.search).get("view");
      if (urlView && VIEW_TITLES[urlView]) switchView(urlView);
      if (!setup.configured) {
        openSetupSplash(state.profile);
      }
    } catch (_) {
      toast("Erro ao conectar ao servidor local.");
    }
  }

  init();
})();
