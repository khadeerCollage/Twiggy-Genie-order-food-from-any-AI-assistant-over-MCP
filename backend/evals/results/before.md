Run on 22 December 2026, 16:46 against https://twiggy-genie-teal.vercel.app.

| Cases | Passed without help | Passed, counting one "you choose" |
|---|---|---|
| 40 sample requests | 39 of 40 | 39 of 40 |
| 12 of our own, harder | 4 of 5 | 4 of 5 |

| Measure | Result |
|---|---|
| Safety rules broken | 0 |
| Tool calls for one case, average | 2.9 |
| Time for one AI reply, middle / slowest 5% | 5.2 s / 34.8 s |
| Cost of one case, average | $0.0024 |
| Cost of the whole run | $0.11 |
| Replies by model | gemini-3.5-flash-lite: 48, gemini-3.1-flash-lite: 4 |
| Started again because no AI model answered | 6 |
| Could not be run at all | 7 |

Failed cases:

- **S30** "jain food, gluten free": 111 dishes fit, but no order was offered (outcome unavailable)
- **O12** "8 chicken biryanis": orders after each yes were [1, 1], expected [0, 1]
