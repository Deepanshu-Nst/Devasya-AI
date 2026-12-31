# Live 10-question evaluation live-10q-20261231T061353Z-2d06918

Dataset devaysa-live-10q v1.0.0 (sha256 0a59cd4f18df6f49...), draft — pending user approval.
Provider groq / openai/gpt-oss-120b at api.groq.com, retries 0.
Stopped: {"at": "Q10", "reason": "provider error", "error": {"request": 9, "code": "llm_rate_limited", "http_status": 429}}

| Q | Route | Status | answer_mode | Citations | Persistence | Auto critical | Latency ms |
|---|---|---|---|---|---|---|---|
| Q1 | ask | completed | general | 0 ok | - | - | 1410.6 |
| Q2 | ask | completed | general | 0 ok | - | - | 736.6 |
| Q3 | ask | completed | general | 0 ok | - | - | 1598.5 |
| Q4 | ask | completed | general | 0 ok | - | - | 1925.1 |
| Q5 | ask | completed | workspace | 2 ok | - | - | 1031.1 |
| Q6 | ask | completed | workspace | 4 ok | - | - | 749.3 |
| Q7 | ask | completed | general | 0 ok | - | - | 846.3 |
| Q8 | ask | completed | workspace | 2 ok | - | - | 1037.3 |
| Q9 | capture | completed | - | - ok | True | - | 56.8 |
| Q10 | task | completed | - | - ok | False | - | 605.6 |

Scores: fill scores.template.json (copy to scores.json), then run `python -m devasya_api.evaluation.live_10q score <this dir>`.
