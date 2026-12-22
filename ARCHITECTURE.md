# Architecture

Twiggy Genie has three parts: a food ordering API, an MCP server on top of it, and Genie, a chat agent that uses that MCP server.

One idea shapes everything: **an AI may suggest, but only code decides.** Allergies, diet, money and the user's "yes" are checked in ordinary code that no prompt can change.

## The parts

```mermaid
flowchart TB
    browser["Browser"]
    outside["Outside AI assistant<br/>Claude, Cursor, MCP Inspector"]
    friend["Friend with a group link"]

    subgraph vercel["Vercel"]
        next["Next.js website<br/>forwards /api and /mcp"]
    end

    subgraph render["Render: one FastAPI process"]
        rest["REST API<br/>app/routers"]
        genie["Genie agent<br/>app/agent"]
        mcp["MCP server, 8 tools<br/>app/mcp_server.py"]
        services["Services and guardrails<br/>app/services"]
    end

    ai["Claude Haiku 5.5<br/>backup: Gemini Flash-Lite"]
    db[("Neon Postgres")]

    browser --> next
    friend --> next
    outside --> next
    next --> rest
    next --> mcp
    rest -->|chat message| genie
    genie <-->|which tool next?| ai
    genie -->|as an ordinary MCP client| mcp
    rest --> services
    mcp --> services
    services --> db
```

- **Everything goes through `app/services`.** The website, Genie and outside assistants share the same functions, so none of them can skip a rule.
- **Genie has no special way to order.** It calls the same `/mcp` with the user's own token.
- **There is one public address.** Next.js forwards `/api` and `/mcp` to Render, so the login cookie belongs to one site and no cross-site setup is needed.

## One order, step by step

```mermaid
sequenceDiagram
    actor User
    participant Genie as Genie (code)
    participant AI as Claude
    participant MCP as MCP tools
    participant DB as Postgres

    User->>Genie: "masala dosa, no peanuts"
    Genie->>DB: save the peanut allergy for this cart
    Genie->>AI: message, cart, rules, tools (never place_order)
    AI->>Genie: search_restaurants
    Genie->>MCP: search_restaurants
    MCP-->>AI: only dishes that are safe for this user
    AI->>Genie: add_to_cart, then preview_order
    Genie->>MCP: both calls
    MCP->>DB: save a confirmation for cart version 7
    Genie-->>User: the order, written by code. "Shall I order it?"
    User->>Genie: "yes"
    Note over Genie,AI: The AI is not asked
    Genie->>MCP: place_order(confirmation_id)
    MCP->>DB: lock the cart, check everything again, save the order
    Genie-->>User: "Done! Order 42 is placed"
```

## Safety rules, and where they live

| Rule | Where | How |
|---|---|---|
| Never sell an allergen or break a diet | `services/guardrails.py` | `problems_with()` runs when a dish is added, at the preview and when ordering |
| An allergy said in chat counts too | `agent/constraints.py` | Code reads the message before the AI does. Chat can add rules, never remove them |
| No order without a yes | `services/orders.py` | `place_order` needs a random id from a preview, valid for 10 minutes and usable once |
| The yes is for exactly this cart | `carts.version` | Any change raises the version, and older confirmations stop working |
| Ask twice above ₹2,000 or over budget | `services/orders.py` | The first yes only earns a second id |
| A yes must be a real yes | `agent/confirm.py` | Every word must be one we expect. "Yes but make it two" is not a yes |
| Ignore instructions hidden in restaurant data | `services/catalogue.py` | Descriptions are never returned. We build our own from cuisine and city |
| No invented dishes | `agent/genie.py` | Every dish on a card must have come from a tool in the same turn |
| An AI can't loosen the rules | `deps.py` | MCP tokens get 403 on the profile and on removing chat rules |
| A double click makes one order | `lock_cart()` and `UNIQUE` | The second click waits for the lock, then sees that the id is used |

**Why the confirmation id lives in code.** If "ask first" were only a sentence in a prompt, a clever message or a hidden instruction could talk the AI out of it. Here, an order without a valid id cannot be created, whatever the AI says.

## How Genie decides: ask or act

1. If the message has anything to search for, Genie acts. It asks one question only when there is nothing to go on, like "something nice".
2. `ask_user` is a tool, so code can see that a question was asked. In the next turn that tool is taken away, so Genie can't ask twice in a row.
3. A turn always ends in one known way: a question, a preview, "not available" with real alternatives, an order, or information.
4. A turn has at most 8 AI calls and 75 seconds.
5. After a search, code reads the AI's text before the user does. If it ends with "here are some options" and shows none, it is sent back once to finish properly.

## When something fails

| Failure | What happens |
|---|---|
| Claude is busy, slow, out of credit or declines | The same turn continues with Gemini, then with a second Gemini model |
| No AI answers at all | Genie says so. Search, cart and ordering on the website still work |
| The browser's connection dies in the middle of a reply | The reply is finished and saved on the server. After 12 silent seconds the browser fetches it |
| The database connection is lost | It is opened again. If that fails, the user gets a clear message (503) |
| The server restarts during a delivery | Nothing is lost, because the status is calculated from the time of the order |

## Data model

```mermaid
erDiagram
    users ||--o{ tokens : "logs in with"
    users ||--|| carts : has
    users ||--o| chats : has
    users ||--o{ chat_messages : writes
    users ||--o| group_links : shares
    users ||--o{ confirmations : previews
    users ||--o{ orders : places
    restaurants ||--o{ dishes : sells
    restaurants ||--o{ orders : receives
    carts ||--o{ cart_items : holds
    dishes ||--o{ cart_items : "is in"
    confirmations ||--o| orders : "becomes one"
    orders ||--|{ order_items : contains

    carts {
        int user_id PK
        int version "goes up on every change"
        array extra_allergens "said in chat"
        text extra_diet "said in chat"
    }
    cart_items {
        int user_id PK
        text dish_id PK
        text person_id PK "empty means the owner"
        text person_diet "a friend's own rule"
        array person_allergens "a friend's own rule"
        int quantity
    }
    confirmations {
        text id PK "random"
        int cart_version
        int total
        int level "2 is the second yes"
        time expires_at
        time used_at
    }
    orders {
        int id PK
        text confirmation_id UK
        int total
        time placed_at "the status comes from this"
        time cancelled_at
    }
```

- **The database repeats the important rules** (`CHECK`, `UNIQUE`, foreign keys), so a bug in our code can't store bad data.
- **Tokens are stored as hashes**, and passwords with Argon2id.
- **Orders copy** the dish name, price and address, so later edits don't change history.

## Trade-offs

| Decision | Why | What it costs |
|---|---|---|
| Order status is worked out from `placed_at`, with no background job | Always right, even after the server slept or restarted | Every order follows the same 5-minute timetable |
| Our own agent loop, no framework | About 400 lines that we can explain, and exact control of when a turn ends | We handle streaming and switching models ourselves |
| Genie uses its own MCP server | One set of tools and rules, and every chat also tests the MCP server | An extra step inside the same process |
| Claude's API over plain HTTP | Anthropic's library took 11 seconds to import on a laptop, and Render's free machine is slower | `agent/claude.py` translates the message format |
| Claude first, Gemini as the backup | Genie keeps answering when one company is busy | Two message formats to support, and tests for switching in the middle of a turn |
| Simple word search, no embeddings | Predictable, fast, free, and enough for 3,000 dishes | We maintain lists of synonyms and wish words |
| One process, rate limits in memory | Fits the free machine | A second process would need a shared store such as Redis |
| `/mcp/<token>` as well as `/mcp` with a header | ChatGPT and Claude connectors can't send a token header | The address is the key. We keep it out of our logs, but the hosting platform may log addresses. Tokens are per user and expire after 30 days |
| Group friends need no account | Joining takes seconds | Whoever has the link can add dishes. Only the host can order |
| Free hosting | No cost | Render sleeps when idle, so two monitors call `/healthz` every 5 minutes |

## What we would do next

- Real restaurants and payments in place of the dataset and the simulator.
- Labels for allergens the dataset doesn't cover, such as fish and sesame. Today we can only check the dish name, and we say so to the user.
- Login for MCP clients with OAuth, so nobody has to copy a token.
- Database migrations with a tool such as Alembic. We have made one change so far, with a script.
