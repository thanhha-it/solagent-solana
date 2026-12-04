# SolAgent — Autonomous Solana Research & Signal Agent

Built for **Long Tail: AI Agents with CoinGecko Data** on Superteam Earn.

**SolAgent** is an autonomous multi-tool Solana research agent that plans and executes live tool calls across the **CoinGecko Analyst API**, **Solana Mainnet RPC**, and **Jupiter Quote API** with full step-by-step execution traces.

## Capabilities
1. **🚀 Agent Mission Control (`/api/agent/run`):** Accepts natural-language missions (e.g. *"Find the safest trending Solana token with strong liquidity and verify exit liquidity"*, *"Scan new breakouts"*, *"Audit wallet..."*, *"Ecosystem brief"*), selects the right tools, executes multi-step verification, and produces an audited verdict.
2. **🛡️ Autonomous Pool Watchdog (`/api/agent/watchdog`):** Classifies live CoinGecko Solana Trending & New Pools into `PASS`, `WATCH`, or `REJECT` based on liquidity depth and buyer pressure.
3. **🧰 MCP-Ready Tool Registry (`/api/agent/tools`):** Exposes 6 structured tools (`coingecko_trending_pools`, `coingecko_new_pools`, `coingecko_ecosystem_pulse`, `solana_rpc_token_safety`, `jupiter_exit_quote`, `solana_wallet_holdings`).

## Quick Start
```bash
cp .env.example .env
# Add COINGECKO_API_KEY in .env
python server.py
# Open http://localhost:8087
```
