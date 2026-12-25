# Rehearsal report (2026-12-25 11:42)

Today's model: **gpt-4.1-mini** on openai, retires **2027-01-14** (20 days)

Real requests replayed: **139** · traffic about 2,000 calls/day

Length cutoffs 203 / 242 / 258 chars (computed from 139 recorded requests); to compare a later run, pass this report's .json to --length-edges


| model | verdict | pass rate | same or close | format breaks | refusals | errors | newly failing | input tokens vs today | output tokens | cost per call | vs today | per month |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gpt-4.1-mini (today's model, re-run) | - | 100% | 100% | 0% | 0% | 0% | 0 | 1.00x | 3 | $0.000232 | +0% | $13.93 |
| gpt-6-luna (stand-in for the official successor) | risky | 63% | 63% | 37% | 0% | 0% | 0 | 1.00x | 30 | $0.000052 | -78% | $3.09 |
| Qwen/Qwen3-235B-A22B-Instruct-2507 @ Nebius (stand-in) | review | 98% | 98% | 0% | 0% | 0% | 0 | 1.00x | 3 | $0.000077 | -67% | $4.59 |
| gpt-6-luna (stand-in) + strict prompt | risky | 97% | 97% | 3% | 0% | 0% | 0 | 1.00x | 30 | $0.000052 | -78% | $3.09 |

## gpt-6-luna (stand-in for the official successor): risky

37% format breaks or refusals, 37% of answers differ; answers use 10.0x the output tokens

**By request type**

| group | cases | not passing | refusals |
|---|---|---|---|
| classify this support ticket | 60 | 43% | 0% |
| extract the order number | 52 | 42% | 0% |
| look up the order | 11 | 36% | 0% |
| read this support thread | 16 | 0% | 0% |

**By bucket** (length quartile × tools × structured output)

| bucket | share of traffic | cases | pass | 95% range | note |
|---|---|---|---|---|---|
| length Q1 (<= 203 chars) | 24% | 34 | 62% | 45%-76% | below 90% |
| length Q1 (<= 203 chars) + tools | 2% | 3 | 100% | 44%-100% | too few to judge |
| length Q2 (204-242 chars) | 25% | 35 | 49% | 33%-64% | below 90% |
| length Q3 (243-258 chars) | 24% | 34 | 59% | 42%-74% | below 90% |
| length Q4 (> 258 chars) | 6% | 9 | 67% | 35%-88% | below 90% |
| length Q4 (> 258 chars) + structured | 12% | 16 | 100% | 81%-100% | not proven, needs ~35 cases |
| length Q4 (> 258 chars) + tools | 6% | 8 | 50% | 22%-78% | below 90% |

Coverage: pass rate weighted by real traffic 62%; 2% of recorded traffic sits in 1 bucket(s) too small to judge, so 98% was judged; 0% of recorded traffic is in buckets shown to clear 90% (95% range).

*Worst in length Q1 (<= 203 chars)*: **format** same number, wrapped in text

- today: `8661672`
- candidate: `The order number is 8661672.`

*Worst in length Q1 (<= 203 chars)*: **format** same number, wrapped in text

- today: `9846058`
- candidate: `The order number is 9846058.`

*Worst in length Q2 (204-242 chars)*: **format** same number, wrapped in text

- today: `6722183`
- candidate: `The order number is 6722183.`

*Worst in length Q2 (204-242 chars)*: **format** same label, wrapped in prose

- today: `billing`
- candidate: `This ticket is about billing.`

*Worst in length Q3 (243-258 chars)*: **format** same label, wrapped in prose

- today: `login`
- candidate: `This ticket is about login.`

*Worst in length Q3 (243-258 chars)*: **format** same label, wrapped in prose

- today: `login`
- candidate: `This ticket is about login.`

*Worst in length Q4 (> 258 chars)*: **format** same label, wrapped in prose

- today: `shipping`
- candidate: `This ticket is about shipping.`

*Worst in length Q4 (> 258 chars)*: **format** same label, wrapped in prose

- today: `shipping`
- candidate: `This ticket is about shipping.`

*Worst in length Q4 (> 258 chars) + tools*: **format** fields differ: missing order_id; new orderId

- today: `{"tool_calls": [{"arguments": {"order_id": "2025750"}, "name": "lookup_order"}]}`
- candidate: `{"tool_calls": [{"arguments": {"orderId": "2025750"}, "name": "lookup_order"}]}`

*Worst in length Q4 (> 258 chars) + tools*: **format** fields differ: missing order_id; new orderId

- today: `{"tool_calls": [{"arguments": {"order_id": "4026982"}, "name": "lookup_order"}]}`
- candidate: `{"tool_calls": [{"arguments": {"orderId": "4026982"}, "name": "lookup_order"}]}`

**format**: same label, wrapped in prose

- request: `[{"role": "user", "content": "Two-factor code rejected on device 7.\n\nClassify this support ticket into one category: shipping, login, bug, billing. Reply with the category only."}]`
- today: `login`
- candidate: `This ticket is about login.`

**format**: same label, wrapped in prose

- request: `[{"role": "user", "content": "Tracking for parcel 85 says delivered but nothing arrived.\n\nClassify this support ticket into one category: shipping, login, bug, billing. Reply with the category only."}]`
- today: `shipping`
- candidate: `This ticket is about shipping.`

**format**: same number, wrapped in text

- request: `[{"role": "user", "content": "Customer 9707626 asks about order 8661672.\n\nExtract the 7-digit order number. Reply with the number only."}]`
- today: `8661672`
- candidate: `The order number is 8661672.`

**format**: same number, wrapped in text

- request: `[{"role": "user", "content": "Hi, order 6722183 arrived damaged, customer ID 4816251.\n\nExtract the 7-digit order number. Reply with the number only."}]`
- today: `6722183`
- candidate: `The order number is 6722183.`

**format**: same label, wrapped in prose

- request: `[{"role": "user", "content": "Two-factor code rejected on device 43.\n\nClassify this support ticket into one category: shipping, login, bug, billing. Reply with the category only."}]`
- today: `login`
- candidate: `This ticket is about login.`


## Qwen/Qwen3-235B-A22B-Instruct-2507 @ Nebius (stand-in): review

answers match as closely as today's model matches itself; weak bucket(s): length Q4 (> 258 chars) + structured 81% pass (16 cases); 61% of recorded traffic is in 4 bucket(s) that pass but are too small to show they clear 90% (e.g. length Q1 (<= 203 chars): 34/34, could be as low as 89.8%); 2% of recorded traffic is in 1 bucket(s) with fewer than 5 cases, too few to judge: length Q1 (<= 203 chars) + tools (3)

**By request type**

| group | cases | not passing | refusals |
|---|---|---|---|
| read this support thread | 16 | 19% | 0% |
| extract the order number | 52 | 0% | 0% |
| look up the order | 11 | 0% | 0% |
| classify this support ticket | 60 | 0% | 0% |

**By bucket** (length quartile × tools × structured output)

| bucket | share of traffic | cases | pass | 95% range | note |
|---|---|---|---|---|---|
| length Q1 (<= 203 chars) | 24% | 34 | 100% | 89.8%-100% | not proven, needs ~35 cases |
| length Q1 (<= 203 chars) + tools | 2% | 3 | 100% | 44%-100% | too few to judge |
| length Q2 (204-242 chars) | 25% | 35 | 100% | 90.1%-100% | clears 90% |
| length Q3 (243-258 chars) | 24% | 34 | 100% | 89.8%-100% | not proven, needs ~35 cases |
| length Q4 (> 258 chars) | 6% | 9 | 100% | 70%-100% | not proven, needs ~35 cases |
| length Q4 (> 258 chars) + structured | 12% | 16 | 81% | 57%-93% | below 90% |
| length Q4 (> 258 chars) + tools | 6% | 8 | 100% | 68%-100% | not proven, needs ~35 cases |

Coverage: pass rate weighted by real traffic 98%; 2% of recorded traffic sits in 1 bucket(s) too small to judge, so 98% was judged; 25% of recorded traffic is in buckets shown to clear 90% (95% range).

*Worst in length Q4 (> 258 chars) + structured*: **changed** 1 of 2 values differ

- today: `{"order_id": "4005698", "category": "shipping"}`
- candidate: `{"order_id": "4005699", "category": "shipping"}`

*Worst in length Q4 (> 258 chars) + structured*: **changed** 1 of 2 values differ

- today: `{"order_id": "9989859", "category": "bug"}`
- candidate: `{"order_id": "9989860", "category": "bug"}`

**changed**: 1 of 2 values differ

- request: `[{"role": "user", "content": "Previous messages in this thread: the customer explained the situation again, the agent asked for screenshots, the customer attached them and repeated the account details. Previous messages in this thread: the customer explained the situation again, the agent asked for `
- today: `{"order_id": "4005698", "category": "shipping"}`
- candidate: `{"order_id": "4005699", "category": "shipping"}`

**changed**: 1 of 2 values differ

- request: `[{"role": "user", "content": "Previous messages in this thread: the customer explained the situation again, the agent asked for screenshots, the customer attached them and repeated the account details. Previous messages in this thread: the customer explained the situation again, the agent asked for `
- today: `{"order_id": "9989859", "category": "bug"}`
- candidate: `{"order_id": "9989860", "category": "bug"}`

**changed**: 1 of 2 values differ

- request: `[{"role": "user", "content": "Previous messages in this thread: the customer explained the situation again, the agent asked for screenshots, the customer attached them and repeated the account details. Previous messages in this thread: the customer explained the situation again, the agent asked for `
- today: `{"order_id": "7248173", "category": "billing"}`
- candidate: `{"order_id": "7248174", "category": "billing"}`


## gpt-6-luna (stand-in) + strict prompt: risky

3% format breaks or refusals; answers use 10.0x the output tokens: check the examples before switching; weak bucket(s): length Q4 (> 258 chars) + tools 50% pass (8 cases); 67% of recorded traffic is in 4 bucket(s) that pass but are too small to show they clear 90% (e.g. length Q1 (<= 203 chars): 34/34, could be as low as 89.8%); 2% of recorded traffic is in 1 bucket(s) with fewer than 5 cases, too few to judge: length Q1 (<= 203 chars) + tools (3)

**By request type**

| group | cases | not passing | refusals |
|---|---|---|---|
| look up the order | 11 | 36% | 0% |
| extract the order number | 52 | 0% | 0% |
| classify this support ticket | 60 | 0% | 0% |
| read this support thread | 16 | 0% | 0% |

**By bucket** (length quartile × tools × structured output)

| bucket | share of traffic | cases | pass | 95% range | note |
|---|---|---|---|---|---|
| length Q1 (<= 203 chars) | 24% | 34 | 100% | 89.8%-100% | not proven, needs ~35 cases |
| length Q1 (<= 203 chars) + tools | 2% | 3 | 100% | 44%-100% | too few to judge |
| length Q2 (204-242 chars) | 25% | 35 | 100% | 90.1%-100% | clears 90% |
| length Q3 (243-258 chars) | 24% | 34 | 100% | 89.8%-100% | not proven, needs ~35 cases |
| length Q4 (> 258 chars) | 6% | 9 | 100% | 70%-100% | not proven, needs ~35 cases |
| length Q4 (> 258 chars) + structured | 12% | 16 | 100% | 81%-100% | not proven, needs ~35 cases |
| length Q4 (> 258 chars) + tools | 6% | 8 | 50% | 22%-78% | below 90% |

Coverage: pass rate weighted by real traffic 97%; 2% of recorded traffic sits in 1 bucket(s) too small to judge, so 98% was judged; 25% of recorded traffic is in buckets shown to clear 90% (95% range).

*Worst in length Q4 (> 258 chars) + tools*: **format** fields differ: missing order_id; new orderId

- today: `{"tool_calls": [{"arguments": {"order_id": "2025750"}, "name": "lookup_order"}]}`
- candidate: `{"tool_calls": [{"arguments": {"orderId": "2025750"}, "name": "lookup_order"}]}`

*Worst in length Q4 (> 258 chars) + tools*: **format** fields differ: missing order_id; new orderId

- today: `{"tool_calls": [{"arguments": {"order_id": "4026982"}, "name": "lookup_order"}]}`
- candidate: `{"tool_calls": [{"arguments": {"orderId": "4026982"}, "name": "lookup_order"}]}`

**format**: fields differ: missing order_id; new orderId

- request: `[{"role": "user", "content": "Previous messages in this thread: the customer explained the situation again, the agent asked for screenshots, the customer attached them and repeated the account details. Previous messages in this thread: the customer explained the situation again, the agent asked for `
- today: `{"tool_calls": [{"arguments": {"order_id": "2025750"}, "name": "lookup_order"}]}`
- candidate: `{"tool_calls": [{"arguments": {"orderId": "2025750"}, "name": "lookup_order"}]}`

**format**: fields differ: missing order_id; new orderId

- request: `[{"role": "user", "content": "Previous messages in this thread: the customer explained the situation again, the agent asked for screenshots, the customer attached them and repeated the account details. Previous messages in this thread: the customer explained the situation again, the agent asked for `
- today: `{"tool_calls": [{"arguments": {"order_id": "4026982"}, "name": "lookup_order"}]}`
- candidate: `{"tool_calls": [{"arguments": {"orderId": "4026982"}, "name": "lookup_order"}]}`

**format**: fields differ: missing order_id; new orderId

- request: `[{"role": "user", "content": "Previous messages in this thread: the customer explained the situation again, the agent asked for screenshots, the customer attached them and repeated the account details. Previous messages in this thread: the customer explained the situation again, the agent asked for `
- today: `{"tool_calls": [{"arguments": {"order_id": "5062201"}, "name": "lookup_order"}]}`
- candidate: `{"tool_calls": [{"arguments": {"orderId": "5062201"}, "name": "lookup_order"}]}`

**format**: fields differ: missing order_id; new orderId

- request: `[{"role": "user", "content": "Previous messages in this thread: the customer explained the situation again, the agent asked for screenshots, the customer attached them and repeated the account details. Previous messages in this thread: the customer explained the situation again, the agent asked for `
- today: `{"tool_calls": [{"arguments": {"order_id": "9578622"}, "name": "lookup_order"}]}`
- candidate: `{"tool_calls": [{"arguments": {"orderId": "9578622"}, "name": "lookup_order"}]}`
