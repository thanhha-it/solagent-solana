const $ = (id) => document.getElementById(id);

function esc(s) {
  return String(s || "").replace(/[&<>"']/g, (m) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[m]));
}

function fmtUsd(n) {
  const v = Number(n || 0);
  if (v >= 1e9) return `$${(v / 1e9).toFixed(2)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(2)}M`;
  if (v >= 1e3) return `$${(v / 1e3).toFixed(1)}K`;
  if (v >= 1) return `$${v.toFixed(2)}`;
  if (v >= 0.0001) return `$${v.toFixed(5)}`;
  if (v > 0) return `$${v.toExponential(2)}`;
  return "$0.00";
}

// Tabs
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.tab;
    document.querySelectorAll(".tab-btn").forEach((b) => {
      const active = b.dataset.tab === target;
      b.classList.toggle("tab-active", active);
      b.classList.toggle("text-slate-300", !active);
    });
    ["mission", "watchdog", "tools"].forEach((t) => $(`tab-${t}`).classList.toggle("hidden", t !== target));
    if (target === "watchdog") loadWatchdog();
    if (target === "tools") loadTools();
  });
});

async function runMission(prompt) {
  const out = $("agentOutput");
  out.innerHTML = `<div class="panel rounded-2xl p-6 text-center text-sm text-emerald-300">🤖 SolAgent is planning tool calls across CoinGecko API, Solana RPC &amp; Jupiter...</div>`;
  try {
    const res = await fetch(`/api/agent/run?prompt=${encodeURIComponent(prompt)}`);
    const d = await res.json();
    if (!d.ok) throw new Error(d.error || "Mission failed");

    const traceHtml = (d.trace || []).map((t) => `
      <div class="rounded-xl bg-slate-950/70 border border-white/10 p-3 flex items-start justify-between gap-3 text-xs">
        <div class="space-y-1">
          <div class="flex items-center gap-2">
            <span class="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-bold">Step ${t.step}</span>
            <span class="font-bold text-white">${esc(t.phase)}</span>
            <code class="px-1.5 py-0.5 rounded bg-white/5 text-cyan-300">${esc(t.tool)}</code>
          </div>
          <div class="text-slate-300">${esc(t.summary)}</div>
        </div>
        <span class="text-[11px] text-slate-500 shrink-0">${t.elapsed_ms}ms</span>
      </div>
    `).join("");

    const candHtml = (d.candidates || []).length ? `
      <div class="panel rounded-2xl p-5 space-y-3">
        <h3 class="text-xs font-bold uppercase tracking-wider text-slate-400">Audited Candidates</h3>
        <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
          ${d.candidates.map((c) => {
            const badge = c.agent_status === "PASS"
              ? "bg-emerald-500/20 text-emerald-300 border-emerald-400/30"
              : c.agent_status === "WATCH"
                ? "bg-amber-500/20 text-amber-300 border-amber-400/30"
                : "bg-rose-500/20 text-rose-300 border-rose-400/30";
            return `
              <div class="rounded-xl bg-slate-950/70 border border-white/10 p-3.5 space-y-2 text-xs">
                <div class="flex items-center justify-between">
                  <span class="font-black text-sm">${esc(c.symbol)}</span>
                  ${c.agent_status ? `<span class="px-2 py-0.5 rounded-full border font-bold ${badge}">${esc(c.agent_status)}</span>` : ""}
                </div>
                <div class="text-slate-400">${esc(c.pair)}</div>
                <div class="flex justify-between"><span>Price</span><span class="font-bold">${fmtUsd(c.price_usd)}</span></div>
                <div class="flex justify-between"><span>Liquidity</span><span class="font-bold">${fmtUsd(c.liquidity_usd)}</span></div>
                ${c.mint_renounced !== undefined ? `<div class="flex justify-between"><span>Mint / Freeze Safe</span><span>${c.mint_renounced ? "✅" : "⚠️"} / ${c.freeze_renounced ? "✅" : "⚠️"}</span></div>` : ""}
                ${c.exit_ok !== undefined ? `<div class="flex justify-between"><span>Jupiter Exit</span><span>${c.exit_ok ? "✅ OK" : "⚠️"} (${c.roundtrip_loss_pct ?? "N/A"}%)</span></div>` : ""}
              </div>
            `;
          }).join("")}
        </div>
      </div>
    ` : "";

    out.innerHTML = `
      <div class="panel rounded-2xl p-5 border-emerald-400/30 space-y-2">
        <div class="text-xs font-bold uppercase tracking-wider text-emerald-400">🤖 Agent Verdict (${esc(d.intent)})</div>
        <p class="text-sm font-semibold text-white leading-relaxed">${esc(d.verdict)}</p>
      </div>
      ${candHtml}
      <div class="panel rounded-2xl p-5 space-y-2.5">
        <h3 class="text-xs font-bold uppercase tracking-wider text-slate-400">Tool-Call Execution Trace</h3>
        ${traceHtml}
      </div>
    `;
  } catch (err) {
    out.innerHTML = `<div class="panel rounded-2xl p-5 text-sm text-rose-300">Error: ${esc(err.message)}</div>`;
  }
}

$("runAgentBtn").addEventListener("click", () => runMission($("missionInput").value));
document.querySelectorAll(".preset-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    $("missionInput").value = btn.dataset.prompt;
    runMission(btn.dataset.prompt);
  });
});

async function loadWatchdog() {
  const box = $("watchdogList");
  box.innerHTML = `<div class="text-xs text-slate-400 py-4">Scanning live Solana pools...</div>`;
  try {
    const res = await fetch("/api/agent/watchdog");
    const d = await res.json();
    box.innerHTML = (d.alerts || []).map((a) => {
      const cls = a.agent_status === "PASS"
        ? "bg-emerald-500/20 text-emerald-300 border-emerald-400/30"
        : a.agent_status === "WATCH"
          ? "bg-amber-500/20 text-amber-300 border-amber-400/30"
          : "bg-rose-500/20 text-rose-300 border-rose-400/30";
      return `
        <div class="rounded-xl bg-slate-950/70 border border-white/10 p-3.5 flex flex-wrap items-center justify-between gap-2 text-xs">
          <div>
            <div class="flex items-center gap-2">
              <span class="font-black text-sm">${esc(a.symbol)}</span>
              <span class="px-2 py-0.5 rounded-full border font-bold ${cls}">${esc(a.agent_status)}</span>
            </div>
            <div class="text-slate-400 mt-0.5">${esc(a.reason)}</div>
          </div>
          <div class="text-right">
            <div class="font-bold">${fmtUsd(a.price_usd)}</div>
            <div class="${a.change_24h >= 0 ? "text-emerald-400" : "text-rose-400"}">${a.change_24h >= 0 ? "+" : ""}${a.change_24h}% (24h)</div>
          </div>
        </div>
      `;
    }).join("");
  } catch (err) {
    box.innerHTML = `<div class="text-xs text-rose-300">${esc(err.message)}</div>`;
  }
}

$("refreshWatchdogBtn").addEventListener("click", loadWatchdog);

async function loadTools() {
  const grid = $("toolsGrid");
  const res = await fetch("/api/agent/tools");
  const d = await res.json();
  grid.innerHTML = (d.tools || []).map((t) => `
    <div class="rounded-xl bg-slate-950/70 border border-white/10 p-4 space-y-1.5 text-xs">
      <div class="font-mono font-bold text-emerald-300">${esc(t.name)}</div>
      <div class="text-slate-300">${esc(t.description)}</div>
      <div class="text-[11px] text-slate-500 font-mono">Params: ${esc(JSON.stringify(t.parameters))}</div>
    </div>
  `).join("");
}

runMission($("missionInput").value);
