# Evaluation report: batch final_eval

- Runs: 24 (completed 20, failed 4)
- Completion rate: 83.3% of attempts; 20/20 test cases completed (failed attempts are retried with --resume)
- Research time per run: avg 62.8s, median 64.2s, p90 77.7s; 100.0% of runs under 2 minutes
- Failure points (agent where failed runs stopped): {'financial': 2, 'market': 1, 'memo': 1}
- Schema-validation retries by agent: {'financial': 9, 'market': 0, 'tech': 0, 'traction': 0, 'risk': 0, 'memo': 3, 'verdict': 0}
- Avg seconds by agent: {'financial': 8.6, 'market': 5.0, 'tech': 8.1, 'traction': 5.1, 'risk': 12.0, 'memo': 13.6, 'verdict': 10.1, 'scenario_model': 0.0}
- Agreement with expected label (20 labelled cases): Managing Partner 55.0%, scenario model 75.0%
- Avg adjusted confidence: 0.84; runs with findings flagged for analyst review: 35.0%
- Models used (completed runs): {'groq/openai/gpt-oss-120b': 4, 'groq/openai/gpt-oss-20b': 16}

## Prioritised pipeline

| Rank | Case | Company | Priority | Exp. MOIC | Model | Partner | Expected | Time (s) |
|---|---|---|---|---|---|---|---|---|
| 1 | TC03 | Shiftwise | 67.5 | 4.01x | INVEST | REVIEW | INVEST | 58.0 |
| 2 | TC07 | Fleetly | 65.5 | 3.86x | INVEST | REVIEW | INVEST | 66.2 |
| 3 | TC01 | LedgerLoop | 64.0 | 3.74x | INVEST | REVIEW | INVEST | 23.8 |
| 4 | TC06 | AgriSense | 62.0 | 3.6x | INVEST | REVIEW | INVEST | 62.3 |
| 5 | TC04 | Kirana Credit | 60.5 | 3.49x | REVIEW | REVIEW | INVEST | 67.8 |
| 6 | TC05 | DevLens | 59.5 | 3.42x | REVIEW | REVIEW | INVEST | 65.9 |
| 7 | TC02 | ColdChainIQ | 58.0 | 3.32x | REVIEW | PASS | INVEST | 64.9 |
| 8 | TC11 | Brewlab | 50.0 | 2.78x | REVIEW | REVIEW | REVIEW | 63.6 |
| 9 | TC10 | TutorAI | 45.0 | 2.48x | REVIEW | REVIEW | REVIEW | 56.3 |
| 10 | TC08 | MindNest | 43.0 | 2.36x | REVIEW | REVIEW | REVIEW | 37.6 |
| 11 | TC09 | GreenGrid | 38.0 | 2.07x | REVIEW | REVIEW | REVIEW | 76.8 |
| 12 | TC13 | PetPal | 36.5 | 1.98x | PASS | PASS | REVIEW | 77.7 |
| 13 | TC12 | Docuverse | 35.0 | 1.91x | PASS | PASS | REVIEW | 92.2 |
| 14 | TC16 | SnackBox | 25.0 | 1.4x | PASS | PASS | PASS | 80.7 |
| 15 | TC19 | MetaMall | 24.5 | 1.37x | PASS | PASS | PASS | 62.3 |
| 16 | TC15 | QuantumChain | 23.0 | 1.3x | PASS | PASS | PASS | 53.5 |
| 17 | TC17 | EternaLife | 21.0 | 1.22x | PASS | PASS | PASS | 48.9 |
| 18 | TC14 | AeroDrive | 19.0 | 1.14x | PASS | PASS | PASS | 48.1 |
| 19 | TC20 | CryptoYield | 14.0 | 0.93x | PASS | PASS | PASS | 70.9 |
| 20 | TC18 | RideNow | 10.5 | 0.79x | PASS | PASS | PASS | 77.5 |

## Failed runs

- TC20: failed at **financial**: RateLimitError: Error code: 429 - {'error': {'message': 'Rate limit reached for model `openai/gpt-oss-20b` in organization `org_REDACTED` service tier `on_demand` on tokens per day (
- TC19: failed at **market**: RateLimitError: Error code: 429 - {'error': {'message': 'Rate limit reached for model `openai/gpt-oss-20b` in organization `org_REDACTED` service tier `on_demand` on tokens per day (
- TC18: failed at **financial**: RateLimitError: Error code: 429 - {'error': {'message': 'Rate limit reached for model `openai/gpt-oss-20b` in organization `org_REDACTED` service tier `on_demand` on tokens per day (
- TC08: failed at **memo**: Exception: Task failed guardrail validation after 2 retries. Last error: Your answer was not valid JSON for the required schema (No valid JSON object found in the answer.). Reply with ONLY one JSON ob