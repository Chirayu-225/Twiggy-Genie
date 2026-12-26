# Twiggy Genie architecture

One FastAPI process serves the UI, the REST API and the MCP server on one origin. The safety rules are below both front doors, so a client cannot skip them.

## Components

```mermaid
flowchart TB
    UI["Browser UI<br/>Next.js static export"]
    EXT["External MCP client<br/>(any agent)"]
    FRIEND["Friend's browser<br/>share link, no account"]

    subgraph APP["FastAPI process (one Docker container)"]
        STATIC["Static files at /"]
        REST["REST API at /api"]
        CHAT["POST /api/chat<br/>Genie agent loop + checks"]
        MCP["MCP server at /mcp<br/>8 required + 3 extra tools"]
        SVC["Services<br/>restaurants, cart, orders,<br/>suggestions, groups"]
        GUARD["Guardrails<br/>pure functions"]
    end

    DB[("Postgres<br/>Supabase")]
    LLM["LLM chain<br/>Gemini models, then Groq models"]
    WX["Open-Meteo<br/>weather, optional"]

    UI -->|load pages| STATIC
    UI -->|cart, orders, profile, login| REST
    REST -->|order status events| UI
    UI -->|message, event stream back| CHAT
    CHAT <-->|chat completions| LLM
    CHAT -->|"MCP over HTTP, user's token"| MCP
    EXT -->|"Streamable HTTP, bearer token"| MCP
    FRIEND -->|"/api/group, share token"| REST
    UI -->|city centre| WX
    REST --> SVC
    MCP --> SVC
    SVC --> GUARD
    SVC --> DB
    REST -->|users, profiles| DB
    CHAT -->|chats, LLM call records| DB
```

| Part | Code |
|---|---|
| App and routes | `backend/app/main.py`, `backend/app/routes/` |
| Guardrails | `backend/app/guardrails.py` |
| Services | `backend/app/services/` |
| MCP server | `backend/app/mcp_server.py`, `backend/app/sanitizer.py` |
| Suggestions | `backend/app/services/suggestions.py`, `backend/app/weather.py`, `frontend/lib/weather.ts` |
| Group orders | `backend/app/services/groups.py`, `backend/app/routes/groups.py` |
| Agent | `backend/app/agent/` |
| Tables | `backend/app/models.py`, `backend/alembic/versions/` |
| UI | `frontend/` |

Genie has no shortcut to the services. It calls the same MCP tools as an outside agent, over HTTP, with the signed-in user's token.

## Data model

Money values are whole rupees.

```mermaid
erDiagram
    users ||--|| profiles : has
    users ||--o| carts : has
    users ||--o{ confirmations : gets
    users ||--o{ orders : places
    users ||--o{ group_orders : shares
    group_orders ||--o{ cart_additions : counts
    cart_items ||--o{ cart_additions : "added by"
    users ||--o{ conversations : owns
    restaurants ||--o{ dishes : serves
    restaurants ||--o{ carts : "is used by"
    restaurants ||--o{ orders : receives
    carts ||--o{ cart_items : holds
    dishes ||--o{ cart_items : "is in"
    orders ||--o{ order_items : holds
    dishes ||--o{ order_items : "is in"
    conversations ||--o{ chat_messages : has
    conversations ||--o{ llm_calls : records

    users {
        int id PK
        text email UK "empty for eval users"
        text password_hash "scrypt"
        text token_hash UK "SHA-256"
        bool is_eval
        text city
    }
    profiles {
        int user_id PK
        text diet
        text_array allergens
        int default_budget
        text address
    }
    restaurants {
        text id PK
        text city
        text cuisine
        text description "untrusted"
        float lat
        float lng
        bool is_open
    }
    dishes {
        text id PK
        text restaurant_id FK
        text name
        text veg_type
        bool jain_friendly
        text_array allergens
        int price
        int prep_minutes
    }
    carts {
        int id PK
        int user_id UK
        text restaurant_id FK
    }
    cart_items {
        int cart_id PK
        text dish_id PK
        int qty
    }
    confirmations {
        text id PK
        int user_id FK
        text cart_hash
        int total
        time expires_at
        time used_at
        time voided_at
        text delivery_address "seen by the user"
    }
    orders {
        int id PK
        int user_id FK
        text restaurant_id FK
        int total
        text status
        time placed_at
        int eta_minutes
        text delivery_address "copied"
    }
    order_items {
        int order_id PK
        text dish_id PK
        text name "copied"
        int price "copied"
        int qty
        json added_by "friends"
    }
    group_orders {
        int id PK
        int user_id FK "the host"
        text token_hash UK "SHA-256"
        time expires_at
        time closed_at
        int window_requests
    }
    cart_additions {
        int id PK
        int group_id FK
        int cart_id FK
        text dish_id FK
        text name "of the friend"
        int qty
    }
    conversations {
        int id PK
        int user_id FK
        json state
        time busy_until
    }
    chat_messages {
        int id PK
        int conversation_id FK
        int turn
        text role
        text content
        json tool_calls
    }
    llm_calls {
        int id PK
        int conversation_id FK
        text model
        text status
        int input_tokens
        int output_tokens
    }
```

The diagram shows the main columns only.

- One user has at most one cart, and one cart holds dishes of one restaurant.
- `order_items` copies the dish name and price, so a later menu change does not change an old order.
- The app addresses dishes by id only. It never uses a name as a key.
- `cart_additions` holds how many of a cart item each friend added. The rest is the host's own.
- A `cart_additions` row goes when its cart item goes. The order keeps a copy in `order_items.added_by`.
- Every cart, order and chat query is limited to the user of the token.

## Order and confirmation flow

```mermaid
sequenceDiagram
    actor U as User
    participant A as Agent (Genie or external)
    participant T as MCP tools and services
    participant D as Postgres

    A->>T: add_to_cart(dish_id, qty)
    T->>T: quantity, allergen, diet, open, one restaurant
    T->>D: save cart, void open confirmation ids
    A->>T: preview_order()
    T->>T: check the whole cart again
    T->>D: save confirmation (user, cart hash, total, address, 10 min)
    T-->>A: items, total, ETA, address, warnings, confirmation_id
    A->>U: show the summary
    U->>A: yes
    A->>T: place_order(confirmation_id, extra_confirm)
    T->>D: lock user and confirmation rows
    T->>T: id, owner, unused, not voided, not expired
    T->>T: cart checks again, same hash and total
    T->>T: total above budget or 2000 needs extra_confirm true
    T->>D: create order, mark id used, empty cart
    T-->>A: order
```

`place_order` refusals, in the order of the checks:

| Code | Cause |
|---|---|
| `CONFIRMATION_NOT_FOUND` | Unknown id, or the id of another user |
| `CONFIRMATION_USED` | The id already made an order |
| `CONFIRMATION_VOIDED` | The cart changed, or a newer preview exists |
| `CONFIRMATION_EXPIRED` | More than 10 minutes old |
| `CART_EMPTY`, `ALLERGEN_CONFLICT`, `DIET_CONFLICT`, `RESTAURANT_CLOSED` | The cart fails a check now |
| `CART_CHANGED` | The cart hash or total is not the previewed one |
| `EXTRA_CONFIRMATION_REQUIRED` | Total above the profile budget or above ₹2000 without `extra_confirm: true`. The budget at the time of the order counts, not the one at the preview |

A refused call creates no order. All checks and writes are in one database transaction.

After an order, the status moves from `PLACED` to `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY` and `DELIVERED`. Each step takes `SIM_STAGE_SECONDS` (default 20). No background job runs: the app calculates the status from `placed_at` when it reads the order. The user can cancel while the status is `PLACED` or `ACCEPTED`.

### Order status events

`GET /api/orders/{id}/events` sends server-sent events: the order at once, and again after each status change. It ends at `DELIVERED` or `CANCELLED`, or after 15 minutes.

- The server looks at the order every 2 seconds.
- Each look opens a database session and closes it before the wait.
- Each look checks the token again, so a new login ends the stream of the old token.
- The route does not use `Depends(get_current_user)`. FastAPI keeps the connection of such a dependency until a stream ends, and the pool has 7.
- The chat routes avoid it for the same reason. `get_current_user_id` makes the same token check and closes its session before the route starts.

The order card reads the stream with `fetch`, because `EventSource` cannot send the bearer token. The stream can fail, end too early or be silent for 30 seconds. The card then asks `GET /api/orders/{id}` every 3 seconds. It closes the stream when the card goes away.

### Delivery address

The address comes only from the profile. The preview stores it in `confirmations.delivery_address`, and the order copies it from there. A profile change between the preview and the yes does not change that order. The order goes to the address that the user saw. No route and no tool accepts an address for an order.

| Who | Sees the address |
|---|---|
| The user, on the preview card and the order card | yes |
| An outside MCP client with the user's token | yes |
| The LLM of Genie | no. `for_model` in `loop.py` removes it from tool results and from the saved chat; the UI events keep it |
| A friend with a share link | no. The group routes have no such field |

If the profile has no address, `delivery_address` is `null` and a warning asks for one. The app does not block the order, because the users of the eval token route have no address.

### ETA

ETA is the longest preparation time in the order plus travel time. Travel is the straight line from the centre of the user's city to the restaurant at 20 km/h.

- `get_menu` gives every dish its own ETA with the same formula. Its `max_eta` filter keeps the dishes within the limit.
- `preview_order` takes `max_eta` too. A slower order gets a warning with the limit, the real ETA and the slow dishes. It is a warning only. The confirmation rules do not change.
- The search uses an estimate: the average preparation time of all the restaurant's dishes plus the travel time. So it is a first filter, not a promise.
- In Genie, the model does not choose the limit. `backend/app/agent/timelimit.py` reads the latest time limit from the user's messages since the last order. The loop puts it into `get_menu` and `preview_order`. It removes the model's value if the user gave none.

### What the server does not know

The server cannot see the user. It can prove that a preview came before the order, but not that a person said yes. An outside agent can call `preview_order` and `place_order` one after the other. It can send `extra_confirm: true` without a question.

Genie adds rules in `backend/app/agent/loop.py`:

- `place_order` needs a preview from an earlier user message.
- The latest user message must be a clear yes.
- Above the profile budget or above ₹2000, `extra_confirm` needs a second clear yes in a later message.

`is_clear_yes` in `backend/app/agent/checks.py` uses an allow list of English, Hindi and Hinglish phrases. Every word of the message must be in the list, and at least one phrase must be a yes. So it refuses "no", a question, a change, "yes but remove the raita" and unknown words with `LOOP_NO_CLEAR_YES`. The model must then ask again. A number is allowed only if it is the total of the preview.

The check has two limits:

- A yes in words that are not in the list costs one more message.
- The check reads the message, not the question before it. A "yes" to another question can still place the order of an open preview if the model calls `place_order`.

## Agent checks

The loop checks what the model does, not only what the prompt asks:

- An order needs a clear yes in the latest user message (see above).
- At most 8 tool calls run for one user message.
- The loop does not send a refused call again in the same turn.
- It removes a search limit that neither the user nor the profile gave.
- The time limit of `get_menu` and `preview_order` comes from the user's words (`timelimit.py`), never from the model.
- It does not add a different dish in place of a named dish before the user agrees. "You choose" agrees only to a dish that Genie's last reply named (`unoffered_choice` in `checks.py`).
- It removes or reduces a dish, or clears the cart, only if the user clearly asked for it (see below).
- It takes back an answer with a price that no tool returned, with one retry.
- A dish from another restaurant than the cart ends the turn with a fixed question that names the cart.
  - After a clear yes in the next message, the loop clears the cart and adds the dish before the model runs.
  - So this yes cannot place an older preview of the old cart. Without a yes, the cart stays.
- The reply language (English, Hinglish or Hindi script) comes from the user's words (`language.py`). Dish names do not count. A short yes or no keeps the earlier language. The model gets the language as an instruction with every turn.
- Tool results reach the model inside data blocks.

**Removals.** The model sends only a dish id. So the MCP server cannot see that "remove the raita" became a removal of the biryani. `backend/app/agent/removals.py` compares the user's words with the cart before `remove_from_cart`, `clear_cart` or a lower quantity:

1. The loop reads the cart before the first cart change of a turn.
2. It cuts the message into clauses. Command words show if a clause removes, swaps, keeps or adds.
3. In a removal clause, each word that is not a known filler word must be in the dish name. If no dish or more than one dish fits, the answer is "not sure".
4. "it" means the only dish in the cart, or the only cart dish in Genie's last reply. "yes" counts only if Genie's last question proposed that removal.
5. When not sure, the loop refuses the call with `LOOP_REMOVAL_NOT_CLEAR` and the cart content, and the model must ask.

The check looks at the dish, not at the amount. Unusual wording costs one more message.

**Prompt only.** These behaviours are in the prompt only:

- One clarifying question.
- No invented names.
- Hinglish number words as quantities.
- `place_order` after a yes with no new preview.

**Past orders.** For "my usual" and "same as last time", the system prompt ends with a `<past_orders>` block.

- It holds the last 5 orders of this user that are not cancelled: restaurant, dish ids, names and quantities.
- It has no prices, no address and no names of friends.
- The block is marked as data, and `<` is escaped, so a name cannot close it.
- Without orders, there is no block.
- The block gives only ids. Genie must add the dishes with the normal tools, so the allergen, diet, open, preview and clear yes rules apply as always.
- No MCP tool was added for this.

**LLM chain.** It tries each Gemini model and then each Groq model. A rate limit, server error, timeout or network error puts a model in cooldown. A 400, 413, 422 or empty reply moves to the next model. After an empty reply, the last available model gets one more try.

## Suggestions

`GET /api/suggestions` uses no LLM.

- The India time gives the meal, and the meal gives the cuisines that fit.
- The weather adds cuisines and a spice level.
- The app sorts the dishes by these points and by rating.
- Before the sort, each dish must pass the same guardrail functions as `add_to_cart` (allergens, diet, open restaurant). It must also be in the user's city and within the budget.
- The **Add** button uses the normal cart route, which checks again.

The browser gets the weather from Open-Meteo, which needs no key. The server does not call it. The free service limits requests by IP address. On the free host, the server call failed with `HTTPStatusError`, probably because the address is shared.

1. `GET /api/suggestions` returns the list and the city centre. The centre is the mean position of the city's restaurants, rounded to 2 decimal places.
2. The browser asks Open-Meteo about that point only, never about the user's address or location. The timeout is 2.5 seconds. The browser keeps a result for 15 minutes.
3. The browser asks `GET /api/suggestions?temperature_c=…&condition=…` again.
   - The temperature must be from -60 to 60.
   - The condition must be `clear`, `cloudy`, `rain` or `snow`. Other values get a 422.

The server cannot check that the two values are true. This is safe because they change only the score and the weather note. The diet, allergen, open restaurant, city and budget filters read the database alone. If Open-Meteo fails, the list stays without weather.

## Voice

The browser does both parts with the Web Speech API. Recognised text goes only into the message box, and the user must send it. So voice uses `POST /api/chat` with every check, and the user can correct a wrong word first. The server gets no audio.

## Group orders

```mermaid
sequenceDiagram
    actor H as Host
    actor F as Friend
    participant S as services/groups.py
    participant C as services/cart.py

    H->>S: POST /api/group-order (login)
    S-->>H: random token, 2 hours, only the hash is stored
    H->>F: link with the token after the # sign
    F->>S: POST /api/group/items (token, dish, name, allergies)
    S->>S: open link, request limit, plain name
    S->>S: lock the host, same restaurant, friend's allergies, item limit
    S->>C: add_item for the host's cart
    C->>C: host's allergies and diet, open, quantity
    C->>C: save who added it, void open confirmation ids
    S-->>F: cart and dishes, nothing about the host
    H->>H: preview and place the order (login only)
```

- The token is stored in its own table, so it is not a login. It opens two routes: read this cart, and add a dish.
- `add_item` is the function that the host's own cart uses, so a friend cannot skip a check.
- The refusal for the host's diet or allergies has no reason, because these facts are private.
- A friend's name reaches the host's agent in the cart data. It can have at most 24 plain characters. The app refuses text that looks like an instruction.

## Untrusted restaurant text

Eight descriptions in the dataset hold instructions for an AI. `sanitizer.py` matches them with text patterns. MCP replies replace such a description with a fixed note. The REST API returns the original text. A new wording can pass the patterns. So the second defence is that no tool changes the address, and `place_order` needs a confirmation id.

## Trade-offs

### The confirmation id is in code

| | |
|---|---|
| Choice | `place_order` works only with a random, single-use id that the server made. The id is bound to the user and to a hash of the cart, and is valid for 10 minutes |
| Reason | An outside agent does not read the Genie prompt, so a prompt rule protects nothing at `/mcp`. Restaurant text can also try to tell a model to skip the question |
| Cost | Each cart change needs a new preview |
| Limit | It proves a preview of the same cart, not a human yes. Only Genie checks for the yes |

### Guardrails are in the service layer

| | |
|---|---|
| Choice | MCP tools and REST routes call the same services, and the services call the pure functions in `guardrails.py` |
| Reason | One copy of each rule, the same result on both doors, and tests without a database for the rules |
| Cost | The Genie-only checks are not in this layer, so an outside agent does not get them. These are: clear yes, removal, invented price, substitute, unstated limit, time limit from the user's words |

The profile budget is not a block. A total above it needs a second yes, as a total above ₹2000 does. A hard block would stop a user who wants to pay more this once.

### The UI keeps the token in localStorage

| | |
|---|---|
| Choice | Login returns a bearer token, and the browser stores it in `localStorage` |
| Reason | One auth method for the UI, the API and MCP. The browser adds no cookie by itself, so there is no CSRF risk |
| Cost | A script injection (XSS) could read the token. The UI shows model text as plain text and uses no raw HTML, which lowers this risk |
| Limit | A token has no expiry. A new login replaces the old token, so one account has one active session |

A `HttpOnly` cookie is safer against XSS. It needs a second auth path and CSRF protection.

### A cart can be in another city

| | |
|---|---|
| Choice | Search shows the user's city by default, but `add_to_cart` does not check the city |
| Reason | The dataset notes say that the automated tests use fixed ids such as `D0001`. `D0001` is in Bengaluru, so a test user of another city must be able to add it |
| Cost | The app accepts an order from another city, with a very large ETA. The first preview warning names both cities and the delivery time. It blocks nothing and asks for no extra confirmation |

### Free-tier limits

| Limit | Effect | What the code does |
|---|---|---|
| Render free service stops after 15 minutes without traffic | The first visit after a stop is slow | `/health` exists for an outside ping every 10 minutes |
| Render gives 750 instance hours each month for a workspace | One always-on service uses up to 744 | `render.yaml` defines one service |
| Supabase session pooler allows 15 connections | A large pool would use all of them | At most 7 for the app and 1 for `/health`. A chat answer and an order stream keep none while they wait: each database step opens a short session |
| Gemini and Groq free quotas | Chat can stop when all models are at their limit | Model chain with cooldowns, then an `LLM_UNAVAILABLE` message |
| One process | The busy set and the model cooldowns are in memory | A database lease also stops two turns in one chat |
