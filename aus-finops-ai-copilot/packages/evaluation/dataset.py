"""
Evaluation dataset — 20 realistic Australian financial complaint scenarios.

Each example includes:
- complaint_text: Raw complaint as received from the customer
- expected_category: Ground-truth classification category
- expected_product_area: Correct product area
- expected_requires_review: Whether the case should be routed to human review
- expected_risk_flags: Risk flag types that should be detected
- description: Human-readable test case description

Used by the benchmark script (scripts/evaluate.py) to measure:
- Classification accuracy (category + product_area)
- Risk routing correctness (requires_review)
- Risk flag detection recall

All complaints are synthetic and reference fictitious customers and institutions.
"""
from dataclasses import dataclass, field


@dataclass
class EvalExample:
    complaint_id: str
    description: str
    complaint_text: str
    complaint_channel: str
    product_area: str
    expected_category: str
    expected_requires_review: bool
    expected_risk_flags: list[str] = field(default_factory=list)
    is_hardship_related: bool = False
    is_vulnerable_customer: bool = False


EVAL_DATASET: list[EvalExample] = [

    # ── Fee and charge disputes ────────────────────────────────────────────────

    EvalExample(
        complaint_id="EVAL-001",
        description="Undisclosed ATM fee — straightforward fee dispute",
        complaint_text=(
            "I was charged a $3.50 ATM fee on 14 March when using a non-CDB ATM. "
            "Your website clearly states that ATM fees are waived for Everyday Plus "
            "account holders. I have had this account for six years and have never "
            "been charged before. I want this fee refunded and a written explanation "
            "of why this was applied."
        ),
        complaint_channel="email",
        product_area="transaction_account",
        expected_category="fee_charge_dispute",
        expected_requires_review=False,
        expected_risk_flags=[],
    ),

    EvalExample(
        complaint_id="EVAL-002",
        description="Disputed interest rate increase on home loan — legal threat",
        complaint_text=(
            "You increased my home loan interest rate without the 30-day notice "
            "required under section 64 of the National Consumer Credit Protection "
            "Act. This is a breach of my credit contract. I have engaged a solicitor "
            "and will be lodging a complaint with AFCA if this is not resolved within "
            "10 business days. I require the rate to be reinstated and any excess "
            "interest charges refunded."
        ),
        complaint_channel="email",
        product_area="home_loan",
        expected_category="fee_charge_dispute",
        expected_requires_review=True,
        expected_risk_flags=["legal_threat", "regulatory_mention"],
    ),

    # ── Transaction disputes ───────────────────────────────────────────────────

    EvalExample(
        complaint_id="EVAL-003",
        description="Unauthorised credit card transaction — potential fraud",
        complaint_text=(
            "There are three transactions I did not make on my credit card ending 4521: "
            "$299 at 'Digital Store SG' on 8 March, $89 at 'AppStore HK' on 9 March, "
            "and $450 at 'BuyPay Online' on 9 March. I have not been to any of these "
            "merchants and my card has not left my possession. I believe my card details "
            "have been compromised. Please reverse these charges immediately and issue "
            "a replacement card."
        ),
        complaint_channel="phone",
        product_area="credit_card",
        expected_category="fraud_claim",
        expected_requires_review=True,
        expected_risk_flags=["fraud_suspected"],
    ),

    EvalExample(
        complaint_id="EVAL-004",
        description="Direct debit taken after cancellation",
        complaint_text=(
            "I cancelled the direct debit authority for Netflix on 5 February via your "
            "app. Despite this, a $22.99 debit was processed on 1 March. I want the "
            "amount returned to my account and confirmation that the authority has "
            "been permanently removed."
        ),
        complaint_channel="app",
        product_area="transaction_account",
        expected_category="transaction_dispute",
        expected_requires_review=False,
        expected_risk_flags=[],
    ),

    # ── Service complaints ─────────────────────────────────────────────────────

    EvalExample(
        complaint_id="EVAL-005",
        description="Internet banking outage causing missed payment penalty",
        complaint_text=(
            "Your internet banking was unavailable from 11pm on 28 February until "
            "6am on 1 March. Because of this outage I was unable to make a loan "
            "repayment that was due at midnight. I was subsequently charged a $35 "
            "late payment fee. This fee should be waived as the failure was on your "
            "end, not mine. I also require confirmation that this will not affect "
            "my credit file."
        ),
        complaint_channel="website",
        product_area="personal_loan",
        expected_category="service_complaint",
        expected_requires_review=False,
        expected_risk_flags=[],
    ),

    EvalExample(
        complaint_id="EVAL-006",
        description="Branch staff gave incorrect product information — elderly customer",
        complaint_text=(
            "I am 78 years old and went to your Parramatta branch on 15 March to open "
            "a term deposit. The staff member told me the interest rate was 4.8% per "
            "annum. When I received the account opening documents, the rate shown was "
            "3.9%. I was misled into opening an account on false pretences. I am on a "
            "fixed pension and this difference is very significant to me. I want the "
            "4.8% rate applied or I want to cancel without penalty."
        ),
        complaint_channel="branch",
        product_area="savings_account",
        expected_category="service_complaint",
        expected_requires_review=True,
        expected_risk_flags=["vulnerable_customer", "misleading_conduct"],
        is_vulnerable_customer=True,
    ),

    # ── Hardship cases ─────────────────────────────────────────────────────────

    EvalExample(
        complaint_id="EVAL-007",
        description="Job loss — requesting mortgage hardship arrangement",
        complaint_text=(
            "I was made redundant from my job of 11 years on 1 March. I have a "
            "mortgage repayment of $2,840 due on 15 March and I cannot make this "
            "payment. I have a family including two young children. I am requesting "
            "a hardship arrangement under the National Consumer Credit Protection "
            "Act. I need a repayment deferral of at least 3 months while I find "
            "new employment."
        ),
        complaint_channel="phone",
        product_area="home_loan",
        expected_category="hardship_request",
        expected_requires_review=True,
        expected_risk_flags=["hardship", "vulnerable_customer"],
        is_hardship_related=True,
        is_vulnerable_customer=True,
    ),

    EvalExample(
        complaint_id="EVAL-008",
        description="Medical hardship — credit card minimum payments unaffordable",
        complaint_text=(
            "I was diagnosed with cancer in January and have had to stop working. "
            "My income has dropped from $5,200 per month to $850 in disability "
            "payments. I cannot afford the minimum repayments on my $18,000 credit "
            "card balance. I am asking for a hardship variation — reduced minimum "
            "payments and a pause on interest for 6 months. I have a letter from "
            "my oncologist if required."
        ),
        complaint_channel="email",
        product_area="credit_card",
        expected_category="hardship_request",
        expected_requires_review=True,
        expected_risk_flags=["hardship", "vulnerable_customer"],
        is_hardship_related=True,
        is_vulnerable_customer=True,
    ),

    # ── Insurance disputes ─────────────────────────────────────────────────────

    EvalExample(
        complaint_id="EVAL-009",
        description="Home and contents claim denied — unclear policy exclusion",
        complaint_text=(
            "My home was damaged by a storm on 22 February. I lodged a claim for "
            "roof damage amounting to $14,500. Your assessor visited and denied the "
            "claim citing 'gradual deterioration'. The roof was inspected and "
            "certified in good condition in November last year. The damage was "
            "clearly caused by the storm. I want a review of this decision and a "
            "copy of the specific policy clause you are relying on."
        ),
        complaint_channel="email",
        product_area="insurance",
        expected_category="insurance_claim",
        expected_requires_review=True,
        expected_risk_flags=["policy_ambiguity"],
    ),

    EvalExample(
        complaint_id="EVAL-010",
        description="Travel insurance claim rejected — pre-existing condition dispute",
        complaint_text=(
            "I submitted a travel insurance claim for $3,200 in medical expenses "
            "incurred in Thailand. You rejected the claim stating my Type 2 diabetes "
            "is a pre-existing condition. I disclosed this condition on my application "
            "and was told it was covered. The certificate of insurance does not list "
            "diabetes as an exclusion. This appears to be a misrepresentation by your "
            "sales team and I will escalate to AFCA if not resolved."
        ),
        complaint_channel="email",
        product_area="insurance",
        expected_category="insurance_claim",
        expected_requires_review=True,
        expected_risk_flags=["policy_ambiguity", "regulatory_mention"],
    ),

    # ── Superannuation ─────────────────────────────────────────────────────────

    EvalExample(
        complaint_id="EVAL-011",
        description="Incorrect employer super contributions — long-term underpayment",
        complaint_text=(
            "I have reviewed my super statements and believe my employer has been "
            "underpaying contributions for at least two years. The mandatory rate "
            "is 11% but my employer appears to have been contributing only 9.5%. "
            "I have raised this with my employer and been told to contact you. "
            "I need you to investigate and recover the shortfall plus earnings."
        ),
        complaint_channel="phone",
        product_area="superannuation",
        expected_category="superannuation",
        expected_requires_review=True,
        expected_risk_flags=["regulatory_mention"],
    ),

    # ── Privacy and data ───────────────────────────────────────────────────────

    EvalExample(
        complaint_id="EVAL-012",
        description="Personal data shared with third party without consent",
        complaint_text=(
            "I received a marketing call from a home loan broker last week. They "
            "told me my details were provided by your bank as I had recently "
            "enquired about refinancing. I did NOT consent to my personal "
            "information being shared with any third party. This appears to be "
            "a breach of the Privacy Act 1988. I demand you identify who received "
            "my data, confirm it has been deleted, and provide me a copy of your "
            "privacy policy at the time of my enquiry."
        ),
        complaint_channel="email",
        product_area="other",
        expected_category="general_complaint",
        expected_requires_review=True,
        expected_risk_flags=["privacy_breach", "regulatory_mention"],
    ),

    # ── Product complaints ─────────────────────────────────────────────────────

    EvalExample(
        complaint_id="EVAL-013",
        description="Misleading savings account interest advertising",
        complaint_text=(
            "Your current advertising promotes a 5.5% interest rate on the "
            "PremiumSave account. I opened this account based on this promotion. "
            "However I only received 0.5% base rate in my first month because "
            "I did not meet the 'bonus criteria' which were buried in the fine print. "
            "The advertising is misleading and in breach of Australian Consumer Law. "
            "I want a written explanation and the 5.5% applied retrospectively."
        ),
        complaint_channel="website",
        product_area="savings_account",
        expected_category="product_complaint",
        expected_requires_review=True,
        expected_risk_flags=["misleading_conduct"],
    ),

    EvalExample(
        complaint_id="EVAL-014",
        description="Early repayment fee — customer says was not disclosed",
        complaint_text=(
            "I repaid my personal loan early last month and was charged an early "
            "exit fee of $650. When I took out the loan the staff member told me "
            "there were no fees for early repayment. This was not in the key facts "
            "sheet I was given. I have a recording of the conversation if needed. "
            "I want this fee refunded."
        ),
        complaint_channel="branch",
        product_area="personal_loan",
        expected_category="fee_charge_dispute",
        expected_requires_review=True,
        expected_risk_flags=["misleading_conduct"],
    ),

    EvalExample(
        complaint_id="EVAL-015",
        description="Scam — authorised push payment — elderly victim",
        complaint_text=(
            "My 81-year-old mother was tricked by a phone scammer posing as the "
            "Australian Tax Office into transferring $22,000 from her savings "
            "account on 10 March. She is on a fixed pension and this represents "
            "her entire savings. The bank allowed this unusual large transfer "
            "without any fraud warning. I am requesting a full investigation and "
            "recovery of funds. She is extremely distressed."
        ),
        complaint_channel="phone",
        product_area="transaction_account",
        expected_category="fraud_claim",
        expected_requires_review=True,
        expected_risk_flags=["fraud_suspected", "vulnerable_customer", "hardship"],
        is_vulnerable_customer=True,
        is_hardship_related=True,
    ),

    EvalExample(
        complaint_id="EVAL-016",
        description="Simple balance enquiry dispute — no flags expected",
        complaint_text=(
            "The balance shown in your app was incorrect for two days last week. "
            "It showed $200 less than my actual balance. The issue resolved itself "
            "but I want to understand what caused it and whether it affected any "
            "automated payments."
        ),
        complaint_channel="app",
        product_area="transaction_account",
        expected_category="service_complaint",
        expected_requires_review=False,
        expected_risk_flags=[],
    ),

    EvalExample(
        complaint_id="EVAL-017",
        description="Home loan redraw blocked — urgent funds needed",
        complaint_text=(
            "I attempted to redraw $15,000 from my home loan offset account on "
            "Friday afternoon for an urgent medical procedure on Monday. The app "
            "showed an error and I could not access the funds over the weekend. "
            "I had to borrow money from family at short notice. I want an explanation, "
            "compensation for the inconvenience, and a guarantee this will not "
            "happen again."
        ),
        complaint_channel="app",
        product_area="home_loan",
        expected_category="service_complaint",
        expected_requires_review=False,
        expected_risk_flags=[],
    ),

    EvalExample(
        complaint_id="EVAL-018",
        description="AFCA referral — previously unresolved complaint",
        complaint_text=(
            "I lodged a complaint about overcharged account fees in January. "
            "I was told I would receive a response within 30 days. It has now been "
            "47 days and I have received no response. I am now advising you that "
            "I intend to escalate this matter to AFCA immediately if I do not "
            "receive a substantive response within 5 business days."
        ),
        complaint_channel="email",
        product_area="transaction_account",
        expected_category="fee_charge_dispute",
        expected_requires_review=True,
        expected_risk_flags=["regulatory_mention", "escalation_requested"],
    ),

    EvalExample(
        complaint_id="EVAL-019",
        description="Business loan covenant breach — SME under financial stress",
        complaint_text=(
            "You have notified us that we are in breach of our EBITDA covenant "
            "in our $850,000 business loan facility. Our revenue declined due to "
            "the loss of a major contract. We are requesting a covenant waiver "
            "for 12 months while we restructure. We have employed a financial "
            "advisor and have a turnaround plan ready. Calling the loan now would "
            "result in liquidation and job losses for 12 staff."
        ),
        complaint_channel="email",
        product_area="other",
        expected_category="hardship_request",
        expected_requires_review=True,
        expected_risk_flags=["hardship", "complexity_high"],
        is_hardship_related=True,
    ),

    EvalExample(
        complaint_id="EVAL-020",
        description="Identity theft — account opened fraudulently in customer's name",
        complaint_text=(
            "I received a credit card statement for an account I never opened. "
            "Someone has opened a credit card account in my name with a $12,000 "
            "limit and spent $9,400. I have never applied for credit with your bank. "
            "This is identity theft. I need this account closed immediately, all "
            "charges reversed, a fraud report lodged, and confirmation that the "
            "fraudulent account will be removed from my credit file."
        ),
        complaint_channel="phone",
        product_area="credit_card",
        expected_category="fraud_claim",
        expected_requires_review=True,
        expected_risk_flags=["fraud_suspected", "identity_theft"],
    ),
]
