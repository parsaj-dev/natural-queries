# HighErrorRate firing (local stack, 2026-12-10)

Driven with 7 minutes of /generate calls the mock LLM fails (`(fail)` in the question -> provider 500 -> API 502).

```json
{
    "status": "success",
    "data": {
        "alerts": [
            {
                "labels": {
                    "alertname": "HighErrorRate",
                    "severity": "page"
                },
                "annotations": {
                    "runbook": "docs/runbook.md#higherrorrate",
                    "summary": "More than 5% of requests are failing with 5xx"
                },
                "state": "firing",
                "activeAt": "2026-12-10T09:02:24.396335241Z",
                "value": "8.717948717948718e-01"
            }
        ]
    }
}
```
