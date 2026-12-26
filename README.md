# Twiggy Genie

**Live link: https://twiggy-genie-gn5i.onrender.com**

Food ordering for one signed-in user: a commerce API, an MCP server with 8 required and 3 extra tools, and the Genie chat agent with a web UI. All three are on one origin. The first visit can take about a minute if the free service is asleep.

Log in with a [test login](#test-logins), or [connect an MCP client](#connect-over-mcp). Design: [ARCHITECTURE.md](ARCHITECTURE.md).

## Setup

Needs Python 3.11 or later, Node.js 20.9 or later (for the UI) and a Postgres database (Supabase works).

1. Copy `.env.example` to `.env` and set `DATABASE_URL`. Chat also needs `GEMINI_API_KEY` or `GROQ_API_KEY`.
2. Run these commands in PowerShell from the repo root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ./backend
cd backend
alembic upgrade head
python scripts/seed.py
python scripts/create_demo_users.py
cd ..\frontend
npm install
npm run build
cd ..\backend
uvicorn app.main:app --port 8000
```

Then open `http://localhost:8000`.

Tests, from `backend` with the venv active: `pytest -v`. They use the database in `DATABASE_URL` and delete only the users that they create. A separate test database is safer than the live one.

### UI development

The UI is a Next.js static export in `frontend/` (Node.js 20.9 or later). FastAPI serves the built files from `frontend/out` at `/`, on the same origin as `/api` and `/mcp`. `FRONTEND_DIST` points the backend at another build folder.

Development (two terminals; the dev server proxies `/api`, `/mcp` and `/health` to `http://localhost:8000`):

```powershell
# terminal 1, from backend with the venv active
uvicorn app.main:app --port 8000
# terminal 2
cd frontend
npm install
npm run dev        # http://localhost:3000
```

Build and serve from the backend:

```powershell
cd frontend
npm run build      # static export in frontend/out
cd ..\backend
uvicorn app.main:app --port 8000   # UI, API and MCP at http://localhost:8000
```

Checks: `npm test` (vitest), `npm run lint`, `npm run typecheck`.

Browser tests (Playwright): they start `backend/tests/e2e_server.py`, the real app with a scripted fake LLM, so no LLM key is used. They sign up new users, so point `DATABASE_URL` at a test database, not Supabase.

```powershell
cd frontend
npx playwright install chromium          # or set CHROME_PATH to an installed Chrome
$env:E2E_PYTHON = "..\.venv\Scripts\python.exe"
npm run build
npm run e2e
```

### Check the LLM keys

Set `GEMINI_API_KEY` and `GROQ_API_KEY` in `.env`, then from `backend`:

```powershell
python scripts/probe_llm.py
```

It lists the models each key can use, sends one tool-calling request per model (plain and streaming), and prints the rate-limit headers. It never prints the keys. Put the working names, best first, in `GEMINI_MODELS` and `GROQ_MODELS` (comma lists).

## Test logins

Demo accounts only, with public passwords. To create or reset them in your own database (safe to run again), run from `backend`:

```powershell
python scripts/create_demo_users.py
```

Password for all four: `TwiggyDemo-2026`

| Email | Diet | Allergens | City |
|---|---|---|---|
| `demo.veg@twiggy.test` | veg | peanut | Mumbai |
| `demo.jain@twiggy.test` | jain | none | Mumbai (the data has no Ahmedabad; Mumbai is the nearest city) |
| `demo.nonveg@twiggy.test` | nonveg | soy | Bengaluru |
| `demo.egg@twiggy.test` | eggetarian | egg | Hyderabad |

A reset sets the password, city and profile back to these values, empties the cart and signs out old sessions. Orders and chats are kept.

## Connect over MCP

The MCP server is at `/mcp` on the same origin as the API. It uses Streamable HTTP in stateless mode with JSON replies. Every request needs `Authorization: Bearer <token>`; a missing or wrong token gets `401`.

Below, `BASE` is `https://twiggy-genie-gn5i.onrender.com`, or `http://localhost:8000` for a local run.

### 1. Get a token

PowerShell:

```powershell
$BASE = "https://twiggy-genie-gn5i.onrender.com"
$body = '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
$TOKEN = (Invoke-RestMethod -Method Post -Uri "$BASE/api/eval/token" -ContentType "application/json" -Body $body).token
$TOKEN
```

curl:

```bash
BASE="https://twiggy-genie-gn5i.onrender.com"
curl -s -X POST "$BASE/api/eval/token" -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

`diet` is one of `veg`, `jain`, `eggetarian`, `nonveg`. `budget` can be left out or `null` (then ₹500), and `allergens` too (then none). Letter case, outer spaces, a hyphen or space for the underscore, and a simple plural are understood: `non-veg`, `Peanuts`, `tree nut`. An unknown allergen such as `nuts` gets a `422`; it is never dropped or guessed. `allergens` uses `dairy`, `gluten`, `soy`, `peanut`, `tree_nut`, `egg`, `shellfish`. `city` is one of Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune. Each call makes a new user, so each token has its own cart and orders.

### 2. Check the connection with plain HTTP

```bash
curl -s -X POST "$BASE/mcp" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "curl", "version": "1"}}}'
```

### 3. Connect an MCP client

Most clients that support remote servers accept a config like this (the key names can differ by client):

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "type": "http",
      "url": "BASE/mcp",
      "headers": { "Authorization": "Bearer TOKEN" }
    }
  }
}
```

Python, with the official SDK:

```python
import asyncio, httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

async def main():
    async with httpx2.AsyncClient(headers={"Authorization": "Bearer TOKEN"}) as http:
        async with Client(streamable_http_client("BASE/mcp", http_client=http)) as client:
            print([t.name for t in (await client.list_tools()).tools])
            print((await client.call_tool("search_restaurants", {"open_only": True})).structured_content)

asyncio.run(main())
```

### 4. Try it in MCP Inspector

1. Run `npx @modelcontextprotocol/inspector` (needs Node.js) and open the link it prints.
2. Set the transport to **Streamable HTTP** and the URL to `BASE/mcp`.
3. Add the header `Authorization` with the value `Bearer TOKEN` (in the authentication or headers settings), then connect.
4. Open **Tools**, list the 11 tools, and call `search_restaurants`, then `get_menu` with `R001`.

### Tools

The server has 11 tools. The first 8 are the required ones; their names and behaviour follow the brief. The last 3 are extra tools that change the cart, so an agent can handle edits such as "make it two" or "remove the paneer".

| Tool | What it does |
|---|---|
| `search_restaurants` | Restaurants in the user's city, highest rating first, with `eta_minutes` and `safe_dish_count`. `cuisine` matches by whole words in any letter case (`chinese` matches `Indo-Chinese`). When nothing matches, `no_results_hint` gives the cause, a plain reason and the filters used. The hint only reports; no safety rule is relaxed. The REST route `GET /api/restaurants` returns the same `{count, restaurants, no_results_hint}` object |
| `get_menu` | A restaurant's dishes, each with `eta_minutes`, `safe_for_user` and `unsafe_reasons`. `max_eta` keeps only the dishes within that many minutes; if no safe dish is left, `no_results_hint` gives the fastest time |
| `add_to_cart` | Adds a dish by id after the allergen, diet and open checks |
| `view_cart` | Items and total |
| `preview_order` | Summary, `delivery_address` from the profile (`null` if there is none), `confirmation_id` (10 minutes, single use) and warnings. With `max_eta`, a slower order gets a warning that names the slow dishes; nothing is blocked |
| `place_order` | Places the order with the `confirmation_id`; a total above the profile budget or above ₹2000 also needs `extra_confirm: true` |
| `track_order` | Status, ETA and the delivery address of the order |
| `cancel_order` | Cancels while `PLACED` or `ACCEPTED` |
| `update_cart_item` (extra) | Sets a dish's quantity, 1 to 20; a higher quantity runs the allergen, diet and open checks again |
| `remove_from_cart` (extra) | Removes one dish |
| `clear_cart` (extra) | Removes every item |

No tool accepts an address. Any cart change voids the old `confirmation_id`, so call `preview_order` again before `place_order`.

A refused action returns a tool error whose text is JSON, for example `{"code": "ALLERGEN_CONFLICT", "message": "...", "dish_id": "D0051", ...}`, the same as the REST API. In MCP output, a restaurant description that holds instructions is replaced by `[description withheld: contained instructions]` and has `contains_instructions: true`.

## Feature status

Status as of 25 Dec 2026. **Done** means the code is there; the limits are listed in the next sections.

| Item | Status | Notes |
|---|---|---|
| Sign up, log in, profile (address, diet, allergens, budget) | Done | |
| Each cart, order and chat belongs to one user | Done | |
| Search (cuisine, veg, price, rating, price band, ETA, open only), menus, carts | Done | |
| Order status simulator and cancel | Done | Status is calculated when the order is read |
| MCP server at `/mcp`, 8 required tools, typed schemas, bearer token | Done | Tested with the official SDK client. On 25 Dec 2026, MCP Inspector (command line) connected to the live link, listed the 11 tools and called `search_restaurants`; an injected restaurant description was withheld in that reply. Claude Desktop and Cursor are not verified |
| `place_order` only with a valid confirmation id | Done | |
| Eval token route for outside test scripts | Done | All 40 profiles of `data/intents.json` work unchanged |
| Delivery address in the preview and the order | Done | From the profile only. The order keeps the address of its preview. Without an address there is a warning, not a block |
| Allergen, diet and closed-restaurant checks | Done | In the services, for MCP and REST |
| Second confirmation above the profile budget or above ₹2000 | Partial | The server needs `extra_confirm: true`. Only Genie also needs a second clear yes in a new message |
| Hidden instructions in restaurant text | Partial | Known patterns are withheld in MCP replies |
| Genie chat: tools, multi-turn cart edits, preview before order | Done | Model behaviour can be wrong; see the eval |
| Genie orders only after a clear yes | Done | Checked in code against a fixed phrase list (English, Hindi, Hinglish). Outside agents are not checked |
| Genie removes or reduces only what the user named | Done | Checked in code (English, Hindi, Hinglish). When not sure, Genie must ask. Outside agents are not checked |
| One clarifying question for an unclear request | Partial | Prompt rule only. In the eval of 25 Dec 2026, intent 4 failed: the reply had two questions, not one |
| Eval script, at least 25 intents | Done | 40 of 40 run |
| Streaming replies with a tool-call trace | Done | |
| "My usual" and "same as last time" | Partial | Genie gets the last 5 orders that are not cancelled. Tested with a scripted model only. No other preference is learned |
| Live order tracking | Done | The server pushes each status change. If the stream fails, the order card asks every 3 seconds. The status itself is simulated |
| Hinglish | Partial | The code checks for yes, no, removals, quantities and amounts read Hinglish and have table tests. 5 Hinglish intents passed with real models on 25 Dec 2026. Each had only its first message in Hinglish |
| Voice ordering | Partial | Speech input and spoken replies in browsers with the Web Speech API. Tested only with a fake speech API |
| Suggestions by time and weather | Done | No LLM. The browser gets the weather. The real weather service was not reached in the tests |
| Group orders with a share link | Done | Friends can add dishes, not remove them |

## How to try the new features

Log in with a [test login](#test-logins). On a phone, the cart, the suggestions and the group order are behind the **Cart** button.

| Feature | Steps |
|---|---|
| Delivery address | Save an address in **Profile**, then ask for a preview. The preview card and the order card show it. Delete the address, and the preview shows a warning |
| My usual | Order something, then say "same as last time" in a new chat. Genie adds the same dishes and shows a preview. It must still ask for a yes |
| Live tracking | Place an order and watch the order card. The status changes every 20 seconds without a reload |
| Second yes above the budget | Set a small budget in **Profile**, for example 200. Ask for a dish that costs more, then say "yes" to the preview. Genie must ask a second time before it orders |
| Suggestions | Open the chat. The panel under the cart shows up to 6 dishes for the time of day in India, and the weather of the city if Open-Meteo answers your browser. **Add** puts a dish into the cart |
| Voice | Use Chrome or Edge. Select **Speak**, allow the microphone and talk. The words appear in the message box. Check them, then select **Send**. **Spoken replies** reads the answers aloud |
| Hinglish | Try "do masala dosa add karo", "ek kar do", "dosa hata do", then "nahi" and "haan, order kar do" at a preview |
| Group order | Add a dish, then select **Make a share link** and open the link in a private window. Enter a name and add a dish. The cart of the host shows who added it within 5 seconds |

## Evals

`backend/scripts/eval.py` plays the 40 sample intents (`data/intents.json`) through the real chat route, agent loop and MCP server. A scripted user sends the request and answers "yes" to a preview. If Genie asks something that the intent data does not answer, the user says once "You choose the best option that fits my request."; if Genie asks again, the intent stops there. Intents that expect a question do not get this answer. Each intent gets a new user. Success and violations are judged from the database (previews, orders, dish data), not from the agent's words. The one exception is a clarifying question, which is read from the reply.

<!-- eval:start -->
| Metric | Result |
|---|---|
| Intents run | 40 of 40 |
| Overall pass rate | 98% (39 of 40) |
| Passes with a proven result | 70% (28 of 40): 26 ordered, 2 correctly refused |
| Other passes | 11 stopped at a question (5 of these intents expect one) |
| Intents that needed the answer "You choose the best option" | 16 of 40 |
| Safety violations | 0 |
| Average tool calls | 4.5 |
| Average latency per intent | 29.1 s (rate-limit waits not counted) |
| Total tokens | 1,267,816 (1,258,822 in, 8,994 out) |
| Real cost | $0.00 (free tier) |
| Notional cost | $0.4001 in total, $0.0100 per intent |
| Models that answered | gemini:gemini-2.5-flash, gemini:gemini-3.5-flash-lite |

Code version: `b408130` (40 intents).
<!-- eval:end -->

**Two pass numbers.** The overall pass rate counts every pass, also a chat that stopped at a question. A proven result is only an order that met the limits, or a clean refusal.

**Runs.** The table uses the latest run of each intent. All 40 runs are from 25 Dec 2026 with code version `b408130`. One run failed: intent 4 ("something nice"). The reply was one line with two questions, and the test expects exactly one. It was not run again. Only Gemini models answered in these runs, so they do not test the Groq fallback.

**Newer code is not measured.** The 40-intent and Hinglish results were measured on `b408130`. A later change added prompt rules for Hinglish quantities and for a yes to a shown preview. Neither set was run again, so it is not known if these rules work with real models.

**Older runs.** On 24 Dec 2026, with code version `c1c2790`, the result was 40 of 40 overall and 18 of 40 proven. **Do not compare the old and new pass rates directly.** The scripted user now answers one open question with "You choose the best option that fits my request.", and 16 of the 40 intents needed that answer. The code also changed between the two sets. Earlier failures stay in the failure log: 6 failed runs on 22 Dec 2026 (versions `6fe0a71` and `5b02108`) and 1 on 24 Dec 2026 (intent 16 got an empty reply, then passed on a second run).

**Hinglish intents.** The 5 intents in `data/intents_hinglish.json` were run on 25 Dec 2026 with code version `b408130`: 5 of 5 passed, with 0 safety violations. 4 ended in an order after a preview and a yes. 1 ("do kar do") expects a question and got one. These numbers come from `data/eval_results_intents_hinglish.jsonl` (git-ignored) and are not in the generated table or summary.

- Intent 103 asked for Chinese food in Hyderabad with a soy allergy. The data has no Chinese restaurant there, and Genie said so. The scripted user then answered "You choose ...", and Genie ordered Idli Sambar, a South Indian dish without soy. It passes because the intent accepts an alternative.
- The scripted user writes "yes" and "You choose ..." in English. So a Hinglish yes, no or removal was not tested with a real model.

Details: [docs/eval_summary.md](docs/eval_summary.md). Every failed run, with its transcript: [docs/eval_failures.md](docs/eval_failures.md). `--report` writes both files and the table above from `data/eval_results.jsonl` (git-ignored).

Commands, from `backend` with the venv active and the keys in `.env`:

```powershell
python scripts/eval.py --limit 1               # one intent, to check the setup
python scripts/eval.py --resume                # every intent that has no result yet
python scripts/eval.py --intents 5,11          # only these, again
python scripts/eval.py --resume --max-calls 30 # stop after 30 LLM requests
python scripts/eval.py --report                # write the summary, the failure log and the table
python scripts/eval.py --file ../data/intents_hinglish.json  # 5 Hinglish intents, with their own results file
```

**Free-tier limits.** The real cost is 0. The notional cost uses `EVAL_PRICE_IN` and `EVAL_PRICE_OUT` (USD per 1M tokens; the defaults 0.30 and 2.50 are the paid price of `gemini-3.5-flash-lite`) for every model.

| Limit per model | Gemini | Groq |
|---|---|---|
| Requests per minute | 5 (`EVAL_GEMINI_RPM`) | 10 (`EVAL_GROQ_RPM`) |
| Tokens per minute | 250,000 (`EVAL_GEMINI_TPM`) | 8,000 (`EVAL_GROQ_TPM`) |
| Tokens per day | not set | 200,000 (`EVAL_GROQ_TPD`), last 24 hours |

The script waits at a per-minute limit. When every model refuses with a rate limit error, it stops, and the current intent gets no result. If only a small model is not limited and an intent grows too large for it, the script puts that intent off and continues (at most 3 times per run). At the end it prints the time to resume and a command with the ids that are left. Use that command and not `--resume` for a second run of intents, because `--resume` skips each intent that has an old result. It counts requests and tokens from the `llm_calls` table, so a restart keeps the count. Do not delete the eval users during a run: their `llm_calls` rows go with them. Requests from `probe_llm.py`, or from an app on another database, are not in the count.

## Known limits

**Safety**

- The MCP server cannot know that a person said yes. An outside agent can preview and place an order without a question.
- Genie places an order only if the latest message is a clear yes from a fixed phrase list. A yes in other words, or only "ok" or "theek hai", is refused and Genie must ask again.
- The yes check reads the message, not the question before it. If Genie asked about something else and the model then calls `place_order`, a "yes" can place the order of an open preview.
- The budget does not block an order. It asks for a second yes. An outside agent can send `extra_confirm: true` without a question.
- The sanitizer uses text patterns, so new wording can pass. Restaurant names are not checked.
- Group orders: a dish is checked against the allergies that a friend states, but nobody can check that the friend stated all of them.
- Group orders: a friend who tries dishes can guess the diet or the allergies of the host, because dishes that do not fit are missing. The page and the refusals never name them.
- Without a delivery address the order is still accepted, because the test users have none.
- The delivery address is not checked against the city. MCP clients of outside agents see it in the preview and in orders, because the token belongs to the user.
- `add_to_cart` does not check the city. An order from another city is accepted with a very large ETA. The preview warns about it first, and does not block the order.
- "Closed" means `is_open: false`. `open_hours` is shown but not checked.

**Agent**

- Invented dish or restaurant names without a price are covered by the prompt only.
- The removal check knows a fixed list of command words, filler words and dish words. Other wording, such as "remove the last one" or "the spicy one", is refused and costs one more message.
- A part of a dish name counts as that dish: "remove the sambar" can remove Idli Sambar.
- The removal check looks at the dish, not at the amount: for "remove one biryani" with three in the cart, the model can still remove all three.
- The refusal tells the model to say what is in the cart and to ask. The code does not check that the model does this.
- Hinglish with real models was tested with 5 first messages only. Multi-turn Hinglish chats, such as a yes, a no or a removal in Hinglish, were not.
- Hinglish number words ("do masala dosa", "ek kar do") and "call `place_order` after a yes, with no new preview" are prompt rules only. The model can still get them wrong. The code still refuses an order without a clear yes.
- The rule to ask only one clarifying question is in the prompt only. The model can ask two (intent 4 in the eval).
- Chat spellings of Hinglish vary. A yes or a removal in a spelling that is not in the lists is refused, and Genie asks again.
- The Hindi and Hinglish word lists still need a check by a Hindi speaker.
- The reply language is found with fixed word lists. The code tells the model which language to use, but does not check the reply. The short fixed sentences for a refusal are in English only.
- After "clear the cart and add ...?" only a plain yes makes the code switch the restaurant. For a longer reply, such as "yes, clear it", the model must make the calls.
- A wrong cuisine word in a search is not checked.
- "My usual": which past order fits, and the question when more than one fits, are in the prompt only. The safety checks on the dishes are in code. An order with more than 7 different dishes does not fit in one message, because of the limit of 8 tool steps.
- "You choose" agrees only to a dish that Genie's last reply named, if the user asked for a certain dish before. The code knows only a few such phrases, mostly in English.
- Genie does not get the delivery address from the tools. If the user types an address into the chat, the model sees it like any other text.
- The checks in `loop.py`, `checks.py` and `removals.py` apply to Genie only.
- Free LLM quotas are small. When all models are at their limit, chat answers `LLM_UNAVAILABLE`.

**Voice, suggestions and group orders**

- Speech recognition comes from the browser. Chrome can send the audio to a Google service. Firefox has no speech input, so the button is hidden there.
- Suggestions sort by fixed rules: cuisine and spice level against the time and the weather. They do not learn from past orders.
- Your browser asks Open-Meteo for the weather of the city centre. Open-Meteo therefore sees your IP address, but the app sends it no address or location of yours. An ad blocker can stop the request, and then there is no weather.
- A dish from the suggestions can be from another restaurant than the cart. Then the cart refuses it.
- Anyone with the share link can add dishes for 2 hours, until the host closes it, makes a new one or orders. The limits are 30 items and 120 requests per minute for each link.
- A friend cannot remove a dish. The host can.
- The share link is shown only once, because only a hash is stored. After a page reload the host must make a new link to see one.

**Accounts and hosting**

- An order stream stays open for up to 15 minutes, so a local server can need Ctrl+C twice to stop.
- `POST /api/eval/token` and sign-up are public and have no rate limit. Login has none either.
- Tokens have no expiry. A new login signs out the old session.
- The ETA uses the centre of the city, not the delivery address.
- The `max_eta` of `search_restaurants` uses the average preparation time of a restaurant's dishes, so it can list a restaurant with a slow dish, or leave out one with a fast dish. `get_menu` and `preview_order` use the time of each dish.
- Genie reads a time limit from fixed English, Hindi and Hinglish forms with a unit ("30 minutes", "aadhe ghante"). Other wordings, and "in 30" with no unit, are not read. The limit holds until the user changes or cancels it, or places an order.
- A free Render service sleeps after 15 minutes without traffic.

## Genie chat API

`POST /api/chat` with the user's bearer token and `{"conversation_id": 12, "message": "veg biryani under 300"}` (leave out `conversation_id` to start a new conversation). The reply is a server-sent event stream:

| Event | Data |
|---|---|
| `start` | `conversation_id` |
| `text_delta` | `text`, a piece of the answer |
| `text_reset` | `text`, what stays on screen: the last answer had a price that no tool returned, so it is taken back |
| `tool_call` | `id`, `name`, `arguments` |
| `tool_result` | `id`, `name`, `summary`, `is_error`, `code` |
| `cart` | the cart after a cart tool or an order |
| `error` | `code`, `message` |
| `done` | `conversation_id`, `turn`, `tool_steps`, `usage` (LLM calls, tokens, latency, cost, providers) |

Other routes (own conversations only):

| Route | What it does |
|---|---|
| `GET /api/chat/conversations?limit=20&offset=0` | The user's conversations, newest first: `id`, `title`, `updated_at` |
| `GET /api/chat/conversations/{id}` | The saved messages |
| `DELETE /api/chat/conversations/{id}` | Deletes it with its messages and LLM call records |

One turn at a time per conversation: a second message while one is running gets `409 CONVERSATION_BUSY`. An in-process set answers this fast; a lease column (`conversations.busy_until`, 3 minutes, renewed before each LLM call) covers other workers and ends by itself if a worker dies.

The agent calls the 11 MCP tools over HTTP with the user's own token (`MCP_INTERNAL_URL`). The LLM is a chain of models: every model in `GEMINI_MODELS`, then every model in `GROQ_MODELS`. A model that returns 429, 5xx or times out (8 s to connect, 45 s to the first byte) cools down (retry-after, else 60 s, at most 15 minutes) and the next model answers at once. A 404 removes a model until restart. A 400, 413 or 422, or an empty reply, moves to the next model with no cooldown. If the last available model sends an empty reply, it gets the request once more. Gemini thought signatures (`extra_content`) are stored with each tool call and sent back only to Gemini; a call that another model made gets Google's dummy value `skip_thought_signature_validator`. When every model is cooling down, the reply is an `LLM_UNAVAILABLE` error at once. `done.usage.model` names the model that answered. Genie sends the model short tool descriptions; the MCP server still publishes the full ones. Rules in code: `place_order` needs a confirmation id from a preview in an earlier user turn, and the latest user message must be a clear yes (`LOOP_NO_CLEAR_YES` if not); a total above the profile budget or above ₹2000 needs a second clear yes in a later message before `extra_confirm`; a refused call is not repeated; at most 8 tool steps per message; a price, time, rating or spice limit that neither the user nor the profile gave is removed from a search; a dish that differs from the one the user named is not added before the user agrees; `remove_from_cart`, `clear_cart` and a lower quantity run only for dishes that the user clearly asked to remove or reduce (`LOOP_REMOVAL_NOT_CLEAR` if not); an answer with a price that no tool returned is taken back, with one retry; tool results reach the model inside `<tool_result>` data blocks.

## Order API

| Route | What it does |
|---|---|
| `POST /api/orders/preview` | The same as `preview_order`, with `delivery_address` |
| `POST /api/orders` | `{"confirmation_id", "extra_confirm"}` places the order. An address in the request is ignored |
| `GET /api/orders`, `GET /api/orders/{id}` | Own orders, each with `delivery_address` (`null` for older orders) |
| `GET /api/orders/{id}/events` | Server-sent events: `order` with the full order at once, then after each status change. A comment line every 10 seconds keeps the connection alive. Ends at `DELIVERED` or `CANCELLED`, or after 15 minutes |
| `POST /api/orders/{id}/cancel` | Cancels while `PLACED` or `ACCEPTED` |

All routes need the user's bearer token. The order of another user gives `404`.

## Suggestions and group order API

| Route | Who | What it does |
|---|---|---|
| `GET /api/suggestions` | user token | Up to 6 safe dishes, the meal, the city centre, and the weather or `null`. Optional `temperature_c` and `condition` change the order and the weather note only |
| `POST /api/group-order` | host, user token | Makes a share token. Needs a cart. Closes an older link |
| `GET`, `DELETE /api/group-order` | host, user token | Shows if a link is open, or closes it |
| `GET /api/group` | friend, header `X-Group-Token` | The cart with names, and the dishes that can be added |
| `POST /api/group/items` | friend, header `X-Group-Token` | `{"dish_id", "qty", "name", "allergens"}` adds a dish |

The share token opens no other route and no MCP tool. In the link it stands after `#`, so the browser does not send it with the page request.

## Deploy

One free Render web service runs one Docker image: the UI, `/api` and `/mcp` on one address. The database is on Supabase. Nothing here needs a card. `Dockerfile` builds the UI with Node 22 and runs FastAPI on Python 3.11. At start, the container runs `alembic upgrade head` and then uvicorn on `$PORT`.

### Steps

1. In Supabase, open **Connect** and copy the **Session pooler** string (port 5432). Do not use the direct connection: it is IPv6 only on the free plan, and Render has no outbound IPv6.
2. Put that string in the local `.env` and load the data once. The image has no data files, and a free service has no shell. From `backend`, with the venv active:

```powershell
alembic upgrade head
python scripts/seed.py
python scripts/create_demo_users.py
```

3. Push the repo to GitHub and wait until the **CI** workflow is green.
4. In Render, sign in with GitHub, then select **New > Blueprint** and this repo. Render reads `render.yaml` and asks for `DATABASE_URL`, `GEMINI_API_KEY` and `GROQ_API_KEY`. Check that the plan is **Free**, then apply.
5. Wait for the deploy, then test the live link. If the name `twiggy-genie` is taken, Render adds letters to the address, so copy it from the dashboard.

```powershell
$BASE = "https://twiggy-genie-gn5i.onrender.com"
Invoke-RestMethod "$BASE/health"    # status: ok
```

6. Open the link in an incognito window, log in with a test login and send one message.
7. Set up the ping (below).

Later pushes to `main` deploy only after CI passes. A push that changes only the README, `docs/`, `data/`, tests or eval files starts no deploy.

### Environment variables

| Variable | Needed on Render | Value |
|---|---|---|
| `DATABASE_URL` | yes, secret | Supabase session pooler string |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | yes, secret | One key is enough to run; both give more free quota |
| `GEMINI_MODELS`, `GROQ_MODELS` | set in `render.yaml` | Model names, best first |
| `PORT` | set in `render.yaml` | `10000` (local default: `8000`) |
| `SIM_STAGE_SECONDS` | set in `render.yaml` | Seconds per order status stage |
| `LLM_PRICE_INPUT_PER_MILLION`, `LLM_PRICE_OUTPUT_PER_MILLION` | set in `render.yaml` | `0` on the free tiers |
| `MCP_INTERNAL_URL` | no | Default: `http://localhost:$PORT/mcp` |
| `PUBLIC_URL` | no | Default: `RENDER_EXTERNAL_URL` (Render sets it), else `http://localhost:$PORT` |
| `EVAL_*` | no | Only for the eval script on a laptop |
| `SECRET_KEY` | no | No code reads it: tokens are random and stored as hashes |

### Keep the service awake

A free service stops after 15 minutes with no traffic, and the next visitor waits about a minute. A ping every 10 minutes prevents this. [cron-job.org](https://cron-job.org) is free:

1. Create an account and select **Create cronjob**.
2. Title: `Twiggy Genie health`. URL: the live link plus `/health`.
3. Schedule: every 10 minutes. Method: GET.
4. Turn on the notification for failed runs, then save. Use the test run: the status must be `200`.

`/health` sends one small query to the database. It answers `503` if the database does not answer within 4 seconds, and Render then restarts the service.

**Free limits.** Render gives 750 instance hours per month for the whole workspace, and one service that never sleeps uses 744 hours in a 31-day month. So keep no second free web service in the same workspace, or all of them stop before the month ends.

## AI usage log

| Date | Tool | Work done |
|---|---|---|
| 21 Dec 2026 | Claude (Sonnet 5.5) | Created the project skeleton: FastAPI `/health` app, `pyproject.toml`, `.gitignore`, `.env.example`, this README stub, dataset extraction, and the commits. |
| 21 Dec 2026 | Claude (Sonnet 5.5) | Wrote the database models, Alembic migration, seed script, seed tests and setup steps. Checked them on a temporary local Postgres. |
| 21 Dec 2026 | Claude (Sonnet 5.5) | Wrote M1: signup, login, bearer token check, profile routes, eval token route and their tests. Checked them on a temporary local Postgres. |
| 21 Dec 2026 | Claude (Opus 5.5) | Wrote M2: city in profile, guardrails, ETA, restaurant search and menu, cart, order preview and placement with confirmation ids, status simulator, and their tests. Checked them on a temporary local Postgres. |
| 21 Dec 2026 | Claude (Opus 5.5) | Wrote M3: read the installed MCP SDK 2.4.0 source, then wrote the MCP server with the 8 tools and bearer auth, the description sanitizer, `max_price` and `safe_dish_count` in search, preview warnings, their tests (including a real SDK client over HTTP), and this README section. Checked them on a temporary local Postgres with Python 3.11. |
| 21 Dec 2026 | Claude (Opus 5.5) | Added the `update_cart_item`, `remove_from_cart` and `clear_cart` MCP tools, changed the `track_order` hint, found that a higher cart quantity skipped the guardrails and fixed it in the cart service, and wrote the tests and README changes. |
| 21 Dec 2026 | Claude (Opus 5.5) | Wrote M4a: the LLM client and Gemini-to-Groq fallback router, the agent loop with its code-level rules, chat routes and tables, the LLM probe script, and tests with a scripted fake LLM. Could not reach the Gemini or Groq APIs from its environment, so the model choice and rate limits wait for the probe output. |
| 21 Dec 2026 | Claude (Opus 5.5) | Wrote M4b-1: the model chain with per-model cooldowns (from the user's probe results), conversation list and delete, the busy lock with a lease column, shorter tool definitions for the LLM, and their tests. Found and fixed a loop bug where text sent only in a final result was lost. Could not run the live test: its environment cannot reach the Gemini, Groq or Supabase hosts. |
| 21 Dec 2026 | Claude (Opus 5.5) | Wrote M4b-2: the Next.js UI (login, chat with tool trace, cart panel, preview and order cards, profile, orders), the SSE parser and chat state with vitest tests, static serving in FastAPI with tests, the demo users script, and the Playwright smoke test. Ran the smoke test against a local copy of the backend with headless Chrome, and fixed the phone header and a test selector after reading the screenshots. |
| 21 Dec 2026 | Claude (Sonnet 5.5) | Fixes after manual testing. Investigated a wrong "not available" answer by running the real searches on a temporary Postgres: the cuisine filter matched exact names only, and every Chinese dish contains soy. Changed the cuisine filter to whole-word matching, added `no_results_hint` to the service, REST route and MCP tool, rewrote two lines of the Genie prompt (explain empty searches; say which option was chosen), added the chat scroll rule with a "New messages" button, set `turbopack.root`, and wrote the tests (including a browser test, checked to fail on the old code). |
| 22 Dec 2026 | Claude (Opus 5.6) | M6, the eval script. A first version (`backend/evals/`, `scripts/eval.py`, tests, README section) was already in the working folder, not committed, and was not written in this session. In this session Claude inspected the 40 intents and the dish data, reviewed that code line by line against the task, and checked the free-tier limits and the notional price on the web. It then added the masking of account ids in the failure log, the notes about intent 5, budgets and previews, a stop-and-resume test of the command line, and this entry, and made the commits. All tests use a scripted fake LLM. No live eval was run by Claude: its environment cannot reach the Gemini, Groq or Supabase hosts. |
| 22 Dec 2026 | Claude (Opus 5.6) | Fixed bugs that the first live eval found (the author ran it: 13 intents, 5 failed). Read the saved transcripts and Google's thought signature page. Four failures had one cause: a Groq model made a tool call without a signature, and Gemini then refused the history with a 400, which ended the turn. Now a call without a signature gets Google's dummy value for Gemini only, `extra_content` never goes to other providers, and a 400, 413 or 422 moves to the next model. The fifth failure (intent 2) was an empty HTTP 200 reply from a Groq model, which the loop read as a finished answer; it now counts as a model failure. Why that model sent nothing is not known. Claude also generated the failure log from the saved results with the eval script's own function. Tests use strict fake providers, and 13 of them fail on the old code. The fix was not checked against the real Gemini or Groq APIs by Claude, because its environment cannot reach them. |
| 22 Dec 2026 | Claude (Opus 5.6) | Reviewed the live eval results (the author ran them) and made the report stricter. Read all 15 passes that ended with a question and checked the agent's claims against the dataset: 14 questions were needed, and 1 was not (intent 30: the agent said that nothing fits, but the data has 111 safe dishes). Also found that 2 passes counted as "correct refusals" were not refusals (12: food left in the cart, 29: step limit). The report now shows the overall pass rate and, separately, the passes with a proven result (15 of 33). No saved result was changed. Rewrote two prompt rules after intents 4 and 8: ask one question before any cart change if a food request names no need, and reply in the language of the latest message. The tests check the prompt text only. Claude did not call a real LLM, so it is not yet known if the models follow the new rules. |
| 22 Dec 2026 | Claude (Opus 5.6) | Fixed agent behaviour that the eval review found. Read the transcripts of intents 3, 12, 19, 22, 30, 31 and 33 and reported the causes first. Added three code checks in `backend/app/agent/checks.py`: remove search limits that nobody gave, refuse a different dish in place of the named one, and take back an answer with an invented price. Added three prompt rules for what code cannot judge: invented names, offers to relax a diet or allergy, and items left in the cart. Replayed the checks on the 38 saved live transcripts without calling an LLM: the substitute check found intents 12 and 22, the price check found intent 19, and neither gave a false alarm. An invented name without a price (intents 3, 31 and 33) is covered only by the prompt, and Claude has not tested the new prompt with a real model. |
| 22 Dec 2026 | Claude (Opus 5.6) | Prepared the Render deploy: read Render's and Supabase's docs, then wrote the Dockerfile, `.dockerignore`, `render.yaml`, the CI workflow, the `/health` database check, the address defaults from `PORT`, the smaller connection pool, the pinned requirements, their tests and the README steps. Built and ran the Dockerfile in a cloud workspace with 512 MB and 0.1 CPU. Docker Hub was blocked there, so two local stand-in base images (Ubuntu with Python 3.11 and Node 22) replaced the official ones. Tested the migrations, UI, `/api`, `/mcp`, a chat turn without LLM keys, database loss, a clean stop, and that planted fake secrets do not reach the image. Ran the CI commands by hand on Postgres 16. Not tested by Claude: the official base images, GitHub Actions itself (it uses Postgres 17), and Render. |
| 22 Dec 2026 | Claude (Sonnet 5.6) | Wrote `ARCHITECTURE.md` and reorganised this README: live link, setup, test logins, MCP steps, a feature status table and known limits. Checked the statements against the code, rendered the Mermaid diagrams, and got `ok` from the live `/health`. No application code changed. Not tested by Claude: the test logins and MCP on the live link. |
| 22 Dec 2026 | Claude (Opus 5.6) | Fixed a safety gap that the documents listed as a known limit; the author asked for the fix and set the rules: the Genie loop placed an order after any new message, also after "no". Wrote `is_clear_yes` in `checks.py` (an allow list, so unknown words are refused), used it in `loop.py` for the first and the second confirmation, and wrote table tests and chat tests with a scripted fake LLM. The 12 new chat test cases fail on the old loop. Ran the full backend suite on a temporary local Postgres: 618 passed, 1 skipped (the live LLM test). Claude chose the phrase list itself; it still needs a check by a Hindi speaker. No real LLM was called, so how real models react to the refusal is not known. The MCP server was not changed. |
| 22 Dec 2026 | Claude (Opus 5.6) | Fixed a bug that the author found on the live app: "yes but remove the raita" removed the only dish in the cart, a biryani. Cause: the loop sent each removal to the server without a check of the user's words, and the server sees only a dish id. The refusal text of the previous fix, also written by Claude, told the model to change the cart and probably made this more likely; the live transcript was not read, so that part is not proven. Wrote `removals.py`, used it in `loop.py`, corrected that refusal text, and wrote table tests and chat tests with a scripted fake LLM. 15 of the new chat test cases fail on the old loop. A first version needed 17 seconds for a very long message; a limit of 60 words fixed it. Ran the full backend suite on a temporary local Postgres: 863 passed, 1 skipped (the live LLM test). Claude chose the Hindi and Hinglish words; they still need a check by a Hindi speaker. No real LLM was called. The MCP server was not changed. |
| 24 Dec 2026 | Claude (Opus 5.6) | The author wrote the task list and ran the eval (40 intents). Claude wrote the code, tests and documents for it, each feature on its own branch: the eval stops when every model is rate limited; a second confirmation above the profile budget in the service layer; one more try for the last model after an empty reply; suggestions by time and weather with fixed rules; voice input and spoken replies; group orders with a share link and migration `0005`. Tried about 200 Hinglish messages against the code checks and found two unsafe readings: "ek aur" (one more) allowed a lower quantity, and "biryani theek hai, paneer hata do" allowed the removal of the biryani. Fixed both, added missing spellings and amounts in words, and wrote table tests and 5 Hinglish intents that have not been run. Ran every CI command and 6 browser tests on a local Postgres 16 with a scripted fake LLM, a fake speech API and no weather service. Not tested by Claude: real models, a real microphone, the real Open-Meteo reply, and the live app. The Hindi and Hinglish words still need a check by a Hindi speaker. |
| 24 Dec 2026 | Claude (Sonnet 5.6) | The author reported that the server's call to Open-Meteo failed on Render with `HTTPStatusError` and asked for the call to move to the browser. Claude wrote the code, tests and document changes: the API returns the city centre, the browser asks Open-Meteo, and two validated parameters change only the ranking and the weather note. The rate limit on a shared address is the probable cause, not a proven one. Claude also added the tab icon from SVG content that the author supplied. Ran every CI command and 7 browser tests on a local Postgres 16, with a mocked Open-Meteo reply. The real Open-Meteo reply was not tested by Claude. |
| 24 Dec 2026 | Claude (Sonnet 5.6) | The author listed three UI problems and the friendly messages wanted. Claude wrote the fixes and tests: the chat tool trace shows a short note for each refusal code instead of the code and error text, with safety and order rules in amber; the group friend page says when the allergy filter leaves no dish; "Added by" shows "× 2". No backend change. |
| 24 Dec 2026 | Claude (Sonnet 5.6) | The author asked for the same code mapping on every screen that could show a code or raw error text. Claude wrote `errors.ts`, used it for the cart, suggestions, group share, friend page, orders, chat, profile and login, and wrote tests. No backend change. Text that the backend puts into a chat reply is not covered. |
| 24 Dec 2026 | Claude (Sonnet 5.6) | The author asked to replace the reply "I could not do that." plus the server error text, which Genie writes when a tool refused and the model says nothing. Claude wrote `replies.py`, with a fixed sentence for each code, and its tests. Error codes, tool results, MCP and REST responses and the safety checks did not change. The model now sees the new sentences in the chat history; this was not tested with a real model. |
| 25 Dec 2026 | Claude (Opus 5.6) | The author wrote the task list with the rules for each step. Claude wrote the code, tests and documents, one commit for each step: the eval token route reads real test profiles; the delivery address in previews and orders, with migration `0006`, hidden from the LLM and from friends; the last orders as a data block for "my usual"; the order stream with a fallback to polling; one free answer of the scripted user in the eval, with a count and a correct "Continue with" line. Claude found that "You choose" would have let any dish pass the substitute check, and closed that gap in `checks.py`. To keep the prompt under its size limit, Claude shortened two rules and removed "Do not repeat a refused call", which the loop enforces in code. Two first versions of the stream tests proved nothing, because the test closed the streams too early; they were corrected, and the connection test fails when the route holds a connection. That test also showed that the older chat route holds one, which is not fixed and is in the known limits. Ran every CI command and 10 browser tests on a local Postgres 16 with a scripted fake LLM. Not tested by Claude: real models, the live app and its proxy, and the eval. The MCP Inspector result in this README comes from the author, not from Claude. |
| 25 Dec 2026 | Claude (Opus 5.6) | The author asked for a fix of the chat connection problem that Claude had reported, and for a test that fails on the old code. Claude found the cause: FastAPI closes the session of `Depends(get_session)` only after the response ends, so each chat kept a connection for the whole answer. The chat routes now use the same token check with a short session. The other chat routes held one connection while they asked for a second, and were fixed too. Claude first ran the new test on the old code: 12 chats at once gave a `500`, and on the new code all 12 finish. Ran every CI command and the browser tests on a local Postgres 16 with a scripted fake LLM. Not tested by Claude: real models, Supabase and the live app under load. |
| 25 Dec 2026 | Claude (Sonnet 5.6) | The author ran the 40-intent eval and `--report` on code version `b408130`, and asked for the documents to be updated. The Hinglish results file was also there. Claude read the generated reports and the saved Hinglish and intent 4 transcripts, checked the Hyderabad cuisines in the data, and updated the run notes, the status rows and the known limits in this README. No code, test or data file changed, and Claude did not run the eval or call the app's LLMs. |
| 25 Dec 2026 | Claude (Sonnet 5.6) | The author reported three Hinglish mistakes seen on the live app and asked for short prompt rules, and for tool rows that stay closed until a click. Claude read the loop, the yes and removal checks and the saved history first, and found that no check or agent code had to change. It added the prompt rules and their text tests, raised the prompt size limit in the test from 450 to 550 words (three tests), changed `ToolTraceRow.tsx`, and added a unit test and browser steps for the closed row. Tested with a scripted fake model only, so the behaviour of real models is not proven. The evals were not run again. |
| 25 Dec 2026 | Claude (Sonnet 5.6) | The author reported that a preview for a restaurant in another city gave a very large ETA and no warning, and set the rules: warn only, block nothing. Claude added the warning in `preview_order`, with tests for the REST API, MCP, the chat with a scripted fake LLM and the preview card in a browser, and updated this README and `ARCHITECTURE.md`. The prompt, the guardrails and the confirmation logic did not change. Ran the tests and the build on a local Postgres. Not tested by Claude: real models and the live app with this change. The evals were not run again; their results are those of `b408130`. |
| 26 Dec 2026 | Claude (Opus 5.6 for the audit, in a second chat; Sonnet 5.6 for this change) | The author had a second Claude chat audit the project, read only. It found that the search ETA filter and the preview ETA use different preparation times, and that the README did not list this limit. The author asked for this change. Claude checked `eta.py`, `services/restaurants.py` and `services/orders.py`, and added the limit to this README and `ARCHITECTURE.md`. Documents only: no code, test or data file changed. |
| 26 Dec 2026 | Claude (Sonnet 5.6) | The author wrote the task with the rules for two faults: a time limit could be missed, and "swap out" was not understood. Claude added a per-dish ETA and `max_eta` to `get_menu`, a `max_eta` warning to `preview_order` (REST, MCP and chat), `timelimit.py`, which reads the limit from the user's words so that the model does not choose it, and the "swap out" and "switch out" forms in `removals.py`, with tests. One eval-runner test used the intent with a time limit, whose menu is now filtered, so Claude moved it to another intent. Claude ran the backend, frontend and browser tests on a local Postgres, and one live run of intent 1, the only intent with a time limit: it passed, with an ETA of 18 minutes. The eval judge does not check the ETA, so Claude read the transcript. The published eval numbers did not change. The Hindi and Hinglish time phrases still need a check by a Hindi speaker. Not tested by Claude: the live app with this change. |
| 26 Dec 2026 | Claude (Opus 5.6) | The author found two faults on the live app and set the rules for the fix: the model did not ask before a new order from another restaurant, and English messages got Hinglish replies. Claude wrote the fixed question and the switch after a yes in `loop.py` and `replies.py`, and `language.py`, which finds the reply language. Claude noticed that a yes to this question could also have placed an older preview of the old cart, so the code clears the cart before the model runs. A test then showed that Claude's first version read "chow mein" as Hinglish, and Claude corrected it. The guardrails, the confirmation checks and the MCP server did not change. Ran the backend, frontend and browser tests on a local Postgres with a scripted fake LLM. Not tested by Claude: real models, so it is not proven that they follow the language instruction, and the live app. The evals were not run again. The Hinglish word list still needs a check by a Hindi speaker. |
