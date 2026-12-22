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
