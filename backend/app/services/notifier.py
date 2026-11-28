"""Microsoft Teams alert dispatcher with a local mock receiver."""
from __future__ import annotations

import httpx

from app.core.config import settings


async def dispatch_case_alert(case: dict, webhook_url: str | None = None) -> dict:
    """Dispatch a Teams Adaptive Card when a case is flagged."""
    url = webhook_url or settings.teams_webhook_url
    card = {
        "type": "message",
        "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "content": {
                "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                "type": "AdaptiveCard",
                "version": "1.4",
                "body": [
                    {"type": "TextBlock", "text": "Hexaware TrustGuard: Identity Risk Alert", "weight": "Bolder", "size": "Medium", "color": "Attention"},
                    {"type": "FactSet", "facts": [
                        {"title": "Case", "value": str(case["external_ref"])},
                        {"title": "Candidate", "value": str(case["candidate_name"])},
                        {"title": "Risk", "value": str(case["risk_score"])},
                        {"title": "Decision", "value": str(case["risk_label"])},
                    ]}
                ]
            }
        }]
    }
    if not url:
        return {"dispatched": False, "reason": "No Teams webhook configured", "card": card}
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.post(url, json=card)
            return {"dispatched": response.is_success, "status_code": response.status_code}
    except Exception as exc:
        return {"dispatched": False, "reason": str(exc), "card": card}
