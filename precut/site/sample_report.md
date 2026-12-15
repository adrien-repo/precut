# Rehearsal report (2026-12-15 14:27)

Today's model: **gpt-4.1-mini** on openai, retires **2027-01-14** (30 days) · Real requests replayed: **120** · traffic about 20,000 calls/day · Pass criteria: judge deepseek-ai/DeepSeek-V4-Pro @ Nebius (another model family), pass at >= 0.85

| model | verdict | pass rate | same or close | format breaks | refusals | errors | newly failing | input tokens vs today | output tokens | cost per call | vs today | per month |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gpt-4.1-mini (today's model, re-run) | - | 100% | 100% | 0% | 0% | 0% | 0 | 1.00x | 2 | $0.000611 | +0% | $366.30 |
| gpt-6-luna @ OpenAI (official successor) | risky | 58% | 58% | 42% | 0% | 0% | 0 | 1.00x | 27 | $0.000164 | -73% | $98.26 |
| Qwen/Qwen3-235B-A22B-Instruct-2507 @ Nebius | review | 93% | 93% | 0% | 0% | 0% | 0 | 1.00x | 2 | $0.000304 | -50% | $182.34 |
| gpt-6-luna @ OpenAI (official successor) + new prompt | review | 100% | 100% | 0% | 0% | 0% | 0 | 1.00x | 6 | $0.00016 | -74% | $95.85 |
| Qwen/Qwen3-235B-A22B-Instruct-2507 @ Nebius + new prompt | review | 93% | 93% | 0% | 0% | 0% | 0 | 1.00x | 2 | $0.000304 | -50% | $182.34 |
| gpt-4.1-mini (today's model) + new prompt | safe | 100% | 100% | 0% | 0% | 0% | 0 | 1.00x | 2 | $0.00061 | -0% | $366.24 |

## gpt-6-luna @ OpenAI (official successor): risky

58% of cases pass (gate 90%); answers use 10.8x the output tokens

**By request type**

| group | cases | not passing | refusals |
|---|---|---|---|
| ticket issue about login | 2 | 100% | 0% |
| ticket issue about feature | 13 | 54% | 0% |
| extract the order id | 40 | 45% | 0% |
| ticket issue about shipping | 7 | 43% | 0% |
| ticket issue about bug | 18 | 39% | 0% |
| return json with fields | 40 | 32% | 0% |

**format**: same label, wrapped in prose · judge 0.60: same value, different format

- request: `[{"role": "user", "content": "Classify this support ticket into one category: shipping, login, bug, feature request. One word.\n\nTicket #1: App crashes when uploading a profile photo."}]`
- today: `bug`
- candidate: `This ticket is about bug.`

**format**: same number, wrapped in text · judge 0.60: same value, different format

- request: `[{"role": "user", "content": "Hi team, my package from Tuesday still shows label created. Reference #8492014, tracking 1Z999AA10123456784.\n\nExtract the 7-digit order number. Answer with the number only."}]`
- today: `8492014`
- candidate: `The 7-digit order number is 8492014.`

**format**: same label, wrapped in prose · judge 0.60: same value, different format

- request: `[{"role": "user", "content": "Classify this support ticket into one category: shipping, login, bug, feature request. One word.\n\nTicket #4: Would love dark mode on the mobile app!"}]`
- today: `feature request`
- candidate: `This ticket is about feature request.`

**format**: same number, wrapped in text · judge 0.60: same value, different format

- request: `[{"role": "user", "content": "Wrong item arrived in box 2 of order 5109382. Please send a return label.\n\nExtract the 7-digit order number. Answer with the number only."}]`
- today: `5109382`
- candidate: `The 7-digit order number is 5109382.`

**format**: same label, wrapped in prose · judge 0.60: same value, different format

- request: `[{"role": "user", "content": "Classify this support ticket into one category: shipping, login, bug, feature request. One word.\n\nTicket #13: Courier left the box at the wrong building."}]`
- today: `shipping`
- candidate: `This ticket is about shipping.`

## Qwen/Qwen3-235B-A22B-Instruct-2507 @ Nebius: review

93% pass, above the 90% gate but below today's model (100%): 8 case(s) to look at

**By request type**

| group | cases | not passing | refusals |
|---|---|---|---|
| extract the order id | 40 | 12% | 0% |
| return json with fields | 40 | 8% | 0% |
| ticket issue about bug | 18 | 0% | 0% |
| ticket issue about feature | 13 | 0% | 0% |
| ticket issue about shipping | 7 | 0% | 0% |
| ticket issue about login | 2 | 0% | 0% |

**changed**: 4057127 -> 9910422 · judge 0.20: different value

- request: `[{"role": "user", "content": "Customer ID 9910422 calling about order 4057127 (RMA #3301928).\n\nExtract the 7-digit order number. Answer with the number only."}]`
- today: `4057127`
- candidate: `9910422`

**changed**: 2773595 -> 8841209 · judge 0.20: different value

- request: `[{"role": "user", "content": "Customer ID 8841209 asking for status on order 2773595 (ticket #1104920).\n\nExtract the 7-digit order number. Answer with the number only."}]`
- today: `2773595`
- candidate: `8841209`

**changed**: 2859148 -> 7730194 · judge 0.20: different value

- request: `[{"role": "user", "content": "Customer ID 7730194 reported damaged packaging on order 2859148.\n\nExtract the 7-digit order number. Answer with the number only."}]`
- today: `2859148`
- candidate: `7730194`

**changed**: 6106853 -> 4401928 · judge 0.20: different value

- request: `[{"role": "user", "content": "Customer ID 4401928 needs an address update for order 6106853.\n\nExtract the 7-digit order number. Answer with the number only."}]`
- today: `6106853`
- candidate: `4401928`

**changed**: 3126976 -> 6520183 · judge 0.20: different value

- request: `[{"role": "user", "content": "Customer ID 6520183 requested expedited shipping on order 3126976.\n\nExtract the 7-digit order number. Answer with the number only."}]`
- today: `3126976`
- candidate: `6520183`

## gpt-6-luna @ OpenAI (official successor) + new prompt: review

answers match; answers use 2.4x the output tokens: check the examples before switching

**By request type**

| group | cases | not passing | refusals |
|---|---|---|---|
| extract the order id | 40 | 0% | 0% |
| ticket issue about bug | 18 | 0% | 0% |
| return json with fields | 40 | 0% | 0% |
| ticket issue about feature | 13 | 0% | 0% |
| ticket issue about shipping | 7 | 0% | 0% |
| ticket issue about login | 2 | 0% | 0% |

## Qwen/Qwen3-235B-A22B-Instruct-2507 @ Nebius + new prompt: review

93% pass, above the 90% gate but below today's model (100%): 8 case(s) to look at

**By request type**

| group | cases | not passing | refusals |
|---|---|---|---|
| extract the order id | 40 | 12% | 0% |
| return json with fields | 40 | 8% | 0% |
| ticket issue about bug | 18 | 0% | 0% |
| ticket issue about feature | 13 | 0% | 0% |
| ticket issue about shipping | 7 | 0% | 0% |
| ticket issue about login | 2 | 0% | 0% |

**changed**: 4057127 -> 9910422 · judge 0.20: different value

- request: `[{"role": "user", "content": "Customer ID 9910422 calling about order 4057127 (RMA #3301928).\n\nExtract the 7-digit order number. Answer with the number only."}]`
- today: `4057127`
- candidate: `9910422`

**changed**: 2773595 -> 8841209 · judge 0.20: different value

- request: `[{"role": "user", "content": "Customer ID 8841209 asking for status on order 2773595 (ticket #1104920).\n\nExtract the 7-digit order number. Answer with the number only."}]`
- today: `2773595`
- candidate: `8841209`

**changed**: 2859148 -> 7730194 · judge 0.20: different value

- request: `[{"role": "user", "content": "Customer ID 7730194 reported damaged packaging on order 2859148.\n\nExtract the 7-digit order number. Answer with the number only."}]`
- today: `2859148`
- candidate: `7730194`

**changed**: 6106853 -> 4401928 · judge 0.20: different value

- request: `[{"role": "user", "content": "Customer ID 4401928 needs an address update for order 6106853.\n\nExtract the 7-digit order number. Answer with the number only."}]`
- today: `6106853`
- candidate: `4401928`

**changed**: 3126976 -> 6520183 · judge 0.20: different value

- request: `[{"role": "user", "content": "Customer ID 6520183 requested expedited shipping on order 3126976.\n\nExtract the 7-digit order number. Answer with the number only."}]`
- today: `3126976`
- candidate: `6520183`

## gpt-4.1-mini (today's model) + new prompt: safe

answers match as closely as today's model matches itself

**By request type**

| group | cases | not passing | refusals |
|---|---|---|---|
| extract the order id | 40 | 0% | 0% |
| ticket issue about bug | 18 | 0% | 0% |
| return json with fields | 40 | 0% | 0% |
| ticket issue about feature | 13 | 0% | 0% |
| ticket issue about shipping | 7 | 0% | 0% |
| ticket issue about login | 2 | 0% | 0% |
