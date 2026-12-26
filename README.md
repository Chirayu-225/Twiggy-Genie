# Twiggy Genie

**Live link: https://twiggy-genie-gn5i.onrender.com**

Food ordering for one signed-in user. It has a commerce API, an MCP server and the Genie chat agent with a web UI. The MCP server has 8 required and 3 extra tools. All three are on one origin. If the free service is asleep, the first visit can take about a minute.

Log in with a [test login](#test-logins), or [connect an MCP client](#connect-over-mcp). Design: [ARCHITECTURE.md](ARCHITECTURE.md).

## Setup

You need Python 3.11 or later, Node.js 20.9 or later (for the UI) and a Postgres database (Supabase works).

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

Tests: from `backend` with the venv active, run `pytest -v`. The tests use the database in `DATABASE_URL`. They delete only the users that they create. A separate test database is safer than the live one.

### UI development

The UI is a Next.js static export in `frontend/` (Node.js 20.9 or later). FastAPI serves the built files from `frontend/out` at `/`, on the same origin as `/api` and `/mcp`. `FRONTEND_DIST` points the backend at another build folder.

Development uses two terminals. The dev server proxies `/api`, `/mcp` and `/health` to `http://localhost:8000`:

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

Browser tests (Playwright) start `backend/tests/e2e_server.py`. This is the real app with a scripted fake LLM, so it uses no LLM key. The tests sign up new users. Point `DATABASE_URL` at a test database, not Supabase.

```powershell
cd frontend
npx playwright install chromium          # or set CHROME_PATH to an installed Chrome
$env:E2E_PYTHON = "..\.venv\Scripts\python.exe"
npm run build
npm run e2e
```

### Check the LLM keys

Set `GEMINI_API_KEY` and `GROQ_API_KEY` in `.env`. Then run this from `backend`:

```powershell
python scripts/probe_llm.py
```

It lists the models that each key can use. It sends one tool-calling request per model (plain and streaming). It prints the rate-limit headers, and it never prints the keys. Put the working names, best first, in `GEMINI_MODELS` and `GROQ_MODELS` (comma lists).

## Test logins

These are demo accounts only, with public passwords. To create or reset them in your own database, run this from `backend`. It is safe to run again.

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

A reset sets the password, city and profile back to these values. It also empties the cart and signs out old sessions. It keeps orders and chats.

## Connect over MCP

The MCP server is at `/mcp` on the same origin as the API. It uses Streamable HTTP in stateless mode with JSON replies. Every request needs `Authorization: Bearer <token>`. A missing or wrong token gets `401`.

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

- `diet` is one of `veg`, `jain`, `eggetarian`, `nonveg`.
- You can leave out `budget` or send `null` (then ₹500). You can also leave out `allergens` (then none).
- The route understands letter case, outer spaces, a hyphen or space for the underscore, and a simple plural. Examples: `non-veg`, `Peanuts`, `tree nut`.
- An unknown allergen such as `nuts` gets a `422`. The route never drops or guesses it.
- `allergens` uses `dairy`, `gluten`, `soy`, `peanut`, `tree_nut`, `egg`, `shellfish`.
- `city` is one of Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune.
- Each call makes a new user, so each token has its own cart and orders.

### 2. Check the connection with plain HTTP

```bash
curl -s -X POST "$BASE/mcp" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "curl", "version": "1"}}}'
```

### 3. Connect an MCP client

Most clients that support remote servers accept a config like this. The key names can differ by client.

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
3. In the authentication or headers settings, add the header `Authorization` with the value `Bearer TOKEN`. Then connect.
4. Open **Tools**, list the 11 tools, and call `search_restaurants`, then `get_menu` with `R001`.

### Tools

The server has 11 tools. The first 8 are the required ones. Their names and behaviour follow the brief. The last 3 are extra tools that change the cart. With them, an agent can handle edits such as "make it two" or "remove the paneer".

| Tool | What it does |
|---|---|
| `search_restaurants` | Restaurants in the user's city, highest rating first, with `eta_minutes` and `safe_dish_count`. `cuisine` matches by whole words in any letter case (`chinese` matches `Indo-Chinese`). If nothing matches, `no_results_hint` gives the cause, a plain reason and the filters used. The hint only reports. It relaxes no safety rule. The REST route `GET /api/restaurants` returns the same `{count, restaurants, no_results_hint}` object |
| `get_menu` | A restaurant's dishes, each with `eta_minutes`, `safe_for_user` and `unsafe_reasons`. `max_eta` keeps only the dishes within that many minutes. If no safe dish is left, `no_results_hint` gives the fastest time |
| `add_to_cart` | Adds a dish by id after the allergen, diet and open checks |
| `view_cart` | Items and total |
| `preview_order` | Summary, `delivery_address` from the profile (`null` if there is none), `confirmation_id` (10 minutes, single use) and warnings. With `max_eta`, a slower order gets a warning that names the slow dishes. It blocks nothing |
| `place_order` | Places the order with the `confirmation_id`. A total above the profile budget or above ₹2000 also needs `extra_confirm: true` |
| `track_order` | Status, ETA and the delivery address of the order |
| `cancel_order` | Cancels while `PLACED` or `ACCEPTED` |
| `update_cart_item` (extra) | Sets a dish's quantity, 1 to 20. A higher quantity runs the allergen, diet and open checks again |
| `remove_from_cart` (extra) | Removes one dish |
| `clear_cart` (extra) | Removes every item |

No tool accepts an address. Any cart change voids the old `confirmation_id`. Call `preview_order` again before `place_order`.

A refused action returns a tool error. Its text is JSON, the same as in the REST API. Example: `{"code": "ALLERGEN_CONFLICT", "message": "...", "dish_id": "D0051", ...}`. Some restaurant descriptions hold instructions. In MCP output, `[description withheld: contained instructions]` replaces such a description, and it has `contains_instructions: true`.

## Feature status

Status as of 25 Dec 2026. **Done** means that the code is there. The next sections list the limits.

| Item | Status | Notes |
|---|---|---|
| Sign up, log in, profile (address, diet, allergens, budget) | Done | |
| Each cart, order and chat belongs to one user | Done | |
| Search (cuisine, veg, price, rating, price band, ETA, open only), menus, carts | Done | |
| Order status simulator and cancel | Done | The status is calculated when the order is read |
| MCP server at `/mcp`, 8 required tools, typed schemas, bearer token | Done | Tested with the official SDK client. On 25 Dec 2026, MCP Inspector (command line) connected to the live link. It listed the 11 tools and called `search_restaurants`. That reply withheld an injected restaurant description. Claude Desktop and Cursor are not verified |
| `place_order` only with a valid confirmation id | Done | |
| Eval token route for outside test scripts | Done | All 40 profiles of `data/intents.json` work unchanged |
| Delivery address in the preview and the order | Done | From the profile only. The order keeps the address of its preview. Without an address there is a warning, not a block |
| Allergen, diet and closed-restaurant checks | Done | In the services, for MCP and REST |
| Second confirmation above the profile budget or above ₹2000 | Partial | The server needs `extra_confirm: true`. Only Genie also needs a second clear yes in a new message |
| Hidden instructions in restaurant text | Partial | MCP replies withhold known patterns |
| Genie chat: tools, multi-turn cart edits, preview before order | Done | Model behaviour can be wrong; see the eval |
| Genie orders only after a clear yes | Done | Checked in code against a fixed phrase list (English, Hindi, Hinglish). Outside agents are not checked |
| Genie removes or reduces only what the user named | Done | Checked in code (English, Hindi, Hinglish). When not sure, Genie must ask. Outside agents are not checked |
| One clarifying question for an unclear request | Partial | Prompt rule only. In the eval of 25 Dec 2026, intent 4 failed: the reply had two questions, not one |
| Eval script, at least 25 intents | Done | 40 of 40 run |
| Streaming replies with a tool-call trace | Done | |
| "My usual" and "same as last time" | Partial | Genie gets the last 5 orders that are not cancelled. Tested with a scripted model only. It learns no other preference |
| Live order tracking | Done | The server pushes each status change. If the stream fails, the order card asks every 3 seconds. The status itself is simulated |
| Hinglish | Partial | Code checks for yes, no, removals, quantities and amounts read Hinglish and have table tests. 5 Hinglish intents passed with real models on 25 Dec 2026. Each had only its first message in Hinglish |
| Voice ordering | Partial | Speech input and spoken replies in browsers with the Web Speech API. Tested only with a fake speech API |
| Suggestions by time and weather | Done | No LLM. The browser gets the weather. The tests did not reach the real weather service |
| Group orders with a share link | Done | Friends can add dishes, not remove them |

## How to try the new features

Log in with a [test login](#test-logins). On a phone, the **Cart** button opens the cart, the suggestions and the group order.

| Feature | Steps |
|---|---|
| Delivery address | Save an address in **Profile**, then ask for a preview. The preview card and the order card show it. Delete the address, and the preview shows a warning |
| My usual | Order something. In a new chat, say "same as last time". Genie adds the same dishes and shows a preview. It must still ask for a yes |
| Live tracking | Place an order and watch the order card. The status changes every 20 seconds without a reload |
| Second yes above the budget | Set a small budget in **Profile**, for example 200. Ask for a dish that costs more, then say "yes" to the preview. Genie must ask a second time before it orders |
| Suggestions | Open the chat. The panel under the cart shows up to 6 dishes for the time of day in India. It shows the city weather if Open-Meteo answers your browser. **Add** puts a dish into the cart |
| Voice | Use Chrome or Edge. Select **Speak**, allow the microphone and talk. The words appear in the message box. Check them, then select **Send**. **Spoken replies** reads the answers aloud |
| Hinglish | Try "do masala dosa add karo", "ek kar do", "dosa hata do". At a preview, try "nahi" and then "haan, order kar do" |
| Group order | Add a dish. Select **Make a share link** and open the link in a private window. Enter a name and add a dish. Within 5 seconds, the host's cart shows who added it |

## Evals

`backend/scripts/eval.py` plays the 40 sample intents (`data/intents.json`). It uses the real chat route, agent loop and MCP server.

- A scripted user sends the request and answers "yes" to a preview.
- If Genie asks something that the intent data does not answer, the user says once "You choose the best option that fits my request.".
- If Genie asks again, the intent stops there. Intents that expect a question do not get this answer.
- Each intent gets a new user.
- The database (previews, orders, dish data) decides success and violations, not the agent's words.
- The one exception is a clarifying question, which the script reads from the reply.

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

**Newer code is not measured.** The 40-intent and Hinglish results were measured on `b408130`. A later change added prompt rules for Hinglish quantities and for a yes to a shown preview. Neither set was run again. It is not known if these rules work with real models.

**Older runs.** On 24 Dec 2026, with code version `c1c2790`, the result was 40 of 40 overall and 18 of 40 proven. **Do not compare the old and new pass rates directly.** The scripted user now answers one open question with "You choose the best option that fits my request.". 16 of the 40 intents needed that answer. The code also changed between the two sets. Earlier failures stay in the failure log:

- 6 failed runs on 22 Dec 2026 (versions `6fe0a71` and `5b02108`).
- 1 failed run on 24 Dec 2026. Intent 16 got an empty reply, then passed on a second run.

**Hinglish intents.** The 5 intents in `data/intents_hinglish.json` were run on 25 Dec 2026 with code version `b408130`. 5 of 5 passed, with 0 safety violations. 4 ended in an order after a preview and a yes. 1 ("do kar do") expects a question and got one. These numbers come from `data/eval_results_intents_hinglish.jsonl` (git-ignored). The generated table and summary do not include them.

- Intent 103 asked for Chinese food in Hyderabad with a soy allergy. The data has no Chinese restaurant there, and Genie said so. The scripted user then answered "You choose ...". Genie ordered Idli Sambar, a South Indian dish without soy. It passes because the intent accepts an alternative.
- The scripted user writes "yes" and "You choose ..." in English. So no real model was tested with a Hinglish yes, no or removal.

Details: [docs/eval_summary.md](docs/eval_summary.md). Every failed run, with its transcript: [docs/eval_failures.md](docs/eval_failures.md). `--report` writes both files and the table above from `data/eval_results.jsonl` (git-ignored).

Run these commands from `backend` with the venv active and the keys in `.env`:

```powershell
python scripts/eval.py --limit 1               # one intent, to check the setup
python scripts/eval.py --resume                # every intent that has no result yet
python scripts/eval.py --intents 5,11          # only these, again
python scripts/eval.py --resume --max-calls 30 # stop after 30 LLM requests
python scripts/eval.py --report                # write the summary, the failure log and the table
python scripts/eval.py --file ../data/intents_hinglish.json  # 5 Hinglish intents, with their own results file
```

**Free-tier limits.** The real cost is 0. The notional cost uses `EVAL_PRICE_IN` and `EVAL_PRICE_OUT` (USD per 1M tokens) for every model. The defaults 0.30 and 2.50 are the paid price of `gemini-3.5-flash-lite`.

| Limit per model | Gemini | Groq |
|---|---|---|
| Requests per minute | 5 (`EVAL_GEMINI_RPM`) | 10 (`EVAL_GROQ_RPM`) |
| Tokens per minute | 250,000 (`EVAL_GEMINI_TPM`) | 8,000 (`EVAL_GROQ_TPM`) |
| Tokens per day | not set | 200,000 (`EVAL_GROQ_TPD`), last 24 hours |

- The script waits at a per-minute limit.
- When every model refuses with a rate limit error, the script stops. The current intent gets no result.
- An intent can grow too large for a small model that is the only one not limited. The script then puts that intent off and continues (at most 3 times per run).
- At the end, it prints the time to resume and a command with the ids that are left.
- For a second run of intents, use that command, not `--resume`. `--resume` skips each intent that has an old result.
- The script counts requests and tokens from the `llm_calls` table, so a restart keeps the count.
- Do not delete the eval users during a run: their `llm_calls` rows go with them.
- The count does not include requests from `probe_llm.py`, or from an app on another database.

## Known limits

**Safety**

- The MCP server cannot know that a person said yes. An outside agent can preview and place an order without a question.
- Genie places an order only if the latest message is a clear yes from a fixed phrase list. Genie refuses a yes in other words, or only "ok" or "theek hai", and must ask again.
- The yes check reads the message, not the question before it. Genie can ask about something else, and the model can then call `place_order`. A "yes" can then place the order of an open preview.
- The budget does not block an order. It asks for a second yes. An outside agent can send `extra_confirm: true` without a question.
- The sanitizer uses text patterns, so new wording can pass. It does not check restaurant names.
- Group orders: the app checks a dish against the allergies that a friend states. Nobody can check that the friend stated all of them.
- Group orders: a friend who tries dishes can guess the host's diet or allergies, because dishes that do not fit are missing. The page and the refusals never name them.
- The app still accepts an order without a delivery address, because the test users have none.
- The app does not check the delivery address against the city. MCP clients of outside agents see it in the preview and in orders, because the token belongs to the user.
- `add_to_cart` does not check the city. The app accepts an order from another city with a very large ETA. The preview warns about it first, and does not block the order.
- "Closed" means `is_open: false`. `open_hours` is shown but not checked.

**Agent**

- Only the prompt covers invented dish or restaurant names that have no price.
- The removal check knows a fixed list of command words, filler words and dish words. It refuses other wording, such as "remove the last one" or "the spicy one". That costs one more message.
- A part of a dish name counts as that dish: "remove the sambar" can remove Idli Sambar.
- The removal check looks at the dish, not at the amount. For "remove one biryani" with three in the cart, the model can still remove all three.
- The refusal tells the model to say what is in the cart and to ask. The code does not check that the model does this.
- Hinglish was tested with real models with 5 first messages only. Multi-turn Hinglish chats, such as a yes, a no or a removal in Hinglish, were not.
- Two things are prompt rules only: Hinglish number words ("do masala dosa", "ek kar do"), and "call `place_order` after a yes, with no new preview". The model can still get them wrong. The code still refuses an order without a clear yes.
- The rule to ask only one clarifying question is in the prompt only. The model can ask two (intent 4 in the eval).
- Chat spellings of Hinglish vary. Genie refuses a yes or a removal in a spelling that is not in the lists, and asks again.
- The Hindi and Hinglish word lists still need a check by a Hindi speaker.
- Fixed word lists find the reply language. The code tells the model which language to use, but does not check the reply. The short fixed sentences for a refusal are in English only.
- After "clear the cart and add ...?", only a plain yes makes the code switch the restaurant. For a longer reply, such as "yes, clear it", the model must make the calls.
- The code does not check for a wrong cuisine word in a search.
- "My usual": the choice of past order, and the question when more than one fits, are in the prompt only. The safety checks on the dishes are in code.
- An order with more than 7 different dishes does not fit in one message, because of the limit of 8 tool steps.
- "You choose" agrees only to a dish that Genie's last reply named, if the user asked for a certain dish before. The code knows only a few such phrases, mostly in English.
- Genie does not get the delivery address from the tools. If the user types an address into the chat, the model sees it like any other text.
- The checks in `loop.py`, `checks.py` and `removals.py` apply to Genie only.
- Free LLM quotas are small. When all models are at their limit, chat answers `LLM_UNAVAILABLE`.

**Voice, suggestions and group orders**

- Speech recognition comes from the browser. Chrome can send the audio to a Google service. Firefox has no speech input, so the button is hidden there.
- Suggestions sort by fixed rules: cuisine and spice level against the time and the weather. They do not learn from past orders.
- Your browser asks Open-Meteo for the weather of the city centre. So Open-Meteo sees your IP address, but the app sends it no address or location of yours.
- An ad blocker can stop the weather request, and then there is no weather.
- A dish from the suggestions can be from another restaurant than the cart. Then the cart refuses it.
- Anyone with the share link can add dishes for 2 hours, until the host closes it, makes a new one or orders. The limits are 30 items and 120 requests per minute for each link.
- A friend cannot remove a dish. The host can.
- The share link is shown only once, because only a hash is stored. After a page reload, the host must make a new link to see one.

**Accounts and hosting**

- An order stream stays open for up to 15 minutes, so a local server can need Ctrl+C twice to stop.
- `POST /api/eval/token` and sign-up are public and have no rate limit. Login has none either.
- Tokens have no expiry. A new login signs out the old session.
- The ETA uses the centre of the city, not the delivery address.
- The `max_eta` of `search_restaurants` uses the average preparation time of a restaurant's dishes. So it can list a restaurant with a slow dish, or leave out one with a fast dish. `get_menu` and `preview_order` use the time of each dish.
- Genie reads a time limit from fixed English, Hindi and Hinglish forms with a unit ("30 minutes", "aadhe ghante"). It does not read other wordings, or "in 30" with no unit.
- The time limit holds until the user changes or cancels it, or places an order.
- A free Render service sleeps after 15 minutes without traffic.

## Genie chat API

Send `POST /api/chat` with the user's bearer token and `{"conversation_id": 12, "message": "veg biryani under 300"}`. Leave out `conversation_id` to start a new conversation. The reply is a server-sent event stream:

| Event | Data |
|---|---|
| `start` | `conversation_id` |
| `text_delta` | `text`, a piece of the answer |
| `text_reset` | `text`, what stays on screen. The last answer had a price that no tool returned, so it is taken back |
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

**One turn at a time.** A second message while one is running in the same conversation gets `409 CONVERSATION_BUSY`. An in-process set answers this fast. A lease column (`conversations.busy_until`) covers other workers. The lease is 3 minutes, is renewed before each LLM call, and ends by itself if a worker dies.

**Models.** The agent calls the 11 MCP tools over HTTP with the user's own token (`MCP_INTERNAL_URL`). The LLM is a chain of models: every model in `GEMINI_MODELS`, then every model in `GROQ_MODELS`.

- A model that returns 429, 5xx or times out cools down, and the next model answers at once. The timeouts are 8 s to connect and 45 s to the first byte.
- The cooldown is retry-after, else 60 s, at most 15 minutes.
- A 404 removes a model until restart.
- A 400, 413 or 422, or an empty reply, moves to the next model with no cooldown.
- If the last available model sends an empty reply, it gets the request once more.
- Gemini thought signatures (`extra_content`) are stored with each tool call and sent back only to Gemini. A call from another model gets Google's dummy value `skip_thought_signature_validator`.
- When every model is cooling down, the reply is an `LLM_UNAVAILABLE` error at once.
- `done.usage.model` names the model that answered.

Genie sends the model short tool descriptions. The MCP server still publishes the full ones.

**Rules in code:**

- `place_order` needs a confirmation id from a preview in an earlier user turn. The latest user message must be a clear yes (`LOOP_NO_CLEAR_YES` if not).
- A total above the profile budget or above ₹2000 needs a second clear yes in a later message before `extra_confirm`.
- A refused call is not repeated.
- At most 8 tool steps run per message.
- The loop removes a price, time, rating or spice limit from a search if neither the user nor the profile gave it.
- A dish that differs from the one the user named is not added before the user agrees.
- `remove_from_cart`, `clear_cart` and a lower quantity run only for dishes that the user clearly asked to remove or reduce (`LOOP_REMOVAL_NOT_CLEAR` if not).
- The loop takes back an answer with a price that no tool returned, with one retry.
- Tool results reach the model inside `<tool_result>` data blocks.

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

The share token opens no other route and no MCP tool. In the link, it stands after `#`, so the browser does not send it with the page request.

## Deploy

One free Render web service runs one Docker image: the UI, `/api` and `/mcp` on one address. The database is on Supabase. Nothing here needs a card. `Dockerfile` builds the UI with Node 22 and runs FastAPI on Python 3.11. At start, the container runs `alembic upgrade head` and then uvicorn on `$PORT`.

### Steps

1. In Supabase, open **Connect** and copy the **Session pooler** string (port 5432). Do not use the direct connection: on the free plan it is IPv6 only, and Render has no outbound IPv6.
2. Put that string in the local `.env` and load the data once. The image has no data files, and a free service has no shell. From `backend`, with the venv active:

```powershell
alembic upgrade head
python scripts/seed.py
python scripts/create_demo_users.py
```

3. Push the repo to GitHub and wait until the **CI** workflow is green.
4. In Render, sign in with GitHub. Select **New > Blueprint** and this repo.
   - Render reads `render.yaml` and asks for `DATABASE_URL`, `GEMINI_API_KEY` and `GROQ_API_KEY`.
   - Check that the plan is **Free**, then apply.
5. Wait for the deploy, then test the live link. If the name `twiggy-genie` is taken, Render adds letters to the address. Copy the address from the dashboard.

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
4. Turn on the notification for failed runs, then save.
5. Use the test run: the status must be `200`.

`/health` sends one small query to the database. It answers `503` if the database does not answer within 4 seconds, and Render then restarts the service.

**Free limits.** Render gives 750 instance hours per month for the whole workspace. One service that never sleeps uses 744 hours in a 31-day month. So keep no second free web service in the same workspace, or all of them stop before the month ends.

## Personal Contribution

### 1. Tasks and rules
Work steps: data model → login → commerce API → MCP server → agent → UI → evals → deployment → bonus features. The mandatory items came from the contest brief. The step prompts are not saved in the repo. The rules show in the code:

| Rules | File (backend/app/) |
|---|---|
| Allergen, diet, closed restaurant, quantity 1–20 | guardrails.py |
| An order above budget asks for a second confirmation | guardrails.py, extra_confirmation_reasons |
| Confirmation id is valid for 10 minutes | services/orders.py |
| Order only after a clear yes | agent/checks.py, is_clear_yes |
| Agent rules, listed at the top of the file | agent/loop.py |
| Ask or act, Hinglish, tool text is data | agent/prompt.py |

### 2. Behaviour selected
- Different city: a user orders a dish outside their city, the model will raise a warning, no block.
- Tool details: closed/opened until a click.
- Error codes: replaced with plain messages.
- Added and manually tested the bonus features - Voice ordering in Hinglish, group orders + adding users with link, dish suggestions based on time + weather.

### 3. Evals
Manually tested and ran python scripts/eval.py (40 intents, 5 Hinglish). Result: 39/40, 28 proven, 0 safety violations.

### 4. Live tests
- Tested changes in address, order, lifecycle and "same as last time" features.
- Ordered and tested an above-budget confirmation. The model raises a doubt but does not block the order.
- Made orders using Hinglish voice commands, with spoken replies on.
- Added weather suggestions for appropriate dish choices.
- Tested group order and city warning on multiple incognito windows.

### 5. Faults found
- "Yes but remove the raita" was removing the biryani.
- "Do masala dosa": "do" in Hindi is 2, but only 1 was added.
- Raw error codes showed on screen.
- Weather failed on the deployed server.
- English messages got Hinglish replies.
- An old cart from another restaurant made Genie loop.

## AI usage log

| Date | Tool | Work done |
|---|---|---|
| 21 Dec 2026 | Claude (Sonnet 5.5, Opus 5.5) | **Sonnet 5.5:** created the project skeleton (FastAPI `/health` app, `pyproject.toml`, `.gitignore`, `.env.example`, README stub), extracted the dataset and made the commits. Wrote the database models, Alembic migration, seed script, seed tests and setup steps. Wrote M1: signup, login, bearer token check, profile routes, eval token route and tests. After manual testing, investigated a wrong "not available" answer with the real searches. The cuisine filter matched exact names only, and every Chinese dish contains soy. Added whole-word cuisine matching, `no_results_hint` (service, REST, MCP), two new Genie prompt lines, the chat scroll rule with a "New messages" button and `turbopack.root`. Wrote the tests, with a browser test checked to fail on the old code. **Opus 5.5:** wrote M2: city in profile, guardrails, ETA, restaurant search and menu, cart, order preview and placement with confirmation ids, status simulator and tests. Wrote M3 after it read the MCP SDK 2.4.0 source: the MCP server with 8 tools and bearer auth and the description sanitizer. Also `max_price`, `safe_dish_count`, preview warnings, tests (with a real SDK client over HTTP) and the README section. Added `update_cart_item`, `remove_from_cart` and `clear_cart` and changed the `track_order` hint. Found that a higher cart quantity skipped the guardrails, fixed it, and wrote tests and README changes. Wrote M4a: LLM client, Gemini-to-Groq fallback router, agent loop with code rules, chat routes and tables, probe script and tests with a scripted fake LLM. Wrote M4b-1: model chain with per-model cooldowns (from the user's probe results), conversation list and delete, busy lock with a lease column, shorter tool definitions and tests. Found and fixed a loop bug that lost text sent only in a final result. Wrote M4b-2: the Next.js UI. It has login, chat with tool trace, cart panel, preview and order cards, profile and orders. Also the SSE parser and chat state with vitest tests, static serving with tests, demo users script and Playwright smoke test. Ran that test with headless Chrome, and fixed the phone header and a test selector from the screenshots. Checked the work on a temporary local Postgres (M3 with Python 3.11). **Not tested by Claude:** it could not reach the Gemini, Groq or Supabase hosts, so it ran no live test. The model choice and rate limits waited for the probe output. |
| 22 Dec 2026 | Claude (Opus 5.6, Sonnet 5.6) | **Opus 5.6, eval script (M6):** a first version (`backend/evals/`, `scripts/eval.py`, tests, README section) was already in the folder, not committed, and not written in that session. Claude inspected the 40 intents and the dish data, and reviewed the code line by line. It checked free-tier limits and the notional price on the web. It added masked account ids in the failure log, notes about intent 5, budgets and previews, and a stop-and-resume test. It also wrote the log entry and made the commits. **Live eval bugs** (the author ran 13 intents, 5 failed): Claude read the transcripts and Google's thought signature page. Four failures had one cause: a Groq tool call had no signature, so Gemini refused the history with a 400. Now such a call gets Google's dummy value for Gemini only. `extra_content` never goes to other providers, and a 400, 413 or 422 moves to the next model. Intent 2 got an empty HTTP 200 reply from a Groq model; that is now a model failure. Why the model sent nothing is not known. Generated the failure log with the eval script's own function. 13 tests with strict fake providers fail on the old code. **Stricter report:** read all 15 passes that ended with a question and checked the claims against the dataset. 14 questions were needed, 1 was not (intent 30: the agent said that nothing fits, but 111 dishes are safe). Found 2 false "correct refusals" (12: food left in the cart, 29: step limit). The report now shows the overall pass rate and the proven passes (15 of 33). No saved result was changed. Rewrote two prompt rules after intents 4 and 8 (one question before a cart change; reply in the latest language). **Agent behaviour:** read intents 3, 12, 19, 22, 30, 31 and 33 and reported the causes first. Added three checks in `backend/app/agent/checks.py`: remove limits that nobody gave, refuse a different dish for a named one, take back an invented price. Added three prompt rules: invented names, offers to relax a diet or allergy, items left in the cart. A replay on 38 saved transcripts without an LLM found intents 12, 22 and 19, with no false alarm. Only the prompt covers an invented name without a price (intents 3, 31, 33). **Render deploy:** read Render and Supabase docs. Wrote the Dockerfile, `.dockerignore`, `render.yaml`, CI workflow, `/health` database check, `PORT` address defaults, smaller connection pool, pinned requirements, tests and README steps. Ran the image in a cloud workspace with 512 MB and 0.1 CPU. Docker Hub was blocked, so local Ubuntu images with Python 3.11 and Node 22 replaced the official ones. Tested migrations, UI, `/api`, `/mcp`, a chat turn without LLM keys, database loss, and a clean stop. Also tested that planted fake secrets do not reach the image. Ran the CI commands on Postgres 16. **Order safety gap:** the author asked for the fix and set the rules. The loop placed an order after any new message, also "no". Wrote `is_clear_yes` (an allow list) for both confirmations, with tests; 12 new chat cases fail on the old loop. 618 passed, 1 skipped (the live LLM test). Claude chose the phrase list. **Removal bug** (the author found it on the live app): "yes but remove the raita" removed the only dish, a biryani. The loop did not check the user's words, and the server sees only a dish id. Claude's refusal text from the earlier fix told the model to change the cart. This probably made it worse, but the transcript was not read, so that is not proven. Wrote `removals.py`, corrected the text and wrote tests; 15 new chat cases fail on the old loop. A first version needed 17 seconds for a very long message; a limit of 60 words fixed it. 863 passed, 1 skipped. Claude chose the Hindi and Hinglish words. The MCP server did not change. **Sonnet 5.6:** wrote `ARCHITECTURE.md` and reorganised this README (live link, setup, test logins, MCP steps, status table, known limits). Checked the statements against the code, rendered the diagrams and got `ok` from the live `/health`. No application code changed. **Not tested by Claude:** live eval and real LLM APIs (fake LLM only; it cannot reach those hosts). Also the new prompt rules with real models. Also the official base images, GitHub Actions (it uses Postgres 17) and Render. Also the test logins and MCP on the live link. The word lists still need a check by a Hindi speaker. |
| 24 Dec 2026 | Claude (Opus 5.6, Sonnet 5.6) | **Opus 5.6:** a second Claude chat drafted the step prompts, and the author ran the eval (40 intents). Claude wrote the code, tests and documents, each feature on its own branch. Features: eval stop when every model is rate limited, and one more try after an empty reply. A second confirmation above the profile budget in the service layer. Suggestions by time and weather, voice input and spoken replies. Group orders with a share link and migration `0005`. Tried about 200 Hinglish messages and found two unsafe readings: "ek aur" allowed a lower quantity, and "biryani theek hai, paneer hata do" allowed removal of the biryani. Fixed both, added spellings and amounts in words, table tests and 5 Hinglish intents (not run). Ran every CI command and 6 browser tests on Postgres 16 with a fake LLM, fake speech API and no weather service. **Sonnet 5.6:** the server call to Open-Meteo failed on Render with `HTTPStatusError`, and the author asked to move it to the browser. Claude wrote that change: the API returns the city centre, and two validated parameters change only the ranking and the weather note. A rate limit on a shared address is the probable cause, not a proven one. Added the tab icon from the author's SVG. Ran every CI command and 7 browser tests with a mocked Open-Meteo reply. Wrote the UI fixes for three problems that the author listed: a short note per refusal code (safety and order rules in amber). Also a group page message when no dish is left, and "× 2" on "Added by". Wrote `errors.ts` for the cart, suggestions, group share, friend page, orders, chat, profile and login, with tests. Backend text in a chat reply is not covered. Wrote `replies.py`, a fixed sentence per code in place of "I could not do that.", with tests. Codes, tool results, MCP and REST replies and safety checks did not change. **Not tested by Claude:** real models (also the new sentences in chat history), a real microphone, the real Open-Meteo reply and the live app. The Hindi and Hinglish words still need a check by a Hindi speaker. |
| 25 Dec 2026 | Claude (Opus 5.6, Sonnet 5.6) | **Opus 5.6:** a second Claude chat drafted the step prompts with the rules for each step. Claude wrote the code, tests and documents, one commit per step. Steps: eval token route reads real test profiles; delivery address in previews and orders (migration `0006`), hidden from the LLM and friends; last orders for "my usual"; order stream with polling fallback; one free answer of the scripted eval user, with a count and a correct "Continue with" line. Found that "You choose" let any dish pass the substitute check, and closed the gap in `checks.py`. Shortened two prompt rules and removed "Do not repeat a refused call", which the loop enforces. Two first stream tests proved nothing (they closed the streams too early) and were corrected. The connection test showed that the older chat route holds a connection; it went into the known limits. Then fixed that fault at the author's request. FastAPI closes the `Depends(get_session)` session only after the response ends. Chat routes now check the token with a short session; the other chat routes were fixed too. On the old code, 12 chats at once gave a `500`; on the new code all 12 finish. Ran every CI command and 10 browser tests on Postgres 16 with a fake LLM. The MCP Inspector result in this README comes from the author, not from Claude. **Sonnet 5.6:** the author ran the 40-intent eval and `--report` on `b408130`. Claude read the reports and the Hinglish and intent 4 transcripts, checked the Hyderabad cuisines, and updated run notes, status rows and known limits. No code, test or data file changed, and Claude did not call the app's LLMs. The author reported three Hinglish mistakes and asked for short prompt rules and closed tool rows. Claude found that no check or agent code had to change. It added the rules and text tests, raised the prompt size limit from 450 to 550 words (three tests), changed `ToolTraceRow.tsx` and added tests. Added the other-city warning in `preview_order` (warn only, by the author's rules), with tests for REST, MCP, chat and the browser card. Updated the documents and ran the tests and build on local Postgres. Prompt, guardrails and confirmation logic did not change. **Not tested by Claude:** real models, the live app and its proxy, Supabase under load, and the eval (not run again; results are those of `b408130`). |
| 26 Dec 2026 | Claude (Opus 5.6, Sonnet 5.6) | **Opus 5.6** (second chat, read only) audited the project. It found that the search ETA filter and the preview ETA use different preparation times, which the README did not list. **Sonnet 5.6** checked `eta.py`, `services/restaurants.py` and `services/orders.py` and added the limit to the documents, as the author asked. That change was documents only. A second Claude chat drafted the prompt for two faults: a missed time limit and "swap out". **Sonnet 5.6** added per-dish ETA and `max_eta` to `get_menu`. It added a `max_eta` warning to `preview_order` (REST, MCP, chat), `timelimit.py` and the "swap out" and "switch out" forms, with tests. It moved one eval-runner test to another intent and ran all tests on local Postgres. One live run of intent 1 passed with an ETA of 18 minutes; Claude read the transcript, because the judge does not check ETA. Published eval numbers did not change. **Opus 5.6:** the author found two faults on the live app and set the rules: no question before an order from another restaurant, and Hinglish replies to English. Claude wrote the fixed question and the switch after a yes (`loop.py`, `replies.py`) and `language.py`. It saw that this yes could also place an old preview, so the code clears the cart first. A test showed that the first version read "chow mein" as Hinglish; Claude corrected it. Guardrails, confirmation checks and MCP did not change. Ran backend, frontend and browser tests on local Postgres with a fake LLM. Documents simplified (Sonnet 5.6). **Not tested by Claude:** real models with the language instruction, the live app with these changes. The evals were not run again. The Hindi and Hinglish phrases and word lists still need a check by a Hindi speaker. |
