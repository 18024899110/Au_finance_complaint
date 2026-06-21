"""
LangGraph node implementations — 13-node complaint analysis workflow.

Node execution order:
  load_case → redact_pii → classify_case → plan_retrieval → retrieve_evidence
  → rerank_evidence → analyse_complaint → draft_response → verify_citations
  → check_risk → [conditional] → create_review_task? → finalise

ComplaintGraphRunner holds injected dependencies (sync DB session, LLM, embedder)
and exposes each node as a bound method for clean StateGraph registration.

All DB operations use synchronous SQLAlchemy (psycopg2 driver) because this
module runs inside a Celery task (synchronous context).
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy import update as sa_update
from sqlalchemy.orm import Session

logger = structlog.get_logger(__name__)


# ── PII redaction patterns (Australian financial context) ─────────────────────

_PII_PATTERNS: list[tuple[re.Pattern, str]] = [
    # Australian Tax File Number: NNN NNN NNN
    (re.compile(r"\b\d{3}\s\d{3}\s\d{3}\b"), "[TFN REDACTED]"),
    # BSB: NNN-NNN
    (re.compile(r"\b\d{3}-\d{3}\b"), "[BSB REDACTED]"),
    # Email addresses
    (re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}"), "[EMAIL REDACTED]"),
    # AU mobile: 04XX XXX XXX or +614XX XXX XXX
    (re.compile(r"\b04\d{8}\b"), "[PHONE REDACTED]"),
    (re.compile(r"\+614\d{8}\b"), "[PHONE REDACTED]"),
    # AU landlines: 02/03/07/08 XXXX XXXX
    (re.compile(r"\b0[23789]\d{8}\b"), "[PHONE REDACTED]"),
]

_RRF_K = 60    # RRF constant — dampens rank-1 dominance
_TOP_K = 15    # Results per search type per query

_PII_LABEL_MAP = {
    r"\b\d{3}\s\d{3}\s\d{3}\b": "tfn",
    r"\b\d{3}-\d{3}\b": "bsb",
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}": "email",
    r"\b04\d{8}\b": "mobile_phone",
    r"\+614\d{8}\b": "mobile_phone_intl",
    r"\b0[23789]\d{8}\b": "landline_phone",
}


class ComplaintGraphRunner:
    """
    Dependency container and node implementation for the complaint analysis graph.

    Instantiated once per workflow execution. The Celery task creates the sync DB
    session and passes it in — session lifecycle is owned by the task.
    """

    def __init__(self, session: Session, run_id: str, tenant_id: str) -> None:
        self.session = session
        self.run_id = uuid.UUID(run_id)
        self.tenant_id = uuid.UUID(tenant_id)
        self._step_counter = 0

        from langchain_openai import ChatOpenAI

        self.llm = ChatOpenAI(
            model=os.environ.get("LLM_MODEL", "gpt-4o-mini"),
            temperature=0,
            timeout=60,
            max_retries=2,
        )

    @property
    def _embedder(self):
        if not hasattr(self, "_embedder_instance"):
            from packages.ingestion.embedder import EmbeddingClient
            self._embedder_instance = EmbeddingClient()
        return self._embedder_instance

    # ── Search helpers ────────────────────────────────────────────────────────

    def _embed_to_str(self, query: str) -> str:
        vec = self._embedder.embed_query(query)
        return "[" + ",".join(f"{x:.8f}" for x in vec) + "]"

    def _vec_search(self, emb_str: str, top_k: int) -> list:
        from sqlalchemy import text as sa_text
        try:
            return self.session.execute(
                sa_text("""
                    SELECT chunk_id::text, content, document_id::text,
                           document_title, document_type, section_title, page_number
                    FROM chunks
                    WHERE tenant_id = CAST(:tid AS uuid)
                      AND superseded = false
                      AND embedding IS NOT NULL
                    ORDER BY embedding <=> CAST(:emb AS vector)
                    LIMIT :topk
                """),
                {"emb": emb_str, "tid": str(self.tenant_id), "topk": top_k},
            ).fetchall()
        except Exception as exc:
            logger.warning("vector_search.failed", error=str(exc))
            return []

    def _kw_search(self, query: str, top_k: int) -> list:
        from sqlalchemy import text as sa_text
        try:
            return self.session.execute(
                sa_text("""
                    SELECT chunk_id::text, content, document_id::text,
                           document_title, document_type, section_title, page_number
                    FROM chunks
                    WHERE tenant_id = CAST(:tid AS uuid)
                      AND superseded = false
                      AND similarity(content, :q) > 0.05
                    ORDER BY similarity(content, :q) DESC
                    LIMIT :topk
                """),
                {"q": query, "tid": str(self.tenant_id), "topk": top_k},
            ).fetchall()
        except Exception as exc:
            logger.warning("keyword_search.failed", error=str(exc))
            return []

    def _accumulate_rrf(
        self,
        rows: list,
        rrf_scores: dict[str, float],
        chunk_data: dict[str, dict],
    ) -> None:
        for rank, row in enumerate(rows):
            cid = str(row.chunk_id)
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (_RRF_K + rank + 1)
            #多次命中则分数叠加
            if cid not in chunk_data:
                chunk_data[cid] = dict(row._mapping)

    # ── Step tracking ─────────────────────────────────────────────────────────

    def _start_step(
        self, node_name: str, input_snapshot: dict | None = None
    ) -> tuple[uuid.UUID, datetime]:
        from app.models.workflow import WorkflowStep, WorkflowRun
        #开始节点 做数据库记录
        step_id = uuid.uuid4()
        started_at = datetime.now(timezone.utc)
        step = WorkflowStep(
            step_id=step_id,
            run_id=self.run_id,
            step_order=self._step_counter,
            node_name=node_name,
            status="running",
            started_at=started_at,
            input_snapshot=input_snapshot or {},
        )
        self.session.add(step)
        self.session.execute(
            sa_update(WorkflowRun)
            .where(WorkflowRun.run_id == self.run_id)
            .values(current_node=node_name)
        )
        self.session.flush()
        self._step_counter += 1
        logger.info("node.started", node=node_name, order=self._step_counter - 1)
        return step_id, started_at

    def _complete_step(
        self,
        step_id: uuid.UUID,
        started_at: datetime,
        output_snapshot: dict | None = None,
    ) -> None:
        from app.models.workflow import WorkflowStep

        completed = datetime.now(timezone.utc)
        duration_ms = int((completed - started_at).total_seconds() * 1000)
        self.session.execute(
            sa_update(WorkflowStep)
            .where(WorkflowStep.step_id == step_id)
            .values(
                status="completed",
                completed_at=completed,
                duration_ms=duration_ms,
                output_snapshot=output_snapshot or {},
            )
        )
        self.session.flush()

    def _fail_step(
        self, step_id: uuid.UUID, started_at: datetime, error: str
    ) -> None:
        from app.models.workflow import WorkflowStep

        completed = datetime.now(timezone.utc)
        duration_ms = int((completed - started_at).total_seconds() * 1000)
        self.session.execute(
            sa_update(WorkflowStep)
            .where(WorkflowStep.step_id == step_id)
            .values(
                status="failed",
                completed_at=completed,
                duration_ms=duration_ms,
                error=error[:2000],
            )
        )
        self.session.flush()

    # ── Node 1: load_case ─────────────────────────────────────────────────────
    # 就是确认case存在 检查跨租户访问 所以不用返回任何东西 是个纯验证节点

    def load_case(self, state) -> dict:
        """Validate case access. State was pre-populated by the Celery task."""
        step_id, started_at = self._start_step(
            "load_case", {"case_id": state.case_id}
        )
        try:
            from app.models.case import Case

            case = self.session.get(Case, uuid.UUID(state.case_id))
            if case is None:
                raise ValueError(f"Case {state.case_id} not found")
            if str(case.tenant_id) != str(self.tenant_id):
                raise PermissionError("Cross-tenant case access denied")

            self._complete_step(
                step_id, started_at,
                {"status": case.status, "priority": case.priority},
            )
            logger.info("load_case.ok", case_id=state.case_id, status=case.status)
            return {}
        except Exception as exc:
            self._fail_step(step_id, started_at, str(exc))
            raise

    # ── Node 2: redact_pii ────────────────────────────────────────────────────

    def redact_pii(self, state) -> dict:
        """Regex-based PII detection and redaction for Australian financial context."""
        step_id, started_at = self._start_step("redact_pii")
        try:
            text = state.complaint_text
            detected: list[str] = []

            for pattern, replacement in _PII_PATTERNS:
                if pattern.search(text):
                    label = _PII_LABEL_MAP.get(pattern.pattern, "pii")
                    if label not in detected:
                        detected.append(label)
                    text = pattern.sub(replacement, text)
                    #替换操作 

            self._complete_step(
                step_id, started_at,
                {"pii_types_detected": detected, "redacted_length": len(text)},
            )
            return {"redacted_text": text, "pii_fields_detected": detected}
            #langgraph会将返回的结果自动合并到state中
        except Exception as exc:
            self._fail_step(step_id, started_at, str(exc))
            raise

    # ── Node 3: classify_case ─────────────────────────────────────────────────

    def classify_case(self, state) -> dict:
        """LLM-based complaint classification → CaseClassification schema."""
        step_id, started_at = self._start_step("classify_case")
        try:
            from langchain_core.output_parsers import JsonOutputParser
            from packages.prompts.classification import CLASSIFICATION_PROMPT
            from packages.schemas.workflow_state import CaseClassification, RiskFlag

            chain = CLASSIFICATION_PROMPT | self.llm | JsonOutputParser()
            raw = chain.invoke({
                "product_area": state.product_area or "unknown",
                "complaint_channel": state.complaint_channel or "unknown",
                "redacted_text": state.redacted_text or state.complaint_text,
            })

            flags = [
                RiskFlag(
                    flag_type=f.get("flag_type", "unknown"),
                    description=f.get("description", ""),
                    severity=f.get("severity", "medium"),
                )
                for f in raw.get("risk_flags", [])
                if isinstance(f, dict)
            ]

            classification = CaseClassification(
                category=raw.get("category", "general_complaint"),
                product_area=raw.get("product_area", state.product_area or "other"),
                confidence=float(raw.get("confidence", 0.5)),
                risk_score=float(raw.get("risk_score", 0.3)),
                requires_review=bool(raw.get("requires_review", False)),
                risk_flags=flags,
            )

            summary = raw.get("summary") or (
                f"{classification.category.replace('_', ' ').title()} — "
                f"{classification.product_area.replace('_', ' ')} — "
                f"confidence {classification.confidence:.0%}"
            )

            self._complete_step(
                step_id, started_at,
                {
                    "category": classification.category,
                    "confidence": classification.confidence,
                    "risk_score": classification.risk_score,
                    "requires_review": classification.requires_review,
                },
            )
            return {"case_classification": classification, "case_summary": summary}
        except Exception as exc:
            self._fail_step(step_id, started_at, str(exc))
            raise

    # ── Node 4: plan_retrieval ────────────────────────────────────────────────
    #把案件信息交给 LLM，让它生成 3 条专业的搜索查询语句，为下一步检索政策文档做准备
    def plan_retrieval(self, state) -> dict:
        """Generate targeted retrieval queries from the complaint classification."""
        step_id, started_at = self._start_step("plan_retrieval")
        try:
            from langchain_core.output_parsers import JsonOutputParser
            from langchain_core.prompts import ChatPromptTemplate

            prompt = ChatPromptTemplate.from_messages([
                ("system", """\
You are a knowledge retrieval planner for an Australian financial institution.

Generate 3 specific search queries to retrieve the most relevant policy documents,
product terms, and regulatory guidelines for this complaint.

Focus on:
- The specific product area and complaint category
- Applicable AFCA guidelines and dispute resolution requirements
- Internal policies relevant to this complaint type
- Regulatory requirements from ASIC, APRA, or relevant legislation

Return JSON: {{"queries": ["query1", "query2", "query3"]}}"""),
                ("human", """\
Complaint category: {category}
Product area: {product_area}
Risk score: {risk_score}
Summary: {summary}

Complaint excerpt (redacted):
{text_excerpt}"""),
            ])

            chain = prompt | self.llm | JsonOutputParser()
            cls = state.case_classification
            result = chain.invoke({
                "category": cls.category if cls else "general_complaint",
                "product_area": cls.product_area if cls else (state.product_area or "other"),
                "risk_score": f"{cls.risk_score:.2f}" if cls else "0.50",
                "summary": state.case_summary or "",
                "text_excerpt": (state.redacted_text or state.complaint_text)[:800],
            })

            queries = result.get("queries", [])[:3]
            if not queries:
                queries = [state.case_summary or (state.complaint_text or "")[:200]]

            self._complete_step(step_id, started_at, {"queries": queries})
            return {"retrieval_plan": {"queries": queries}}
        except Exception as exc:
            self._fail_step(step_id, started_at, str(exc))
            raise

    # ── Node 5: retrieve_evidence ─────────────────────────────────────────────

    def retrieve_evidence(self, state) -> dict:
        """Hybrid vector + keyword search with RRF fusion across all planned queries."""
        step_id, started_at = self._start_step("retrieve_evidence")
        try:
            from packages.schemas.workflow_state import EvidenceChunk

            queries = (state.retrieval_plan or {}).get("queries", [])
            if not queries:
                queries = [(state.redacted_text or state.complaint_text or "")[:300]]

            rrf_scores: dict[str, float] = {}
            chunk_data: dict[str, dict] = {}

            for query in queries:
                emb_str = self._embed_to_str(query)
                self._accumulate_rrf(self._vec_search(emb_str, _TOP_K), rrf_scores, chunk_data)
                self._accumulate_rrf(self._kw_search(query, _TOP_K), rrf_scores, chunk_data)

            top_ids = sorted(rrf_scores, key=rrf_scores.__getitem__, reverse=True)[:20]
            evidence = [
                EvidenceChunk(
                    chunk_id=cid,
                    document_id=str(chunk_data[cid].get("document_id", "")),
                    document_title=str(chunk_data[cid].get("document_title", "")),
                    document_type=str(chunk_data[cid].get("document_type", "unknown")),
                    section=chunk_data[cid].get("section_title"),
                    content=str(chunk_data[cid].get("content", "")),
                    relevance_score=rrf_scores[cid],
                )
                for cid in top_ids
            ]

            self._complete_step(
                step_id, started_at,
                {"chunk_count": len(evidence), "query_count": len(queries)},
            )
            return {"retrieved_evidence": evidence}
        except Exception as exc:
            self._fail_step(step_id, started_at, str(exc))
            raise

    # ── Node 6: rerank_evidence ───────────────────────────────────────────────

    def rerank_evidence(self, state) -> dict:
        """Deduplicate, product-area boost, and limit to top 10 chunks."""
        step_id, started_at = self._start_step("rerank_evidence")
        try:
            chunks = list(state.retrieved_evidence or [])

            # Deduplicate by leading content fingerprint
            seen: set[str] = set()
            unique: list = []
            for chunk in chunks:
                key = chunk.content[:150].strip().lower()
                if key not in seen:
                    seen.add(key)
                    unique.append(chunk)

            # Boost chunks matching product area
            product = (state.product_area or "").replace("_", " ").lower()
            for chunk in unique:
                if product and product in chunk.content.lower():
                    chunk.relevance_score = min(1.0, chunk.relevance_score * 1.3)
            #给匹配产品类别的chunk加权提升

            # Sort and trim
            unique.sort(key=lambda c: c.relevance_score, reverse=True)
            top = unique[:10]

            self._complete_step(
                step_id, started_at,
                {"input": len(chunks), "output": len(top)},
            )
            return {"reranked_evidence": top}
        except Exception as exc:
            self._fail_step(step_id, started_at, str(exc))
            raise

    # ── Node 7: analyse_complaint ─────────────────────────────────────────────

    def analyse_complaint(self, state) -> dict:
        """Deep structured analysis grounded in retrieved evidence."""
        step_id, started_at = self._start_step("analyse_complaint")
        try:
            from langchain_core.output_parsers import JsonOutputParser
            from langchain_core.prompts import ChatPromptTemplate

            chunks = (state.reranked_evidence or state.retrieved_evidence or [])[:8]
            evidence_text = "\n\n".join(
                f"[{c.document_title}]{' / ' + c.section if c.section else ''}:\n{c.content[:600]}"
                for c in chunks
            ) or "No evidence available."

            prompt = ChatPromptTemplate.from_messages([
                ("system", """\
You are a senior complaint analyst for an Australian financial institution.

Analyse the complaint using only the provided evidence. Be factual and evidence-based.

Return JSON:
{{
  "key_issues": ["issue1", "issue2"],
  "applicable_policies": ["policy or product term"],
  "regulatory_context": "brief AFCA/ASIC/APRA notes",
  "institution_obligations": "what the institution must do",
  "recommended_resolution": "specific recommended action",
  "complexity": "simple|moderate|complex"
}}"""),
                ("human", """\
Classification: {category} ({product_area}) — risk {risk_score}

Complaint (redacted):
{text}

Evidence:
{evidence}"""),
            ])

            chain = prompt | self.llm | JsonOutputParser()
            cls = state.case_classification
            result = chain.invoke({
                "category": cls.category if cls else "general_complaint",
                "product_area": cls.product_area if cls else (state.product_area or "other"),
                "risk_score": f"{cls.risk_score:.2f}" if cls else "0.50",
                "text": (state.redacted_text or state.complaint_text or "")[:1500],
                "evidence": evidence_text,
            })

            self._complete_step(
                step_id, started_at,
                {
                    "issues": len(result.get("key_issues", [])),
                    "complexity": result.get("complexity", "moderate"),
                },
            )
            return {"analysis_findings": result}
        except Exception as exc:
            self._fail_step(step_id, started_at, str(exc))
            raise

    # ── Node 8: draft_response ────────────────────────────────────────────────

    def draft_response(self, state) -> dict:
        """Draft a grounded customer response citing retrieved evidence chunks."""
        step_id, started_at = self._start_step("draft_response")
        try:
            from langchain_core.output_parsers import JsonOutputParser
            from packages.prompts.drafting import DRAFTING_PROMPT

            chunks = (state.reranked_evidence or state.retrieved_evidence or [])[:10]

            # Build labeled evidence for citation tracking
            chunk_label_map: dict[str, Any] = {}
            evidence_summary = ""
            for i, chunk in enumerate(chunks):
                label = f"CHK-{i + 1:03d}"
                chunk_label_map[label] = chunk.model_dump()
                evidence_summary += (
                    f"\n{label}: [{chunk.document_title}]"
                    f"{' / ' + chunk.section if chunk.section else ''}\n"
                    f"{chunk.content[:500]}\n"
                )

            chain = DRAFTING_PROMPT | self.llm | JsonOutputParser()
            result = chain.invoke({
                "case_classification": (
                    state.case_classification.model_dump_json()
                    if state.case_classification else "{}"
                ),
                "analysis_findings": json.dumps(state.analysis_findings or {}),
                "evidence_summary": evidence_summary or "No evidence available.",
            })

            draft_text = result.get("draft_customer_response", "")
            # Embed the label map for verify_citations to use
            result["_chunk_label_map"] = chunk_label_map

            self._complete_step(
                step_id, started_at,
                {
                    "draft_length": len(draft_text),
                    "citations_count": len(result.get("citations_used", [])),
                    "unsupported_in_draft": len(result.get("unsupported_claims", [])),
                },
            )
            return {"draft_response": draft_text, "draft_structured": result}
        except Exception as exc:
            self._fail_step(step_id, started_at, str(exc))
            raise

    # ── Node 9: verify_citations ──────────────────────────────────────────────
    # 就是手动判断这个引用到底对不对 用重合度来判断 防止幻觉
    def verify_citations(self, state) -> dict:
        """
        Deterministic citation verification — no LLM.

        Checks each claim in the draft against the source chunk via keyword overlap.
        Claims with insufficient overlap are flagged as unsupported.
        """
        step_id, started_at = self._start_step("verify_citations")
        try:
            from packages.schemas.workflow_state import Citation as WFCitation

            draft = state.draft_structured or {}
            chunk_label_map: dict[str, dict] = draft.get("_chunk_label_map", {})
            citations_used = draft.get("citations_used", [])
            #citations_used应该前面起草的时候的所有的引用集合了

            verified_citations: list[WFCitation] = []
            unsupported_claims: list[str] = []

            for cit in citations_used:
                if not isinstance(cit, dict):
                    continue
                claim = cit.get("claim_text") or cit.get("claim") or ""
                #拿到相关回复文本
                label = (
                    cit.get("citation_label")
                    or cit.get("chunk_id")
                    or ""
                )
                chunk_dict = chunk_label_map.get(str(label))
                #拿到相关的chunk信息 chunk_label_map就是之前算好分排序号的chunk信息 是一个字典 key是label value是chunk信息

                if not chunk_dict or not claim:
                    if claim:
                        unsupported_claims.append(claim)
                    continue

                # Keyword overlap check (4+ char words only to avoid stopwords)
                chunk_text = chunk_dict.get("content", "").lower()
                claim_words = set(re.findall(r"\b\w{4,}\b", claim.lower()))
                chunk_words = set(re.findall(r"\b\w{4,}\b", chunk_text))
                overlap = (
                    len(claim_words & chunk_words) / max(len(claim_words), 1)
                    # &这个字符是取交集 意思是claim——word里面出现的与证据里面出现的词高度重合的比例
                    if claim_words else 0.0
                )

                if overlap >= 0.25:
                    support_type, verified_flag = "direct", True
                elif overlap >= 0.10:
                    support_type, verified_flag = "partial", True
                else:
                    support_type, verified_flag = "inferred", False

                if not verified_flag:
                    unsupported_claims.append(claim)

                verified_citations.append(
                    WFCitation(
                        citation_id=str(uuid.uuid4()),
                        claim_text=claim,
                        chunk_id=chunk_dict.get("chunk_id", ""),
                        support_type=support_type,
                        verified=verified_flag,
                    )
                )

            n_verified = sum(1 for c in verified_citations if c.verified)
            #统计有几个已经验证过的
            self._complete_step(
                step_id, started_at,
                {
                    "verified": n_verified,
                    "unverified": len(verified_citations) - n_verified,
                    "unsupported": len(unsupported_claims),
                },
            )
            return {
                "citations": verified_citations,
                "unsupported_claims": unsupported_claims,
            }
        except Exception as exc:
            self._fail_step(step_id, started_at, str(exc))
            raise

    # ── Node 10: check_risk ───────────────────────────────────────────────────

    def check_risk(self, state) -> dict:
        """
        Deterministic risk guardrail — no LLM.

        Aggregates risk signals from classification, case metadata, and citation
        verification to decide whether human review is required.
        """
        step_id, started_at = self._start_step("check_risk")
        try:
            from packages.schemas.workflow_state import RiskFlag

            cls = state.case_classification
            meta = state.case_metadata or {}

            flags: list[RiskFlag] = list(cls.risk_flags if cls else [])
            review_required = bool(cls.requires_review) if cls else False
            escalation_reason: str | None = None

            # High risk score from classification
            if cls and cls.risk_score >= 0.7:
                review_required = True
                escalation_reason = f"High risk score ({cls.risk_score:.2f})"

            # Vulnerable customer flag
            if meta.get("is_vulnerable_customer"):
                review_required = True
                if not any(f.flag_type == "vulnerable_customer" for f in flags):
                    flags.append(RiskFlag(
                        flag_type="vulnerable_customer",
                        description="Customer identified as vulnerable",
                        severity="high",
                    ))
                escalation_reason = escalation_reason or "Vulnerable customer"

            # Financial hardship
            if meta.get("is_hardship_related"):
                review_required = True
                if not any(f.flag_type == "hardship" for f in flags):
                    flags.append(RiskFlag(
                        flag_type="hardship",
                        description="Financial hardship case",
                        severity="high",
                    ))
                escalation_reason = escalation_reason or "Financial hardship"

            # Unsupported claims in draft
            if state.unsupported_claims:
                review_required = True
                flags.append(RiskFlag(
                    flag_type="unsupported_claims",
                    description=f"{len(state.unsupported_claims)} claim(s) lack evidence support",
                    severity="medium",
                ))
                escalation_reason = escalation_reason or (
                    f"{len(state.unsupported_claims)} unsupported claim(s) in draft"
                )

            # Any critical-severity flag always requires review
            for flag in flags:
                if flag.severity == "critical":
                    review_required = True
                    escalation_reason = escalation_reason or f"Critical flag: {flag.flag_type}"

            self._complete_step(
                step_id, started_at,
                {
                    "review_required": review_required,
                    "flags": len(flags),
                    "escalation_reason": escalation_reason,
                },
            )
            return {
                "risk_flags": flags,
                "review_required": review_required,
                "escalation_reason": escalation_reason,
            }
        except Exception as exc:
            self._fail_step(step_id, started_at, str(exc))
            raise

    # ── Node 11 (conditional): create_review_task ─────────────────────────────

    def create_review_task(self, state) -> dict:
        """Create a human review task and update the case to awaiting_review."""
        step_id, started_at = self._start_step("create_review_task")
        try:
            from app.models.review import ReviewTask
            from app.models.case import Case, CaseEvent
            from app.models.workflow import WorkflowRun

            task = ReviewTask(
                task_id=uuid.uuid4(),
                case_id=uuid.UUID(state.case_id),
                run_id=self.run_id,
                tenant_id=self.tenant_id,
                status="pending",
                risk_flags=[f.flag_type for f in (state.risk_flags or [])],
                escalation_reason=state.escalation_reason,
            )
            self.session.add(task)

            # Update case status
            self.session.execute(
                sa_update(Case)
                .where(Case.case_id == uuid.UUID(state.case_id))
                .values(status="awaiting_review", review_required=True)
            )

            # Append timeline event
            event = CaseEvent(
                event_id=uuid.uuid4(),
                case_id=uuid.UUID(state.case_id),
                event_type="workflow.review_required",
                actor_id=uuid.UUID(state.user_id) if state.user_id else None,
                payload={
                    "run_id": str(self.run_id),
                    "task_id": str(task.task_id),
                    "risk_flags": [f.flag_type for f in (state.risk_flags or [])],
                    "escalation_reason": state.escalation_reason,
                },
            )
            self.session.add(event)
            self.session.flush()

            self._complete_step(step_id, started_at, {"task_id": str(task.task_id)})
            return {}
        except Exception as exc:
            self._fail_step(step_id, started_at, str(exc))
            raise

    # ── Node 12: finalise ─────────────────────────────────────────────────────

    def finalise(self, state) -> dict:
        """
        Write-back: update Case classification, persist Citations,
        emit completion CaseEvent, and mark WorkflowRun as completed.
        """
        step_id, started_at = self._start_step("finalise")
        try:
            from app.models.case import Case, CaseEvent
            from app.models.workflow import WorkflowRun
            from app.models.citation import Citation as DBCitation

            case_id = uuid.UUID(state.case_id)
            cls = state.case_classification
            final_status = "review_required" if state.review_required else "draft_ready"

            # Update case with AI classification output
            case_updates: dict[str, Any] = {
                "review_required": state.review_required,
                "risk_flags": [f.model_dump() for f in (state.risk_flags or [])],
            }
            if cls:
                case_updates["classification_category"] = cls.category
                case_updates["classification_confidence"] = cls.confidence
                case_updates["risk_score"] = cls.risk_score
            # Only update status if review_task node didn't already set it
            if not state.review_required:
                case_updates["status"] = "in_triage"

            self.session.execute(
                sa_update(Case).where(Case.case_id == case_id).values(**case_updates)
            )

            # Persist citations
            draft_id = uuid.uuid4()
            for c in (state.citations or []):
                try:
                    chunk_id_val = uuid.UUID(c.chunk_id) if c.chunk_id else None
                except (ValueError, AttributeError):
                    chunk_id_val = None

                src = next(
                    (e for e in (state.reranked_evidence or []) if e.chunk_id == c.chunk_id),
                    None,
                )
                self.session.add(DBCitation(
                    citation_id=uuid.UUID(c.citation_id),
                    case_id=case_id,
                    run_id=self.run_id,
                    draft_id=draft_id,
                    chunk_id=chunk_id_val,
                    claim_text=c.claim_text,
                    source_document_title=src.document_title if src else "Unknown",
                    source_section=src.section if src else None,
                    source_document_type=src.document_type if src else "unknown",
                    support_type=c.support_type,
                    verified=c.verified,
                ))

            # Workflow completion event
            self.session.add(CaseEvent(
                event_id=uuid.uuid4(),
                case_id=case_id,
                event_type="workflow.completed",
                actor_id=uuid.UUID(state.user_id) if state.user_id else None,
                payload={
                    "run_id": str(self.run_id),
                    "final_status": final_status,
                    "classification": cls.model_dump() if cls else {},
                    "draft_length": len(state.draft_response or ""),
                    "citations_count": len(state.citations or []),
                    "unsupported_claims": len(state.unsupported_claims or []),
                    "review_required": state.review_required,
                },
            ))

            # Mark run completed
            self.session.execute(
                sa_update(WorkflowRun)
                .where(WorkflowRun.run_id == self.run_id)
                .values(
                    status="completed",
                    final_status=final_status,
                    review_required=state.review_required,
                    risk_flags=[f.flag_type for f in (state.risk_flags or [])],
                    completed_at=datetime.now(timezone.utc),
                    state_snapshot=state.model_dump(
                        exclude={"execution_metadata", "complaint_text"}
                    ),
                )
            )
            self.session.flush()

            self._complete_step(step_id, started_at, {"final_status": final_status})
            logger.info(
                "workflow.finalised",
                case_id=state.case_id,
                final_status=final_status,
                citations=len(state.citations or []),
            )
            return {"final_status": final_status}
        except Exception as exc:
            self._fail_step(step_id, started_at, str(exc))
            raise
