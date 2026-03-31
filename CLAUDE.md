# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

WhatsApp educational chatbot for **WE EDUCACIÓN EJECUTIVA** that manages a sales funnel from course inquiry to payment processing. Messages flow through: Chatwoot webhook → Redis queue → LangGraph state machine → WhatsApp Cloud API responses.

## Running the Project

```bash
# Install dependencies
pip install -r requirements.txt

# Start full stack (API + worker + Redis)
docker-compose up

# Run API server only
uvicorn main:app --reload --port 8000

# Run worker only
python worker.py

# Rebuild product/pricing cache from PostgreSQL
python scripts/build_products_cache.py
```

## Environment Setup

Copy `.env` and populate with real credentials:
- `OPENAI_API_KEY` — GPT-4o-mini + embeddings
- `WHATSAPP_TOKEN`, `PHONE_NUMBER_ID` — WhatsApp Cloud API
- `CHATWOOT_API_TOKEN`, `CHATWOOT_BASE_URL`, `CHATWOOT_ACCOUNT_ID` — CRM integration
- `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN` — Cloud Redis queue
- `DATABASE_URL` — Neon PostgreSQL (only needed when rebuilding cache)

## Architecture

### Message Flow

```
WhatsApp User → Chatwoot CRM → POST /chatwoot/webhook (main.py)
                                        ↓
                              Redis queue (Upstash REST)
                                        ↓
                              worker.py (async polling loop)
                                        ↓
                         LangGraph state machine (app/graph.py)
                         ┌─ classifier_node (regex → LLM fallback)
                         ├─ course_analyst_node (vector search)
                         ├─ program_info_node
                         ├─ perfil_node
                         ├─ modalidad_pago_node
                         └─ proceso_pago_node
                                        ↓
                              WhatsApp Cloud API (formatted messages)
                              Chatwoot (logged + labeled for agents)
```

### Conversation States (current_state in ChatState)

`INICIO → EXPLORANDO → CURSO_SELECCIONADO → PERFIL → MODALIDAD_PAGO → PROCESO_PAGO`

Chatwoot conversation labels mirror these states so human agents can pick up at the right point.

### Key Modules

- **`main.py`** — FastAPI webhook receiver. Filters: only processes incoming messages without an assigned agent.
- **`worker.py`** — Async polling loop. Loads session from Redis, invokes graph, sends response, saves session (24h TTL).
- **`app/graph.py`** — LangGraph workflow. Conditional routing based on `intent` and `current_state` from ChatState.
- **`app/nodes.py`** — Node implementations. `classifier_node` tries regex patterns first, falls back to LLM.
- **`app/state.py`** — `ChatState` TypedDict: the single object passed through the entire graph.
- **`app/prompts.py`** — All LLM system prompts (classifier, formatter, analyst).
- **`services/catalog_service.py`** — In-memory cache loaded at startup from `data/*.json`. Use `get_program_code(text)` to search by name/synonym. Use `get_product_complete(version_code, is_usd)` to get full course object.
- **`services/redis.py`** — Upstash REST client. Queue pattern: `queue:user:{wa_id}` (list) + `queue:dirty_users` (set).
- **`services/whatsapp.py`** — Formats ChatState `final_response` items (TEXT, IMAGE, DOCUMENT, BUTTONS, LIST) to WhatsApp Cloud API payloads.
- **`services/chatwoot.py`** — Logs bot messages to CRM and sets conversation labels.
- **`services/db.py`** — PostgreSQL queries only used by `build_products_cache.py`, not at runtime.

### Data Cache Files (`data/`)

- **`products_cache.json`** — All courses with pricing (PEN/USD), modalities, schedules, synonyms.
- **`config_cache.json`** — Campaigns, incentives, payment methods (Yape/BCP/Web).

These are pre-built and committed. Rebuild only when catalog data changes in the database.

### WhatsApp Message Format

`final_response` in ChatState is a list of dicts. Each dict has a `type` key: `TEXT`, `IMAGE`, `DOCUMENT`, `BUTTONS`, `LIST`, `VIDEO`. `services/whatsapp.py` converts these to WhatsApp Cloud API JSON and sends them sequentially. Text messages are chunked at 1024 characters.
