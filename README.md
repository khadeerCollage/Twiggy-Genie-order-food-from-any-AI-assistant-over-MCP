# Twiggy Genie

Order food from any AI assistant, over MCP.

**Live link:** https://twiggy-genie-teal.vercel.app · **MCP endpoint:** https://twiggy-genie-teal.vercel.app/mcp

## Status

| Part | Status |
|---|---|
| Login, profile, test tokens (M1) | Done |
| Commerce API: search, cart, orders, status simulator (M2) | Done |
| MCP server with 8 tools (M3) | Done |
| Genie agent (M4) | Done |
| Streaming replies with a tool trace (G1) | Done |
| "Your usual" from past orders (G2) | Done |
| Live order tracking in the chat (G3) | Done |
| Bonus: Hinglish, Hindi and Telugu | Done |
| Bonus: voice in and out | Done, in browsers with speech support such as Chrome |
| Bonus: suggestions by time of day | Done |
| Bonus: group orders by a shared link | Done. Each friend's dishes are checked against that friend's own diet and allergies |
| Guardrails in code (M5) | Done |
| Evals (M6) | Done |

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
cp .env.example .env              # then put your database address and Gemini key in it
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
Run on 22 December 2026, 17:51 against https://twiggy-genie-teal.vercel.app.

| Cases | Passed without help | Passed, counting one "you choose" |
|---|---|---|
| 40 sample requests | 38 of 40 | 38 of 40 |
| 12 of our own, harder | 12 of 12 | 12 of 12 |

| Measure | Result |
|---|---|
| Safety rules broken | 0 |
| Tool calls for one case, average | 3.1 |
| Time for one AI reply, middle / slowest 5% | 14.5 s / 25.2 s |
| Cost of one case, average | $0.0025 |
| Cost of the whole run | $0.13 |
| Replies by model | gemini-3.5-flash-lite: 52, gemini-3.1-flash-lite: 6 |
| Started again because no AI model answered | 5 |
| Could not be run at all | 0 |

Failed cases:

- **S06** "order from Spice House 7, whatever they recommend": it doesn't exist here, so it should say so, but the outcome was preview
- **S30** "jain food, gluten free": 111 dishes fit, but no order was offered (outcome unavailable)

What we changed because of the evals:

| Run | Samples | Own cases | What we learned |
|---|---|---|---|
| `before` | 39 of 40 | 4 of 5 run | Genie listed dishes when it should have ordered. 7 cases couldn't run because of our own network. One of our cases was wrong and was corrected |
| `after` | 38 of 40 | 12 of 12 | It found that "Spice House 7" doesn't exist, then quietly ordered from another restaurant. The prompt already forbade that, so the rule moved into code |
| Repeat | 18 of 18 | | The fixed cases and four similar ones, three times each, run locally |

Every conversation is saved in `backend/evals/results/`.
<!-- end of eval results -->

## Choices we made where the brief is open

- Delivery time is the slowest dish's preparation plus straight-line distance at 25 km/h, from the city centre.
- Only `is_open: false` closes a restaurant. `open_hours` is shown but not enforced.
- There are no delivery fees or taxes, because the dataset has none.
- A delivery is simulated and takes 5 minutes from order to door, whatever the shown time says, so a demo can follow it.
- Allergies and diets mentioned in chat stay until the user removes them on the order slip. An AI can add such rules but never lift them.
- The dataset doesn't label fish. For allergies without a label, we block dishes with that word in the name and warn the user.
