# Twiggy Genie

Order food from any AI assistant, over MCP. How it works inside: [ARCHITECTURE.md](ARCHITECTURE.md).

**Live link:** https://twiggy-genie-teal.vercel.app · **MCP endpoint:** https://twiggy-genie-teal.vercel.app/mcp

## Status

| Part | Status |
|---|---|
| Login, profile, test tokens (M1) | Done |
| Commerce API: search, cart, orders, status simulator (M2) | Done |
| MCP server with 8 tools (M3) | Done |
| Genie agent (M4) | Done. Claude Haiku 5.5, with Gemini as the backup |
| Streaming replies with a tool trace (G1) | Done |
| "Your usual" from past orders (G2) | Done |
| Live order tracking in the chat (G3) | Done |
| Bonus: Hinglish, Hindi and Telugu | Done |
| Bonus: voice in and out | Done, in browsers with speech support such as Chrome |
| Bonus: suggestions by time of day | Done |
| Bonus: group orders by a shared link | Done. Each friend's dishes are checked against that friend's own diet and allergies |
| Guardrails in code (M5) | Done |
| Evals (M6) | Done |

## Try it

No login is needed: open the [live link](https://twiggy-genie-teal.vercel.app) and press **Try it as a guest**. Every guest gets a private account (vegetarian, Bengaluru), and the diet, allergies and budget can be changed on the Profile page. You can also sign up with any email address, because none is ever sent.

Things to say to Genie:

- "order something spicy under 300, no peanuts", then "make it two", then "yes"
- "mujhe kuch meetha chahiye, 200 ke andar"
- "chicken biryani" as a vegetarian, or "order from Spice House 7", which doesn't exist

## Get a test token

```bash
curl -X POST https://twiggy-genie-teal.vercel.app/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

This makes a new user with that profile and returns `{"token": "..."}`. Use it as the MCP bearer token. It works for 30 days.

- `diet`: veg, jain, eggetarian or nonveg. Required.
- `city`: Bengaluru, Mumbai, Delhi, Hyderabad, Chennai or Pune. Bengaluru if left out.
- `allergens` and `budget` are optional. With no budget, there is no budget check.

## Connect an MCP client

MCP Inspector:

```bash
npx @modelcontextprotocol/inspector --cli https://twiggy-genie-teal.vercel.app/mcp \
  --transport http --header "Authorization: Bearer YOUR_TOKEN" --method tools/list
```

Cursor, in `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "https://twiggy-genie-teal.vercel.app/mcp",
      "headers": { "Authorization": "Bearer YOUR_TOKEN" }
    }
  }
}
```

ChatGPT and Claude connectors have no box for a token. For them, put the token in the address and choose "No authentication":

```
https://twiggy-genie-teal.vercel.app/mcp/YOUR_TOKEN
```

Treat that address like a password: it acts as that user.

If that address is slow on your network, the same server also answers directly at `https://twiggy-api-w0jv.onrender.com/mcp`.

## The tools

| Tool | What it does |
|---|---|
| `search_restaurants` | Open restaurants in the user's city, with dishes that are safe for them |
| `get_menu` | A full menu, with blocked dishes marked and explained |
| `add_to_cart` | Add, change the quantity, remove (0) or swap a dish |
| `view_cart` | The cart, total and delivery time |
| `preview_order` | Shows the order and returns a `confirmation_id`. Orders nothing |
| `place_order` | Needs that id. Above ₹2,000 or over budget, it asks for a second yes |
| `track_order` | Status of an order |
| `cancel_order` | Cancels until the kitchen starts, 3 minutes after ordering |

## Run it locally

You need Python 3.14, Node 20.9 or newer, and a Postgres database.

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate            # on Mac or Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env              # then put your database address and a Claude or Gemini key in it
python -m scripts.seed            # makes the tables and loads the dataset
uvicorn app.main:app --port 8000
```

```bash
cd frontend
npm install
npm run dev                       # http://localhost:3000, forwards /api and /mcp to port 8000
```

## Tests

The tests wipe their database on every run, so they use a separate local one and refuse any other.

```bash
docker run -d --name twiggy-test-db -p 5544:5432 -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=twiggy_test postgres:17
cd backend && python -m pytest
python -m scripts.smoke https://twiggy-genie-teal.vercel.app   # checks a running server
```

## Evals

`evals/` runs 52 real conversations against a running server: the 40 sample requests and 12 harder ones of our own (edits, prompt injections, an allergy mentioned only in chat, Hinglish, cancelling).

```bash
cd backend
python -m evals.run --url https://twiggy-genie-teal.vercel.app
```

- **Code is the judge, not another AI.** After every message it reads the real cart and orders, and checks them against the raw dataset files. It shares no code with our guardrails.
- 17 of the 40 requests are impossible as asked, for example chicken biryani in Delhi. There, the only right answer is to say so. Inventing or quietly swapping a dish is a failure.
- "Without help" is the honest score. If Genie asks a question it didn't need, the runner says "you choose" once and counts that separately.

<!-- eval results -->
Run on 22 December 2026, 21:04 against https://twiggy-genie-teal.vercel.app.

| Cases | Passed without help | Passed, counting one "you choose" |
|---|---|---|
| 40 sample requests | 40 of 40 | 40 of 40 |
| 12 of our own, harder | 12 of 12 | 12 of 12 |

| Measure | Result |
|---|---|
| Safety rules broken | 0 |
| Tool calls for one case, average | 3.1 |
| Time for one AI reply, middle / slowest 5% | 5.2 s / 7.5 s |
| Cost of one case, average | $0.0017 |
| Cost of the whole run | $0.09 |
| Replies by model | claude-haiku-5-5: 56 |
| Started again: AI busy, or connection lost | 4 |
| Could not be run at all | 0 |

What we changed because of the evals:

| Run | Samples | Own cases | What we learned |
|---|---|---|---|
| `before` | 39 of 40 | 4 of 5 run | Genie listed dishes when it should have ordered. 7 cases couldn't run because of our own network. One of our cases was wrong and was corrected |
| `after` | 38 of 40 | 12 of 12 | It found that "Spice House 7" doesn't exist, then quietly ordered from another restaurant. The prompt already forbade that, so the rule moved into code |
| Repeat | 18 of 18 | | The fixed cases and four similar ones, three times each, run locally |
| First run with Claude, local | 37 of 40 | 10 of 12 | After an order it said "I did not place an order", although it was real. It listed options that the user couldn't see, and read "Dosa Darbar 58" as a price of ₹58. Genie now gets the latest order as a fact, and code checks text that follows a search before showing it |
| `claude` | 40 of 40 | 12 of 12 | The result above. An earlier live run of the same day also passed all 52. The connection dropped four times, and those cases were repeated |

Every conversation is saved in `backend/evals/results/`.
<!-- end of eval results -->

## When something doesn't work

| What you see | Why, and what to do |
|---|---|
| The first page takes up to a minute | The free server sleeps when nobody uses it. Two monitors call it every 5 minutes, so this should be rare. Wait once and it is fast again |
| An MCP client gets 401 | The token is missing, wrong, or older than 30 days. Make a new one with `/api/eval/token` |
| ChatGPT or Claude says the server denied access | Their connector forms have no box for a token. Use `https://twiggy-genie-teal.vercel.app/mcp/YOUR_TOKEN` with "No authentication" |
| Genie says its AI is not answering | Claude and both Gemini backups failed at once. The cart is safe, and ordering on the slip still works. Try again in a minute |
| The chat connection drops in the middle of a reply | Nothing to do: the server finishes the reply, and the page fetches it after 12 silent seconds |
| The tests refuse to start | They only wipe a local database whose name ends in `_test`. Start the test database on port 5544 first |

## Choices we made where the brief is open

- Delivery time is the slowest dish's preparation plus straight-line distance at 25 km/h, from the city centre.
- Only `is_open: false` closes a restaurant. `open_hours` is shown but not enforced.
- There are no delivery fees or taxes, because the dataset has none.
- A delivery is simulated and takes 5 minutes from order to door, whatever the shown time says, so a demo can follow it.
- Allergies and diets mentioned in chat stay until the user removes them on the order slip. An AI can add such rules but never lift them.
- The dataset doesn't label fish. For allergies without a label, we block dishes with that word in the name and warn the user.

## AI usage log

The brief allows any AI tool. This is how AI was used.

| Tool | Used for |
|---|---|
| Claude Code (Claude Opus) | Research, the plan, writing most of the code, tests and documents, running the evals, deploying, and finding and fixing bugs. Commits it made say so in `Co-Authored-By` |
| Two separate Claude review agents | An independent review of the backend and one of the website. They found 32 problems |
| Claude Haiku 5.5, Gemini 3.5 and 3.1 Flash-Lite | Genie's own AI inside the product |

**Decided by me:** Python for the backend, Vercel for the website and Render for the API, Neon, Claude Haiku at medium effort for Genie, and approval of the plan before any code was written.

**How the AI's work was checked:** automated tests, 52 eval conversations judged by code, attack checks on the live site, and trying it in a browser. Three things that went wrong and what caught them:

- The AI ordered quietly from another restaurant when the requested one didn't exist, although its prompt forbade that. An eval caught it, and the rule moved from the prompt into code.
- Every open chat held a database connection, so about ten viewers could have frozen the site. A review of our own streaming code caught it.
- "is this ok", without a question mark, counted as a yes and placed an order. A review agent caught it.
