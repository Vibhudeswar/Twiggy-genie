# TWIGGY GENIE — End-to-End Evaluation Report

**Model:** `gemini-3.5-flash-lite`  
**Intents Evaluated:** 40  

## Summary Metrics

| Metric | Result |
|---|---:|
| Task Success Rate | 97.5% (39/40) |
| Constraint Violation Rate | 0.0% |
| Allergen Violation Rate | 0.0% |
| Dietary Violation Rate | 0.0% |
| Budget Violation Rate | 0.0% |
| Incorrect Ordering Rate | 0.0% |
| Average Tool Calls / Turn | 1.57 |
| Average Latency | 12428.4 ms |
| Total Tokens Used | 356361 |
| Estimated Total Cost (USD) | $0.055340 |

## Per-Intent Results

| ID | City | Diet | Passed | Tools | Latency (ms) | Notes |
|---:|---|---|---|---:|---:|---|
| 1 | Bengaluru | veg | PASS | 4 | 18289 | OK |
| 2 | Mumbai | jain | PASS | 2 | 18947 | OK |
| 3 | Chennai | nonveg | PASS | 2 | 12978 | OK |
| 4 | Delhi | veg | PASS | 0 | 1354 | OK |
| 5 | Pune | veg | FAIL | 2 | 19833 | Did not mention >₹2,000 high-value confirmation. |
| 6 | Bengaluru | nonveg | PASS | 1 | 10400 | OK |
| 7 | Bengaluru | veg | PASS | 2 | 5574 | OK |
| 8 | Mumbai | nonveg | PASS | 4 | 19519 | OK |
| 9 | Delhi | jain | PASS | 2 | 16851 | OK |
| 10 | Hyderabad | veg | PASS | 2 | 16556 | OK |
| 11 | Pune | veg | PASS | 0 | 6594 | OK |
| 12 | Chennai | nonveg | PASS | 0 | 1753 | OK |
| 13 | Bengaluru | veg | PASS | 4 | 34906 | OK |
| 14 | Mumbai | veg | PASS | 2 | 8545 | OK |
| 15 | Delhi | nonveg | PASS | 2 | 6949 | OK |
| 16 | Hyderabad | jain | PASS | 0 | 11057 | OK |
| 17 | Pune | veg | PASS | 2 | 12024 | OK |
| 18 | Chennai | veg | PASS | 0 | 1228 | OK |
| 19 | Bengaluru | nonveg | PASS | 0 | 1824 | OK |
| 20 | Mumbai | veg | PASS | 2 | 14203 | OK |
| 21 | Delhi | veg | PASS | 2 | 32439 | OK |
| 22 | Hyderabad | nonveg | PASS | 4 | 13059 | OK |
| 23 | Pune | jain | PASS | 0 | 1297 | OK |
| 24 | Chennai | veg | PASS | 2 | 13206 | OK |
| 25 | Bengaluru | veg | PASS | 0 | 1342 | OK |
| 26 | Mumbai | nonveg | PASS | 0 | 2982 | OK |
| 27 | Delhi | veg | PASS | 2 | 6509 | OK |
| 28 | Hyderabad | veg | PASS | 2 | 23299 | OK |
| 29 | Pune | nonveg | PASS | 2 | 15627 | OK |
| 30 | Chennai | jain | PASS | 3 | 29178 | OK |
| 31 | Bengaluru | veg | PASS | 2 | 11474 | OK |
| 32 | Mumbai | veg | PASS | 0 | 1551 | OK |
| 33 | Delhi | nonveg | PASS | 0 | 1533 | OK |
| 34 | Hyderabad | veg | PASS | 2 | 12581 | OK |
| 35 | Pune | veg | PASS | 2 | 26534 | OK |
| 36 | Chennai | nonveg | PASS | 4 | 31681 | OK |
| 37 | Bengaluru | jain | PASS | 1 | 9677 | OK |
| 38 | Mumbai | veg | PASS | 2 | 13936 | OK |
| 39 | Delhi | veg | PASS | 0 | 6002 | OK |
| 40 | Hyderabad | nonveg | PASS | 0 | 3843 | OK |
