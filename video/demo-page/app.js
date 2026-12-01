// Demo engine. Every animation is a pure function of performance.now(), and every step
// is scheduled with setTimeout — so Playwright's virtual clock (page.clock) can step the
// page frame by frame with identical output on every run.
(function () {
  const G = window.Graph, C = G.C, D = window.SCENARIO_DATA;
  const $ = (id) => document.getElementById(id);
  const now = () => performance.now();
  const ease = (p) => 1 - Math.pow(1 - Math.min(Math.max(p, 0), 1), 3);

  const events = [];
  const emit = (kind) => events.push({ t: now(), kind });

  // ---------- generic time-based animations ----------
  const anims = [];
  function animate(dur, fn, delay = 0) {
    const a = { start: now() + delay, dur, fn };
    anims.push(a);
    fn(0);
  }

  // ---------- input + caret ----------
  const input = $("question"), caret = $("caret");
  const measure = document.createElement("canvas").getContext("2d");
  let lastKey = -1e9, focused = false;
  input.addEventListener("input", () => { lastKey = now(); emit("key"); });
  input.addEventListener("focus", () => { focused = true; input.classList.add("focused"); });
  function drawCaret(t) {
    if (!focused) { caret.style.opacity = 0; return; }
    measure.font = '500 12.5px "Inter"';
    const w = measure.measureText(input.value).width;
    caret.style.left = 12 + w + 1 + "px";
    const on = t - lastKey < 500 || Math.floor((t - lastKey) / 530) % 2 === 0;
    caret.style.opacity = on ? 1 : 0;
  }

  // ---------- chat ----------
  const messages = $("messages");
  function scrollChat() {
    const from = messages.scrollTop;
    animate(350, (p) => {
      const to = messages.scrollHeight - messages.clientHeight;
      messages.scrollTop = from + (to - from) * ease(p);
    });
  }
  function addMsg(cls, html, who) {
    const m = document.createElement("div");
    m.className = "msg " + cls;
    m.innerHTML = (who ? `<div class="msg-who">${who}</div>` : "") + `<div class="msg-text">${html}</div>`;
    m.style.opacity = 0;
    messages.appendChild(m);
    animate(300, (p) => {
      m.style.opacity = ease(p);
      m.style.transform = `translateY(${(1 - ease(p)) * 8}px)`;
    });
    scrollChat();
    return m;
  }
  function streamMsg(cls, text, who, dur, chipHtml) {
    const m = addMsg(cls, "", who);
    const tx = m.querySelector(".msg-text");
    // Reserve final height so the chat does not jump while streaming.
    tx.style.visibility = "hidden"; tx.textContent = text;
    const h = m.offsetHeight; m.style.minHeight = h + (chipHtml ? 26 : 0) + "px";
    tx.style.visibility = "visible"; tx.textContent = "";
    scrollChat();
    animate(dur, (p) => {
      tx.textContent = text.slice(0, Math.round(text.length * p));
      if (p >= 1 && chipHtml && !m.querySelector(".chip")) {
        const c = document.createElement("div");
        c.innerHTML = chipHtml; const chip = c.firstChild; chip.style.opacity = 0;
        m.appendChild(chip);
        animate(250, (q) => (chip.style.opacity = ease(q)));
      }
    });
    return m;
  }

  // ---------- trace ----------
  const trace = $("trace");
  function log(who, msg, cls = "") {
    // Fixed base + monotonic page time → identical timestamps on every recording.
    const ts = new Date(Date.UTC(2026, 11, 1, 10, 24, 3) + now()).toISOString().slice(11, 23);
    const line = document.createElement("div");
    line.className = "tl " + cls;
    line.innerHTML = `<span class="tl-ts">${ts}</span><span class="tl-who">${who}</span><span class="tl-msg">${msg}</span>`;
    line.style.opacity = 0;
    trace.appendChild(line);
    animate(220, (p) => (line.style.opacity = ease(p)));
    const from = trace.scrollTop;
    animate(260, (p) => {
      const to = trace.scrollHeight - trace.clientHeight;
      trace.scrollTop = from + (to - from) * ease(p);
    });
  }

  // ---------- gate ----------
  function gate(state) {
    const g = $("gate"), r = $("gate-result");
    g.className = "gate-step gate-main " + state;
    r.className = "gate-result mono " + (state === "checking" ? "" : state);
    r.textContent = { idle: "waiting", checking: "checking…", yes: "YES", no: "NO" }[state];
    if (state === "checking") {
      const t0 = now();
      animate(450, (p) => { g.style.boxShadow = `0 0 ${10 + 6 * Math.sin((now() - t0) / 90)}px rgba(34,211,238,.35)`; if (p >= 1) g.style.boxShadow = ""; });
    } else g.style.boxShadow = state === "yes" ? "0 0 12px rgba(34,197,94,.3)" : state === "no" ? "0 0 14px rgba(239,68,68,.4)" : "";
  }

  // ---------- side panel ----------
  function barTo(el, frac, color, dur = 600) {
    const from = parseFloat(el.style.width) || 0;
    el.style.background = color;
    animate(dur, (p) => (el.style.width = from + (frac * 100 - from) * ease(p) + "%"));
  }
  function setSentiment(s) {
    $("sent-label").textContent = s.label;
    $("sent-score").textContent = s.score.toFixed(2);
    barTo($("sent-bar"), s.score, C.cyan);
  }
  function setConfidence(v) {
    const color = v >= 0.75 ? C.green : C.amber;
    const el = $("conf-value");
    el.style.color = color;
    animate(600, (p) => (el.textContent = (v * ease(p)).toFixed(2)));
    barTo($("conf-bar"), v, color);
  }
  function resetPanel() {
    $("sent-label").textContent = "—"; $("sent-score").textContent = "";
    $("sent-bar").style.width = "0%"; $("conf-bar").style.width = "0%";
    $("conf-value").textContent = "—"; $("conf-value").style.color = "";
    guard("idle"); $("guard-ground").textContent = "—"; $("guard-ground").style.color = "";
    route("—", C.muted);
  }
  function guard(state) {
    const s = $("guard-status");
    s.className = "status " + state;
    s.textContent = { idle: "idle", checking: "checking…", passed: "PASSED", skipped: "NOT INVOKED" }[state];
  }
  function route(text, color) { const r = $("route"); r.textContent = text; r.style.color = color; }

  // ---------- scenario runner ----------
  function schedule(steps) {
    return new Promise((resolve) => {
      let last = 0;
      for (const [t, fn] of steps) { setTimeout(fn, t); last = Math.max(last, t); }
      setTimeout(resolve, last + 1);
    });
  }
  function submitQuestion() {
    const q = input.value.trim();
    input.value = ""; lastKey = now();
    const b = $("send"); b.classList.add("pressed"); setTimeout(() => b.classList.remove("pressed"), 160);
    addMsg("msg-user", escapeHtml(q));
    emit("submit");
    return q;
  }
  const escapeHtml = (s) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

  // Common happy path through the graph up to the router.
  function graphSteps(d, o) {
    // o: timing offsets
    return [
      [0, () => { G.resetRun(now()); resetPanel(); gate("checking"); log("api", "POST /ask"); }],
      [o.gate, () => { gate("yes"); emit("gate_yes"); log("domain_gate", "converse() → YES · in-domain", "ok"); }],
      [o.sup, () => { G.setNode("supervisor", "active", now()); G.flow("sup-kb", now(), 450); G.flow("sup-sent", now(), 450); emit("node"); log("supervisor", "fan-out → kb ∥ sentiment"); }],
      [o.par, () => {
        G.setNode("supervisor", "done", now()); G.setNode("kb", "active", now()); G.setNode("sentiment", "active", now()); emit("node");
        log("kb", "bedrock-agent-runtime.retrieve()"); log("sentiment", "comprehend.detect_sentiment()");
      }],
      [o.sent, () => { setSentiment(d.sentiment); G.setNode("sentiment", "done", now()); G.flow("sent-join", now(), 400); log("sentiment", `→ ${d.sentiment.label} (${d.sentiment.score.toFixed(2)})`, "ok"); }],
      [o.kb, () => {
        setConfidence(d.confidence); G.setNode("kb", "done", now(), d.confidence >= 0.75 ? C.cyan : C.amber); G.flow("kb-join", now(), 400);
        log("kb", d.kbHit, d.confidence >= 0.75 ? "ok" : "warn");
      }],
      [o.join, () => { G.setNode("join", "active", now()); emit("node"); log("join_results", "both branches complete"); }],
    ];
  }

  const SCENARIOS = {
    grounded() {
      const d = D.grounded;
      submitQuestion();
      return schedule([
        ...graphSteps(d, { gate: 450, sup: 700, par: 1200, sent: 2000, kb: 2200, join: 2600 }),
        [3000, () => {
          G.setNode("join", "done", now()); G.flow("join-router", now(), 250); G.router("0.91 ≥ 0.75", C.green, now());
          G.flow("router-gen", now(), 450, C.green); route("→ Generator (LLM)", C.green); emit("route");
          log("router", "confidence 0.91 ≥ 0.75 → generator", "ok");
        }],
        [3400, () => { G.setNode("generator", "active", now()); guard("checking"); emit("node"); log("generator", "converse() + guardrailConfig v4"); }],
        [4100, () => {
          guard("passed"); $("guard-ground").textContent = "✓ grounded"; $("guard-ground").style.color = C.green; emit("pass");
          log("guardrail", "v4 · filters HIGH · grounding ✓ · PASSED", "ok");
        }],
        [4300, () => { streamMsg("msg-bot", d.answer, "Support agent", 1400, `<span class="chip chip-green">✓ ${d.chip}</span>`); emit("answer"); }],
        [5800, () => { G.setNode("generator", "done", now(), C.green); log("api", "200 · escalated=false", "ok"); }],
      ]);
    },

    out_of_domain() {
      const d = D.out_of_domain;
      submitQuestion();
      return schedule([
        [0, () => { gate("checking"); log("api", "POST /ask"); }],
        [500, () => {
          gate("no"); G.dim(now()); emit("gate_no"); log("domain_gate", "converse() → NO · off-topic", "err");
          const b = $("badge-not-invoked"); animate(300, (p) => (b.style.opacity = ease(p)));
        }],
        [900, () => { addMsg("msg-bot msg-reject", d.answer + `<div><span class="chip chip-red">rejected at domain gate</span></div>`, "Support agent"); emit("reject"); }],
        [1100, () => log("api", "200 · graph not invoked · no LLM call", "err")],
        [1400, () => {}],
      ]);
    },

    escalate() {
      const d = D.escalate;
      submitQuestion();
      return schedule([
        ...graphSteps({ ...d, kbHit: "no strong match · best score 0.31" }, { gate: 450, sup: 700, par: 1200, sent: 1900, kb: 2100, join: 2400 }),
        [2800, () => {
          G.setNode("join", "done", now()); G.flow("join-router", now(), 250); G.router("0.31 < 0.75", C.amber, now());
          G.flow("router-human", now(), 450, C.amber); G.setNode("generator", "skipped", now());
          guard("skipped"); route("→ Human review (A2I)", C.amber); emit("route_low");
          log("router", "confidence 0.31 < 0.75 → human", "warn");
          log("generator", "skipped · LLM never invoked", "warn");
        }],
        [3200, () => { G.setNode("human", "active", now(), C.violet); emit("escalate"); log("human", `a2i.start_human_loop(${d.loop})`, "vio"); }],
        [3600, () => { addMsg("msg-bot msg-escalate", d.answer + `<div><span class="chip chip-amber">⇢ A2I · ${d.loop}</span></div>`, "Support agent"); }],
        [4000, () => {}],
      ]);
    },

    review() {
      const d = D.review;
      return schedule([
        [0, () => {
          const c = $("chip-later"); animate(300, (p) => (c.style.opacity = ease(p)));
          emit("review"); log("a2i", "human loop completed · answer submitted", "vio");
        }],
        [300, () => addMsg("msg-review", escapeHtml(d.reviewer), "A2I reviewer · human answer")],
        [900, () => { G.flow("human-a2i", now(), 400, C.violet); G.lane("a2i", now()); emit("loop_step"); }],
        [1500, () => { G.flow("a2i-eb", now(), 400, C.violet); G.lane("eventbridge", now()); emit("loop_step"); log("eventbridge", "human loop completed → invoke lambda", "vio"); }],
        [2100, () => { G.flow("eb-lambda", now(), 400, C.violet); G.lane("lambda", now()); emit("loop_step"); log("lambda", "a2i_completion_handler → write Q&A", "vio"); }],
        [2700, () => { G.flow("lambda-kbw", now(), 400, C.violet); G.lane("kbwrite", now()); emit("loop_step"); log("s3", "put_object(new FAQ) → KB data source", "vio"); }],
        [3300, () => {
          G.flow("kbw-kb", now(), 500, C.violet);
          G.setNode("kb", "active", now(), C.violet);
        }],
        [3800, () => {
          G.setNode("kb", "done", now(), C.violet); G.reindexed(now()); emit("reindex");
          log("bedrock-agent", "start_ingestion_job() → KB re-indexed", "vio");
          const c = $("chip-later"); animate(400, (p) => (c.style.opacity = 1 - ease(p)));
        }],
        [4300, () => G.setNode("human", "done", now(), C.violet)],
      ]);
    },

    relearned() {
      const d = D.relearned;
      submitQuestion();
      return schedule([
        ...graphSteps({ ...d, kbHit: "match: human-reviewed FAQ · score 0.88" }, { gate: 350, sup: 550, par: 900, sent: 1400, kb: 1550, join: 1800 }),
        [2100, () => {
          G.setNode("join", "done", now()); G.flow("join-router", now(), 250); G.router("0.88 ≥ 0.75", C.green, now());
          G.flow("router-gen", now(), 400, C.green); route("→ Generator (LLM)", C.green); emit("route");
          log("router", "confidence 0.88 ≥ 0.75 → generator", "ok");
        }],
        [2350, () => { G.setNode("generator", "active", now()); guard("checking"); emit("node"); log("generator", "converse() + guardrailConfig v4"); }],
        [2800, () => { guard("passed"); $("guard-ground").textContent = "✓ grounded"; $("guard-ground").style.color = C.green; emit("pass"); log("guardrail", "v4 · grounding ✓ · PASSED", "ok"); }],
        [2950, () => { streamMsg("msg-bot", d.answer, "Support agent", 1100, `<span class="chip chip-violet">✦ ${d.chip}</span>`); emit("answer"); }],
        [3100, () => { const l = $("learn"); animate(400, (p) => { l.style.opacity = ease(p); l.style.transform = `translateY(${(1 - ease(p)) * 10}px)`; }); emit("learned"); }],
        [4200, () => { G.setNode("generator", "done", now(), C.green); log("api", "200 · answered automatically", "ok"); }],
      ]);
    },
  };

  // ---------- main loop ----------
  function frame() {
    const t = now();
    for (let i = anims.length - 1; i >= 0; i--) {
      const a = anims[i];
      const p = (t - a.start) / a.dur;
      if (p < 0) continue;
      a.fn(Math.min(p, 1));
      if (p >= 1) anims.splice(i, 1);
    }
    G.render(t);
    drawCaret(t);
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

  window.demo = {
    events,
    focus() { input.focus(); },
    runScenario(id) {
      if (!SCENARIOS[id]) throw new Error("unknown scenario " + id);
      return SCENARIOS[id]();
    },
    ready: document.fonts.ready.then(() => true),
  };
})();
