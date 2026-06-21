"""
Prompt templates package — all LLM prompts live here, not in application code.

Rationale:
- Prompts are versioned alongside code
- Templates can be evaluated and A/B tested via LangSmith
- Separation makes it easy to swap models without touching application logic

Structure:
- classification.py  — complaint classification prompts
- retrieval.py       — retrieval planning prompts
- analysis.py        — case analysis prompts
- drafting.py        — response drafting prompts
- verification.py    — citation verification prompts
- risk_check.py      — risk guardrail prompts
"""
