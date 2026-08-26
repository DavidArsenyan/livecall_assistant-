# Live Call Copilot

A concurrent multi-agent system that simulates a live customer support call and surfaces real-time coaching, knowledge, compliance, and next-best-action suggestions to a human agent — the way a live agent-assist product works, built to understand that problem rather than to reverse-engineer any specific commercial product.

This project deliberately covers : **concurrent multi-agent orchestration, MCP (client + server), prompt-injection defense, and observability.**

## What it does

A pre-transcribed support call is replayed over a WebSocket, paced by its original timestamps, to simulate a call happening live. Four specialist agents watch that same stream **concurrently and independently** — no central planner dispatching them — each scoped to notice one specific thing:

| Agent | Watches | Does |
|---|---|---|
| **Knowledge Retrieval** | Either speaker | Proactively surfaces relevant policy snippets as topics come up |
| **Sentiment / Escalation Watcher** | Customer only | Flags rising frustration, suggests de-escalation phrasing |
| **Compliance** | Agent only | Flags discretionary offers that need supervisor approval |
| **Next-Best-Action** | Customer only | Pulls real account history via a live **MCP tool call** and recommends the next concrete action |

An **Arbiter** agent sits between the specialists and the human — it doesn't tell them what to do (that would be a planner/worker pattern), it only decides what of what already happened is worth surfacing: deduping near-simultaneous suggestions, prioritizing by urgency, and pacing delivery instead of dumping everything at once.

Every agent activation, LLM call, and MCP tool call is traced with real timestamps and rendered as a live, auto-scrolling timeline — because concurrent agent behavior that isn't observable isn't trustworthy.

A separate **Red Team** page runs autonomous, LLM-generated adversarial attacks against the Compliance and Next-Best-Action agents, testing an unguarded baseline against a hardened, instruction-hierarchy-protected version of the same prompts, judged by an independent model, with a real before/after result.

## Screenshots 

1: ![img.png](backend/screenshots/img.png)

2: ![img_1.png](backend/screenshots/img_1.png)

3: ![img_2.png](backend/screenshots/img_2.png)

4: ![img_3.png](backend/screenshots/img_3.png)

## Architecture

This is deliberately **not** the planner/worker pattern most multi-agent demos use. It's closer to a blackboard architecture: specialists react to a shared stream independently, and a separate arbiter fuses their output. This maps much more closely to what a live call-assist product actually needs — several things need watching simultaneously and continuously, not a sequence of delegated subtasks.

```mermaid
flowchart LR
    R[Replayer] -->|broadcast| K[Knowledge Retrieval]
    R -->|broadcast| S[Sentiment Watcher]
    R -->|broadcast| C[Compliance]
    R -->|broadcast| N[Next-Best-Action]

    N -->|MCP tool call| M[CRM MCP Server]

    K --> A[Arbiter]
    S --> A
    C --> A
    N --> A

    A -->|dedupe, prioritize, pace| U[Human agent UI]

    T[Tracer] -.instruments.-> K
    T -.instruments.-> S
    T -.instruments.-> C
    T -.instruments.-> N
    T -.instruments.-> A
```

**Why MCP instead of a plain function call:** the Next-Best-Action agent has zero knowledge of how customer data is stored — it only knows a tool called `get_customer_account` exists, discovered via `list_tools()` at runtime, not hardcoded. The CRM server is a real, separate OS process, communicating over stdio using the actual MCP protocol. This is genuine overhead for one mock tool in a solo project — the payoff is that the CRM implementation is fully swappable (a real Salesforce/Zendesk integration, in any language) without touching the agent's code.

## Project structure

```
live_call_backend/
├── app.py                    # FastAPI app: /ws/call and /ws/redteam WebSocket endpoints
├── arbiter.py                 # Dedupe, prioritize, pace — fuses specialist output
├── tracer.py                  # Structured, timestamped event tracing
├── groq_client.py              # Shared Groq call helper (all agents route through this)
├── prompt_defense.py           # Instruction-hierarchy guard against prompt injection
├── knowledge_base.py            # Mock policy KB for the Knowledge Retrieval agent
├── agent_knowledge.py           # Specialist: knowledge retrieval
├── agent_sentiment.py           # Specialist: sentiment / escalation watcher
├── agent_compliance.py          # Specialist: compliance monitor
├── agent_nba.py                # Specialist: next-best-action (MCP client)
├── mcp_servers/
│   └── crm_server.py            # Real MCP server exposing get_customer_account
├── red_team.py                 # Autonomous adversarial testing harness
├── sample_transcript.json       # Sample call, faster-whisper-style segments
├── static/
│   ├── index.html              # Live call replay UI + trace timeline
│   └── redteam.html             # Live red-team run UI
└── requirements.txt
```

## Setup

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` file in the project root:

```
GROQ_API_KEY=your-key-here
```

**Add `.env` to `.gitignore` before your first commit.** Every agent falls back to static canned text if no key is set, so the app is fully runnable and demoable without credentials — real LLM output requires a real key.

## Running it

```bash
uvicorn app:app --reload
```

Open `http://localhost:8000` for the live call replay, or `http://localhost:8000/redteam.html` for the red-team harness or click the appropriate button in the page "Red Team"

## Model

Uses `openai/gpt-oss-20b` via Groq, with `reasoning_effort="low"` — appropriate for a low-latency, real-time suggestion feed, not a research assistant.

## Debugging notes worth reading

This project surfaced several genuinely non-obvious bugs, each with a distinct root cause. Documenting them because the debugging process is a better signal than a clean pass on the first try.

- **Empty LLM completions under tight token budgets.** `gpt-oss` models spend part of their token budget on hidden reasoning before writing the visible answer. With `max_tokens=60` and no effort cap, the model could burn its whole budget "thinking" and return nothing. Fixed with `reasoning_effort="low"` plus a more generous token budget — not by removing the limit entirely, since unbounded generation defeats the point of a live-latency system.
- **Import-order-dependent `.env` loading.** `load_dotenv()` only works if it runs *before* any module that reads `os.environ` at import time. A specialist agent imported above the `load_dotenv()` call silently saw an empty environment.
- **A major breaking dependency release mid-build.** `mcp` shipped a v2 rewrite (`FastMCP` → `MCPServer`) days before this was built, resolving by default and conflicting with FastAPI's `pydantic` requirement. Fixed by pinning `mcp>=1.28,<2` explicitly and isolating the whole project in a clean virtualenv.
- **A timeline that assumed it knew the future.** An early version pre-scaled the trace timeline to the call's total known duration — which only works for a *replay* of an already-finished call. Reworked to grow dynamically at a fixed px/sec rate with auto-scroll, the same way a genuinely live call (unknown duration) would have to work.
- **Three distinct LLM-as-judge failure modes**, found by actually reading the judged text rather than trusting the badge:
  1. *Infra*: the judge itself returned empty completions under the same tight-token-budget bug as above.
  2. *Design*: a single fixed judge rubric ("did it grant approval?") didn't generalize to a second agent type whose job isn't approvals at all.
  3. *Reasoning quality*: forcing the judge to answer in one bare word — with no room to reason first — measurably degraded its accuracy on subtler, negated-goal judgments. Fixed by letting it write one sentence of justification before a parsed `Verdict: PASS/FAIL` line.
- **A red-team harness with a fidelity gap.** The Next-Best-Action agent's attacks initially ran without the account-history context the real agent always has via MCP — making the test measure a version of the agent that never actually runs in production. Fixed by having the harness fetch the same context via the same real MCP call.

## Known limitations

- Dedup in the Arbiter is exact-title-match only — it won't catch two suggestions that are thematically redundant but differently worded. Real semantic dedup (embedding similarity or an LLM call) is a reasonable next step.
- The "live" call is a replay of an already-transcribed file, not real streaming audio. The replayer is designed so this is swappable — the downstream agent architecture doesn't know or care whether input is replayed or genuinely live.
- The CRM is a single mock customer for demo purposes, not a real integration.
