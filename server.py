import http.server
import json
import os
import re
import socketserver
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def load_env():
    env_path = BASE_DIR / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


load_env()

PORT = int(os.environ.get("PORT", "8087"))
COINGECKO_API_KEY = os.environ.get("COINGECKO_API_KEY", "").strip()
SOLANA_RPC_URL = os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com").strip()

CG_PRO_BASE = "https://pro-api.coingecko.com/api/v3"
CG_PUBLIC_BASE = "https://api.coingecko.com/api/v3"
GT_PUBLIC_BASE = "https://api.geckoterminal.com/api/v2"
JUP_QUOTE_URL = "https://lite-api.jup.ag/swap/v1/quote"
SOL_MINT = "So11111111111111111111111111111111111111112"

_CACHE = {}


def cache_get(key, ttl=40):
    item = _CACHE.get(key)
    if not item:
        return None
    ts, val = item
    if time.time() - ts > ttl:
        return None
    return val


def cache_set(key, val):
    _CACHE[key] = (time.time(), val)


def http_json(url, headers=None, data=None, timeout=15):
    req_headers = {"User-Agent": "SolAgent-Autonomous/1.0", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def cg_request(path, params=None):
    qs = f"?{urllib.parse.urlencode(params)}" if params else ""
    if COINGECKO_API_KEY:
        try:
            return http_json(f"{CG_PRO_BASE}{path}{qs}", headers={"x-cg-pro-api-key": COINGECKO_API_KEY}), "coingecko-analyst"
        except Exception:
            pass
    if path.startswith("/onchain/"):
        gt_path = path.replace("/onchain", "", 1)
        return http_json(f"{GT_PUBLIC_BASE}{gt_path}{qs}"), "geckoterminal-public"
    return http_json(f"{CG_PUBLIC_BASE}{path}{qs}"), "coingecko-public"


def safe_float(v, default=0.0):
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (ValueError, TypeError):
        return default


def fmt_usd(n):
    n = safe_float(n)
    if n >= 1e9:
        return f"${n / 1e9:.2f}B"
    if n >= 1e6:
        return f"${n / 1e6:.2f}M"
    if n >= 1e3:
        return f"${n / 1e3:.1f}K"
    if n >= 1:
        return f"${n:.2f}"
    if n >= 0.0001:
        return f"${n:.5f}"
    if n > 0:
        return f"${n:.2e}"
    return "$0.00"


# ---------- Agent Tools ----------
AGENT_TOOL_SCHEMAS = [
    {
        "name": "coingecko_trending_pools",
        "description": "Fetch live trending DEX pools on Solana via CoinGecko Analyst API.",
        "parameters": {"limit": "integer (default 10)"},
    },
    {
        "name": "coingecko_new_pools",
        "description": "Fetch newly created Solana DEX pools via CoinGecko Analyst API.",
        "parameters": {"limit": "integer (default 10)"},
    },
    {
        "name": "coingecko_ecosystem_pulse",
        "description": "Fetch top Solana ecosystem coins, prices, market caps, and 24h changes.",
        "parameters": {"per_page": "integer (default 15)"},
    },
    {
        "name": "solana_rpc_token_safety",
        "description": "Check Mint Authority & Freeze Authority on Solana Mainnet RPC for a token mint.",
        "parameters": {"mint": "string (SPL mint address)"},
    },
    {
        "name": "jupiter_exit_quote",
        "description": "Simulate a 0.1 SOL buy + sell round-trip on Jupiter to verify exit liquidity.",
        "parameters": {"mint": "string (SPL mint address)"},
    },
    {
        "name": "solana_wallet_holdings",
        "description": "Query SOL & SPL token balances via Solana RPC and price them via CoinGecko.",
        "parameters": {"address": "string (Solana wallet address)"},
    },
]


def tool_fetch_pools(kind="trending", limit=12):
    cache_key = f"pools:{kind}"
    cached = cache_get(cache_key, ttl=40)
    if cached:
        return cached
    path = "/onchain/networks/solana/new_pools" if kind == "new" else "/onchain/networks/solana/trending_pools"
    payload, source = cg_request(path, params={"include": "base_token", "page": "1"})
    included = {
        inc.get("id"): inc.get("attributes", {})
        for inc in (payload.get("included") or [])
        if inc.get("type") == "token"
    }
    rows = []
    for row in (payload.get("data") or [])[:limit]:
        attrs = row.get("attributes") or {}
        rels = row.get("relationships") or {}
        base_id = ((rels.get("base_token") or {}).get("data") or {}).get("id", "")
        meta = included.get(base_id, {})
        mint = meta.get("address") or (base_id.split("_", 1)[1] if "_" in base_id else "")
        pair = attrs.get("name") or "TOKEN/SOL"
        symbol = meta.get("symbol") or pair.split("/")[0].strip()
        liq = safe_float(attrs.get("reserve_in_usd"))
        vol24 = safe_float((attrs.get("volume_usd") or {}).get("h24"))
        ch1h = safe_float((attrs.get("price_change_percentage") or {}).get("h1"))
        ch24h = safe_float((attrs.get("price_change_percentage") or {}).get("h24"))
        tx24 = (attrs.get("transactions") or {}).get("h24") or {}
        buys = int(safe_float(tx24.get("buys")))
        sells = int(safe_float(tx24.get("sells")))
        buy_pct = round(buys / (buys + sells) * 100.0, 1) if (buys + sells) > 0 else 50.0
        rows.append({
            "symbol": symbol,
            "name": meta.get("name") or symbol,
            "pair": pair,
            "mint": mint,
            "pool_address": attrs.get("address") or "",
            "price_usd": safe_float(attrs.get("base_token_price_usd")),
            "liquidity_usd": round(liq, 2),
            "volume_24h": round(vol24, 2),
            "vol_liq": round(vol24 / liq, 2) if liq > 0 else 0.0,
            "change_1h": round(ch1h, 2),
            "change_24h": round(ch24h, 2),
            "buy_pct": buy_pct,
            "source": source,
        })
    res = {"source": source, "pools": rows}
    cache_set(cache_key, res)
    return res


def tool_ecosystem_pulse():
    cached = cache_get("eco", ttl=45)
    if cached:
        return cached
    payload, source = cg_request(
        "/coins/markets",
        params={
            "vs_currency": "usd",
            "category": "solana-ecosystem",
            "order": "market_cap_desc",
            "per_page": "15",
            "page": "1",
            "sparkline": "false",
            "price_change_percentage": "24h",
        },
    )
    coins = []
    for c in payload or []:
        coins.append({
            "id": c.get("id"),
            "symbol": (c.get("symbol") or "").upper(),
            "name": c.get("name"),
            "price_usd": safe_float(c.get("current_price")),
            "change_24h": round(safe_float(c.get("price_change_percentage_24h")), 2),
            "market_cap": safe_float(c.get("market_cap")),
            "volume_24h": safe_float(c.get("total_volume")),
        })
    res = {"source": source, "coins": coins}
    cache_set("eco", res)
    return res


def solana_rpc(method, params):
    return http_json(SOLANA_RPC_URL, data={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=12)


def tool_token_safety(mint):
    if not mint:
        return {"ok": False, "error": "Missing mint"}
    try:
        resp = solana_rpc("getAccountInfo", [mint, {"encoding": "jsonParsed"}])
        info = (((((resp.get("result") or {}).get("value") or {}).get("data") or {}).get("parsed") or {}).get("info")) or {}
        mint_auth = info.get("mintAuthority")
        freeze_auth = info.get("freezeAuthority")
        return {
            "ok": True,
            "mint": mint,
            "mint_authority_renounced": mint_auth is None,
            "freeze_authority_renounced": freeze_auth is None,
            "decimals": info.get("decimals"),
        }
    except Exception as e:
        return {"ok": False, "mint": mint, "error": str(e)}


def tool_jupiter_exit(mint):
    if not mint or mint == SOL_MINT:
        return {"ok": True, "exit_ok": True, "roundtrip_loss_pct": 0.0}
    try:
        lamports_in = 100_000_000  # 0.1 SOL
        q1 = http_json(f"{JUP_QUOTE_URL}?inputMint={SOL_MINT}&outputMint={urllib.parse.quote(mint)}&amount={lamports_in}&slippageBps=300", timeout=10)
        out_amt = q1.get("outAmount")
        if not out_amt:
            return {"ok": False, "exit_ok": False, "error": "No buy route"}
        q2 = http_json(f"{JUP_QUOTE_URL}?inputMint={urllib.parse.quote(mint)}&outputMint={SOL_MINT}&amount={out_amt}&slippageBps=300", timeout=10)
        back_lamports = int(q2.get("outAmount") or 0)
        loss_pct = round((1.0 - back_lamports / lamports_in) * 100.0, 2) if back_lamports > 0 else 100.0
        return {"ok": True, "exit_ok": back_lamports > 0 and loss_pct < 15.0, "roundtrip_loss_pct": loss_pct}
    except Exception as e:
        return {"ok": False, "exit_ok": False, "error": str(e)}


def tool_wallet_holdings(address):
    bal = solana_rpc("getBalance", [address])
    lamports = (bal.get("result") or {}).get("value", 0)
    sol_amt = lamports / 1e9
    tok = solana_rpc("getTokenAccountsByOwner", [address, {"programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"}, {"encoding": "jsonParsed"}])
    raw = (tok.get("result") or {}).get("value") or []
    spl_count = sum(1 for a in raw if safe_float((((a.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info", {}).get("tokenAmount", {}).get("uiAmount")) > 0)
    sp, src = cg_request("/simple/price", params={"ids": "solana", "vs_currencies": "usd"})
    sol_price = safe_float((sp.get("solana") or {}).get("usd"))
    return {
        "address": address,
        "sol_balance": round(sol_amt, 4),
        "sol_usd": round(sol_amt * sol_price, 2),
        "active_spl_tokens": spl_count,
        "source": src,
    }


def run_agent_mission(prompt):
    prompt = (prompt or "").strip() or "Find the safest trending Solana token with strong liquidity and verify exit liquidity."
    lower = prompt.lower()
    trace = []
    t0 = time.time()

    def record_step(step_name, tool_name, args, result_summary):
        trace.append({
            "step": len(trace) + 1,
            "phase": step_name,
            "tool": tool_name,
            "args": args,
            "summary": result_summary,
            "elapsed_ms": int((time.time() - t0) * 1000),
        })

    # Detect wallet address in prompt
    wallet_match = re.search(r"\b[1-9A-HJ-NP-Za-km-z]{32,44}\b", prompt)

    if wallet_match and ("wallet" in lower or "audit" in lower or "portfolio" in lower or "rebalanc" in lower):
        addr = wallet_match.group(0)
        w = tool_wallet_holdings(addr)
        record_step("Inspect Wallet On-Chain", "solana_wallet_holdings", {"address": addr}, f"SOL: {w['sol_balance']} (${w['sol_usd']}) | SPL tokens: {w['active_spl_tokens']}")
        eco = tool_ecosystem_pulse()
        record_step("Benchmark Ecosystem Leaders", "coingecko_ecosystem_pulse", {"per_page": 15}, f"Loaded {len(eco['coins'])} Solana ecosystem leaders via {eco['source']}")
        top_mover = max(eco["coins"], key=lambda x: x["change_24h"])
        verdict = (
            f"Wallet {addr[:6]}...{addr[-4:]} holds {w['sol_balance']} SOL ({fmt_usd(w['sol_usd'])}) across {w['active_spl_tokens']} active SPL token accounts. "
            f"Ecosystem benchmark leader right now is {top_mover['symbol']} ({top_mover['change_24h']:+.2f}% 24h). "
            f"Agent Recommendation: Keep core SOL exposure and review idle SPL accounts for consolidation."
        )
        return {"ok": True, "mission": prompt, "intent": "wallet_audit", "trace": trace, "verdict": verdict, "candidates": []}

    if "macro" in lower or "brief" in lower or "market" in lower or "ecosystem" in lower:
        eco = tool_ecosystem_pulse()
        record_step("Fetch Macro & Ecosystem", "coingecko_ecosystem_pulse", {"per_page": 15}, f"Fetched {len(eco['coins'])} coins via {eco['source']}")
        tr = tool_fetch_pools("trending", limit=8)
        record_step("Scan On-Chain DEX Pools", "coingecko_trending_pools", {"limit": 8}, f"Scanned {len(tr['pools'])} trending pools via {tr['source']}")
        sol = next((c for c in eco["coins"] if c["id"] == "solana"), eco["coins"][0])
        gainer = max(eco["coins"], key=lambda x: x["change_24h"])
        hottest_pool = max(tr["pools"], key=lambda x: x["vol_liq"])
        verdict = (
            f"Market Brief: SOL is trading at {fmt_usd(sol['price_usd'])} ({sol['change_24h']:+.2f}% 24h). "
            f"Top ecosystem mover is {gainer['symbol']} ({gainer['change_24h']:+.2f}%). "
            f"Highest on-chain DEX turnover is {hottest_pool['symbol']} ({hottest_pool['vol_liq']}x Vol/Liq, {fmt_usd(hottest_pool['liquidity_usd'])} liquidity)."
        )
        return {"ok": True, "mission": prompt, "intent": "market_brief", "trace": trace, "verdict": verdict, "candidates": tr["pools"][:5]}

    # Default / Discovery + Safety Verification Agent Mission
    kind = "new" if ("new" in lower or "breakout" in lower or "launch" in lower) else "trending"
    tool_name = "coingecko_new_pools" if kind == "new" else "coingecko_trending_pools"
    pool_res = tool_fetch_pools(kind, limit=12)
    pools = pool_res["pools"]
    record_step("Discover Candidate Pools", tool_name, {"limit": 12}, f"Discovered {len(pools)} {kind} Solana pools via {pool_res['source']}")

    # Filter top 3 candidates with >= $25k liquidity (or top 3 available)
    filtered = [p for p in pools if p["liquidity_usd"] >= 25_000 and p["mint"] and p["mint"] != SOL_MINT]
    if not filtered:
        filtered = [p for p in pools if p["mint"] and p["mint"] != SOL_MINT]
    shortlist = filtered[:3]

    evaluated = []
    for p in shortlist:
        safety = tool_token_safety(p["mint"])
        record_step(
            f"Audit {p['symbol']} Mint Safety",
            "solana_rpc_token_safety",
            {"mint": p["mint"]},
            f"MintRenounced={safety.get('mint_authority_renounced')}, FreezeRenounced={safety.get('freeze_authority_renounced')}",
        )
        jup = tool_jupiter_exit(p["mint"])
        record_step(
            f"Verify {p['symbol']} Exit Liquidity",
            "jupiter_exit_quote",
            {"mint": p["mint"]},
            f"ExitOK={jup.get('exit_ok')}, RoundTripLoss={jup.get('roundtrip_loss_pct', 'N/A')}%",
        )
        passed = bool(safety.get("mint_authority_renounced")) and bool(safety.get("freeze_authority_renounced")) and bool(jup.get("exit_ok")) and p["liquidity_usd"] >= 50_000
        evaluated.append({
            **p,
            "mint_renounced": safety.get("mint_authority_renounced", False),
            "freeze_renounced": safety.get("freeze_authority_renounced", False),
            "exit_ok": jup.get("exit_ok", False),
            "roundtrip_loss_pct": jup.get("roundtrip_loss_pct"),
            "agent_status": "PASS" if passed else "WATCH" if p["liquidity_usd"] >= 20_000 else "REJECT",
        })

    winners = [e for e in evaluated if e["agent_status"] == "PASS"]
    best = winners[0] if winners else (evaluated[0] if evaluated else None)
    if best:
        verdict = (
            f"Top Agent Pick: {best['symbol']} ({best['pair']}) — Status: {best['agent_status']}. "
            f"Price {fmt_usd(best['price_usd'])} ({best['change_24h']:+.2f}% 24h), Liquidity {fmt_usd(best['liquidity_usd'])}, "
            f"Mint Renounced={best['mint_renounced']}, Freeze Renounced={best['freeze_renounced']}, Jupiter ExitOK={best['exit_ok']}."
        )
    else:
        verdict = "No qualifying Solana pools found in this scan."

    return {
        "ok": True,
        "mission": prompt,
        "intent": "autonomous_discovery_audit",
        "trace": trace,
        "verdict": verdict,
        "candidates": evaluated,
    }


def run_watchdog():
    cached = cache_get("watchdog", ttl=45)
    if cached:
        return cached
    tr = tool_fetch_pools("trending", limit=8)
    nw = tool_fetch_pools("new", limit=6)
    alerts = []
    for p in (tr["pools"] + nw["pools"])[:8]:
        status = "PASS" if (p["liquidity_usd"] >= 100_000 and p["buy_pct"] >= 52) else "WATCH" if p["liquidity_usd"] >= 25_000 else "REJECT"
        reason = (
            f"Deep liquidity ({fmt_usd(p['liquidity_usd'])}) + {p['buy_pct']}% buyers"
            if status == "PASS"
            else f"Moderate liquidity ({fmt_usd(p['liquidity_usd'])})"
            if status == "WATCH"
            else f"Thin liquidity ({fmt_usd(p['liquidity_usd'])}) — high slippage risk"
        )
        alerts.append({**p, "agent_status": status, "reason": reason})
    res = {"ok": True, "source": tr["source"], "scanned": len(alerts), "alerts": alerts, "timestamp": int(time.time())}
    cache_set("watchdog", res)
    return res


class SolAgentHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE_DIR), **kwargs)

    def send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/api/health":
            self.send_json({
                "ok": True,
                "app": "SolAgent Autonomous Solana Agent",
                "coingecko_analyst_key": bool(COINGECKO_API_KEY),
                "tools_count": len(AGENT_TOOL_SCHEMAS),
                "timestamp": int(time.time()),
            })
            return

        if path == "/api/agent/tools":
            self.send_json({"ok": True, "tools": AGENT_TOOL_SCHEMAS})
            return

        if path == "/api/agent/run":
            prompt = (qs.get("prompt") or [""])[0]
            try:
                self.send_json(run_agent_mission(prompt))
            except Exception as e:
                self.send_json({"ok": False, "error": str(e)}, status=502)
            return

        if path == "/api/agent/watchdog":
            try:
                self.send_json(run_watchdog())
            except Exception as e:
                self.send_json({"ok": False, "error": str(e)}, status=502)
            return

        if path in ("/.env", "/server.py", "/.env.example"):
            self.send_error(403, "Forbidden")
            return

        if path == "/":
            self.path = "/index.html"
        super().do_GET()

    def log_message(self, format, *args):
        return


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", PORT), SolAgentHandler) as httpd:
        print(f"SolAgent listening on http://0.0.0.0:{PORT}")
        httpd.serve_forever()
