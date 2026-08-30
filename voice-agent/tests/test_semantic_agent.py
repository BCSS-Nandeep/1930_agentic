"""Semantic brain + critic complements Hybrid B (no workflow authority to LLM)."""

from __future__ import annotations

import pytest

from app.agent.extraction import heuristic_extract
from app.agent.understanding import (
    amounts_in_text,
    critic_financial_patch,
    merge_semantic_over_heuristic,
    needs_semantic_brain,
    situation_to_patch,
    SituationModel,
)


def test_needs_semantic_brain_for_multi_amount_narrative():
    text = "मैं 2000 के प्रोडक्ट लिया फिर 10000 कट हुआ"
    assert needs_semantic_brain(text) is True
    assert len(amounts_in_text(text)) >= 2


def test_situation_to_patch_prefers_fraud_loss_role():
    data = {
        "confidence": 0.9,
        "amount_per_transaction": 2000,
        "competing_amounts": [
            {"value": 2000, "role": "product_price"},
            {"value": 10000, "role": "fraud_loss"},
        ],
    }
    text = "2000 product then 10000 cut"
    patch = situation_to_patch(data, text)
    assert patch["financial_loss.amount"] == 10000


@pytest.mark.asyncio
async def test_deterministic_critic_fixes_product_price():
    text = "मैं 2000 के एक प्रोडक्ट लिया था वह दबे तो मेरा अकाउंट से 10000 कट हुआ"
    proposed = {"financial_loss.amount": 2000.0, "financial_loss.occurred": True}
    fixed = await critic_financial_patch(text, proposed)
    assert fixed["financial_loss.amount"] == 10000.0


def test_semantic_merge_overrides_heuristic_amount():
    heuristic = {"financial_loss.amount": 2000.0, "financial_loss.occurred": True}
    semantic = SituationModel(
        confidence=0.85,
        patch={"financial_loss.amount": 10000.0, "financial_loss.occurred": True},
    )
    merged = merge_semantic_over_heuristic(heuristic, semantic, force_financial=True)
    assert merged["financial_loss.amount"] == 10000.0


def test_heuristic_alone_still_prefers_loss_after_scoring():
    text = (
        "मैं 2000 के एक प्रोडक्ट लिया था उनके बाद में एक प्रोडक्ट का "
        "डिलीवरी का मैसेज पर एक लिंक आया था वह दबे तो मेरा अकाउंट से 10000 कट हुआ"
    )
    patch = heuristic_extract(text, "2026-08-25T00:00:00+00:00")
    assert patch.get("financial_loss.amount") == 10000
