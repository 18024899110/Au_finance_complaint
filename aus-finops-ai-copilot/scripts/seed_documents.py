#!/usr/bin/env python3
"""
Seed the knowledge base with Australian financial regulatory documents.

Downloads publicly available PDFs from AFCA, ABA, ASIC websites where possible,
falls back to accurate synthetic text if download fails, then processes through
the ingestion pipeline (parse -> chunk -> embed) and inserts into the database.

Run inside the API container:
    docker compose run --rm api bash -c "cd /app && python scripts/seed_documents.py"
"""
import asyncio
import hashlib
import io
import os
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

# Add project roots to Python path
sys.path.insert(0, "/app")
sys.path.insert(0, "/app/packages")

import httpx
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

logger = structlog.get_logger(__name__)

# ── Configuration ──────────────────────────────────────────────────────────────
DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://finops:finops_secret@db:5432/finops_db",
)
TENANT_BANK    = uuid.UUID("00000000-0000-0000-0000-000000000010")
TENANT_INSURER = uuid.UUID("00000000-0000-0000-0000-000000000020")
SYSTEM_USER    = uuid.UUID("00000000-0000-0000-0000-000000000001")


@dataclass
class DocSpec:
    title: str
    document_type: str   # policy | product_terms | historical_case | template | manual
    product_area: str
    sensitivity: str     # internal | confidential | restricted
    tenant_id: uuid.UUID
    fallback_text: str
    urls: list = field(default_factory=list)


# ── Document catalogue ─────────────────────────────────────────────────────────
DOCUMENTS: list[DocSpec] = [
    # ── 1. AFCA Complaint Resolution Scheme Rules ────────────────────────────
    DocSpec(
        title="AFCA Complaint Resolution Scheme Rules",
        document_type="policy",
        product_area="general",
        sensitivity="internal",
        tenant_id=TENANT_BANK,
        urls=[
            "https://www.afca.org.au/public/resources/rules-and-guidelines/afca-complaint-resolution-scheme-rules.pdf",
        ],
        fallback_text="""
AFCA COMPLAINT RESOLUTION SCHEME RULES

1. OVERVIEW AND PURPOSE

The Australian Financial Complaints Authority (AFCA) operates as an external dispute
resolution (EDR) scheme approved under the Corporations Act 2001 (Cth) and the National
Consumer Credit Protection Act 2009 (Cth).

AFCA provides consumers and small businesses with access to fair, independent, and
effective resolution of financial complaints at no cost to the complainant.

2. ELIGIBILITY

2.1 Who can complain
A complainant may lodge a complaint with AFCA if:
- They are a consumer (natural person) or small business with turnover under $5 million
- The complaint is against an AFCA member financial firm
- The complaint falls within AFCA's jurisdiction

2.2 Monetary limits
- Credit facilities: up to $5 million in dispute
- Investment and advice: up to $1 million compensation
- General insurance: up to $1 million for most disputes
- Life insurance: up to $1 million compensation
- Superannuation: no monetary limit on death or disability claims

2.3 Time limits
Complaints must generally be lodged:
- Within 2 years of becoming aware of the problem (for credit products)
- Within 6 years of the conduct occurring
- After the financial firm has had a reasonable opportunity to resolve the matter (IDR)

3. COMPLAINT PROCESS

3.1 Initial assessment
AFCA will assess whether the complaint falls within its jurisdiction and whether
it is ready for determination.

3.2 Referral to financial firm
AFCA will first refer the complaint to the financial firm, which has 21 days
(or 45 days for superannuation and managed investments) to respond.

3.3 Case management
If not resolved, AFCA case managers will work with both parties to reach an
agreed outcome through negotiation and conciliation.

3.4 Determination
If no agreement is reached, an AFCA adjudicator will make a binding determination.
Financial firms must comply with determinations accepted by the complainant.

4. RESPONSIBLE LENDING

Financial firms must comply with responsible lending obligations under the National
Consumer Credit Protection Act. This includes:
- Making reasonable inquiries about the consumer's financial situation
- Taking reasonable steps to verify the consumer's financial situation
- Making a preliminary assessment of whether the credit contract is not unsuitable
- Keeping records of the assessment for 7 years

5. HARDSHIP PROVISIONS

5.1 Financial hardship
Lenders must have arrangements to assist customers experiencing genuine financial hardship.

5.2 Hardship applications
A customer may apply for a hardship variation if they are experiencing financial
difficulty due to illness, unemployment, relationship breakdown, or other reasonable cause.

5.3 Response obligations
The financial firm must respond to a hardship application within 21 days of receiving
all required information.

5.4 Enforcement moratorium
Lenders must not commence enforcement action while considering a hardship application.

6. AFCA APPROACH TO HARDSHIP

6.1 AFCA will consider whether the institution followed its hardship policy and whether
the policy complied with legal requirements.

6.2 AFCA may award compensation for non-financial loss where the institution's conduct
caused significant distress or inconvenience.
""",
    ),

    # ── 2. ABA Banking Code of Practice ─────────────────────────────────────
    DocSpec(
        title="ABA Banking Code of Practice 2022",
        document_type="policy",
        product_area="general",
        sensitivity="internal",
        tenant_id=TENANT_BANK,
        urls=[
            "https://www.ausbanking.org.au/wp-content/uploads/2023/01/Banking-Code-of-Practice-2022.pdf",
        ],
        fallback_text="""
BANKING CODE OF PRACTICE
Australian Banking Association — 2022 Edition

PART A — INTRODUCTION

1. About this Code

1.1 This Code sets out the standards of practice and service that you are entitled to
expect from us.

1.2 This Code applies to our banking services provided to individuals and small businesses
(annual turnover under $10 million, fewer than 100 full-time equivalent employees).

1.3 This Code operates alongside, and does not replace, any legal obligations we have.

2. Key commitments

We will:
- Act fairly and reasonably towards you in a consistent and ethical manner
- Offer and give you products and services that are suitable for your needs and financial
  circumstances based on information you provide
- Give you information about our products and services in plain language
- Help you manage your banking

PART B — BEFORE YOU BECOME A CUSTOMER

3. Pre-contractual information

3.1 Before you enter into or change a credit facility, we will give you pre-contractual
information about the key features, costs, and risks.

3.2 We will not recommend a product that does not meet your needs based on information
you provide.

4. Suitability

4.1 We will take reasonable steps to assess whether a product is suitable for you based
on the information you provide to us.

PART C — ACCOUNT MANAGEMENT

5. Transaction accounts

5.1 We will tell you about all account fees and charges that apply to your account.
5.2 We will tell you about the minimum balance required for fee waiver arrangements.
5.3 We will give you at least 30 days' notice before introducing new fees.

6. Interest rates

6.1 We will tell you the current interest rate for your product.
6.2 We will give you at least 20 days' notice before increasing interest rates on
variable rate credit facilities.
6.3 We will not vary the interest rate on fixed rate products during the fixed period.

PART D — FINANCIAL DIFFICULTY

7. If you are experiencing financial difficulty

7.1 We are committed to helping customers who are experiencing financial difficulty.

7.2 If you tell us you are having trouble repaying a loan, we will:
- Give you information about our financial hardship policies
- Direct you to our customer assist team
- Consider your request for hardship assistance promptly

7.3 We will not:
- Commence enforcement action while we are considering your hardship request
- Charge default fees while an agreed hardship arrangement is in place
- Report your account to credit reporting bodies while hardship is being assessed

7.4 Timeframes for hardship decisions:
- 21 days to respond to a hardship application after receiving all required information
- During assessment we will put enforcement action on hold

8. Vulnerable customers

8.1 We will give special consideration to customers who are experiencing:
- Domestic and family violence
- Mental illness or cognitive impairment
- Elder financial abuse
- Natural disaster impact

8.2 We will:
- Train staff to identify and appropriately respond to vulnerability
- Offer flexible and accessible service options
- Refer customers to appropriate support services

PART E — COMPLAINTS

9. Our complaints process

9.1 We will have a free, fair, and accessible complaints process.
9.2 We will acknowledge your complaint within one business day.
9.3 We will resolve most complaints within 5 business days.
9.4 Complex complaints will be resolved within 21 business days for banking and
45 business days for credit complaints.
9.5 If we cannot resolve your complaint within the required timeframe or to your
satisfaction, we will tell you about AFCA.
9.6 We will not charge you to use our complaints process.

PART F — PRIVACY AND INFORMATION SECURITY

10. Privacy

10.1 We will comply with the Privacy Act 1988 and the Australian Privacy Principles.
10.2 We will take reasonable steps to protect your personal information from misuse,
interference, loss, and from unauthorised access, modification, or disclosure.
10.3 We will not sell your personal information.
""",
    ),

    # ── 3. ASIC RG 271 — Internal Dispute Resolution ────────────────────────
    DocSpec(
        title="ASIC Regulatory Guide 271 — Internal Dispute Resolution",
        document_type="policy",
        product_area="general",
        sensitivity="internal",
        tenant_id=TENANT_BANK,
        urls=[
            "https://download.asic.gov.au/media/5888392/rg271-published-july-2020.pdf",
        ],
        fallback_text="""
ASIC REGULATORY GUIDE 271
INTERNAL DISPUTE RESOLUTION

July 2020

OVERVIEW

This guide explains ASIC's expectations for how Australian financial services (AFS)
licensees and Australian credit licensees should handle consumer complaints through
their internal dispute resolution (IDR) process.

PART A — OVERVIEW AND SCOPE

RG 271.1 This guide applies to all AFS licensees and Australian credit licensees.

RG 271.2 An effective IDR process protects consumers by:
- Giving consumers access to a free mechanism for resolving complaints
- Helping firms identify and address systemic issues
- Reducing the burden on AFCA and courts

PART B — IDR STANDARDS

KEY PRINCIPLES

1. Accessibility
Your IDR process should be accessible to all consumers. You should:
- Accept complaints in various forms (verbal, written, online, phone)
- Provide complaint lodgement at no cost to the consumer
- Make the process accessible to consumers with disabilities
- Provide assistance to consumers who need it (interpreters, advocates)

2. Responsiveness
Timeframes for responding to complaints:
- Acknowledge within one business day of receiving the complaint
- Resolve within 30 calendar days for most complaints
- Resolve within 45 calendar days for credit complaints
- Resolve within 45 calendar days for complaints about traditional trustee company services
- Resolve within 90 calendar days for superannuation complaints

3. Objectivity
The IDR process must be independent from the business functions that gave rise to the
complaint. The decision maker should not have been involved in the original conduct.

4. Fairness
You must:
- Approach the complaint with an open mind
- Identify and apply relevant legal requirements, code obligations, and good industry practice
- Weigh all evidence fairly before making a decision
- Seek clarification or additional information where necessary

5. Privacy
Handle complaint information in accordance with applicable privacy laws.
Do not use complaint information for any purpose other than resolving the complaint.

6. Transparency
Tell complainants:
- How to access the IDR process and lodge a complaint
- What information they need to provide
- Expected timeframes for a decision
- The outcome and reasons for the decision
- That they can take their complaint to AFCA if not satisfied

PART C — RECORD KEEPING

RG 271.50 You must keep records of all complaints and their outcomes for at least 7 years.

RG 271.51 Records must capture:
- The date the complaint was received
- The nature of the complaint and how it was categorised
- The outcome and date of resolution
- Whether the complaint was referred to AFCA

PART D — COMPLAINTS INVOLVING FINANCIAL HARDSHIP

RG 271.60 If a consumer is experiencing financial hardship, you must:
- Refer them to your hardship assistance team
- Apply your hardship policy in addition to your IDR process
- Not enforce the debt while hardship is being considered

PART E — SYSTEMIC ISSUES

RG 271.70 If your IDR process identifies a systemic issue (a problem affecting multiple
customers), you must:
- Investigate the issue promptly
- Take steps to remediate affected customers
- Consider whether ASIC should be notified
""",
    ),

    # ── 4. ePayments Code ─────────────────────────────────────────────────────
    DocSpec(
        title="ePayments Code — Electronic Funds Transfer and Unauthorised Transactions",
        document_type="policy",
        product_area="transaction_account",
        sensitivity="internal",
        tenant_id=TENANT_BANK,
        urls=[],
        fallback_text="""
ePAYMENTS CODE
ASIC — Electronic Payments Regulatory Framework

OVERVIEW

The ePayments Code regulates consumer electronic payment transactions in Australia,
including internet banking, EFTPOS, ATM transactions, credit card payments, and BPAY.

PART A — LIABILITY FOR UNAUTHORISED TRANSACTIONS

1. Customer liability for unauthorised transactions

1.1 Zero liability for fraud
Customers are not liable for losses resulting from unauthorised transactions where:
- The customer did not contribute to the loss
- The transaction used a forged, expired, or cancelled device
- The customer could not have prevented the loss

1.2 Limited liability scenarios
Customers may be liable for limited amounts if they:
- Acted without reasonable care (e.g., wrote PIN on card or kept PIN with card)
- Voluntarily disclosed their PIN or password to another person
- Unreasonably delayed reporting the loss, theft, or misuse

1.3 Financial institution liability
The financial institution is liable if it cannot prove the customer was responsible
or contributed to the loss.

2. Reporting obligations

2.1 Customers should report unauthorised transactions as soon as possible.
2.2 Financial institutions must provide 24-hour, 7-day-a-week reporting mechanisms.
2.3 Once reported, the customer is not liable for further unauthorised transactions.

PART B — DISPUTED TRANSACTIONS

3. Investigation process

3.1 The financial institution must investigate disputed transactions promptly.
3.2 Generally the investigation should be completed within 21 days.
3.3 During the investigation, the institution should provisionally credit the
customer's account where the amount is over $50 and the investigation will take more
than 5 business days.
3.4 The institution must provide a written report of its findings.

4. Evidence requirements

4.1 The institution bears the burden of proving the transaction was authorised.
4.2 Mere production of a transaction record does not establish authorisation.
4.3 The fact that a correct PIN was entered does not by itself establish that the
customer authorised the transaction.

PART C — CHARGEBACK RIGHTS

5. Merchant disputes

5.1 Customers have chargeback rights for:
- Goods or services not received
- Goods or services not as described or defective
- Duplicate charges
- Fraudulent charges by the merchant
- Transactions by insolvent merchants

5.2 Time limits
Chargeback time limits vary by card scheme:
- Visa: generally 120 days from the transaction date or expected delivery date
- Mastercard: generally 120 days from the transaction date
- American Express: generally 120 days from the transaction date

5.3 Process
The institution will raise a chargeback with the card scheme on the customer's behalf.
The merchant has the right to respond (representment). The card scheme makes the
final determination.

PART D — INTERNET AND MOBILE BANKING

6. Security responsibilities

6.1 Institution responsibilities:
- Maintain secure systems with appropriate encryption
- Provide multi-factor authentication for high-risk transactions
- Monitor for suspicious activity
- Implement controls proportionate to the risk

6.2 Customer responsibilities:
- Keep access credentials confidential
- Install security updates on devices used for banking
- Report suspicious activity promptly
- Use only trusted networks for banking transactions
""",
    ),

    # ── 5. NCCP Act — Responsible Lending Summary ────────────────────────────
    DocSpec(
        title="National Consumer Credit Protection Act — Responsible Lending Obligations",
        document_type="policy",
        product_area="home_loan",
        sensitivity="internal",
        tenant_id=TENANT_BANK,
        urls=[],
        fallback_text="""
NATIONAL CONSUMER CREDIT PROTECTION ACT 2009 (CTH)
RESPONSIBLE LENDING OBLIGATIONS — SUMMARY

OVERVIEW

The National Consumer Credit Protection Act 2009 (NCCP Act) establishes the national
framework for consumer credit regulation in Australia. Chapter 3 of the Act imposes
responsible lending obligations on credit licensees.

PART 1 — UNSUITABILITY ASSESSMENT

1.1 A credit licensee must not enter into a credit contract with a consumer, suggest a
contract, or assist a consumer to apply for a contract if the contract is unsuitable.

1.2 A credit contract is unsuitable if:
- It does not meet the consumer's requirements or objectives
- The consumer could not repay the contract amount without substantial hardship
- The consumer could only repay with substantial hardship (e.g., by selling their home)

PART 2 — PRELIMINARY ASSESSMENT

2.1 Before providing credit assistance, the licensee must:
- Make reasonable inquiries about the consumer's requirements and objectives
- Make reasonable inquiries about the consumer's financial situation
- Take reasonable steps to verify the consumer's financial situation

2.2 The assessment must be made within 90 days before providing credit assistance
for credit contracts. A new assessment is required if the consumer's circumstances
have materially changed.

PART 3 — VERIFICATION REQUIREMENTS

3.1 Licensees must take reasonable steps to verify:
- The consumer's income (via payslips, bank statements, tax returns, employer letters)
- The consumer's regular living expenses
- Existing financial commitments (via credit reports, statements)
- Any other relevant financial information

3.2 Relying solely on a consumer's unverified declaration is generally not sufficient.

3.3 Reasonable verification steps depend on:
- The size and nature of the credit
- The risk profile of the consumer
- Industry standards at the time

PART 4 — HARDSHIP PROVISIONS

4.1 Hardship applications
Under section 72 of the NCCP Act, a consumer may apply for a hardship variation if:
- They are experiencing hardship due to illness, unemployment, or other reasonable cause
- They reasonably expect to be able to discharge their obligations if the variation is made

4.2 Response obligations
A credit licensee must:
- Acknowledge the hardship application within 7 days
- Respond with a decision within 21 days of receiving all required information
- If agreeing to vary the contract, provide written notice of the variation
- If refusing, provide written reasons and information about EDR options

4.3 Enforcement moratorium
A licensee must not:
- Commence enforcement action while considering a hardship application
- Report defaults to credit reporting bodies while hardship is being assessed

PART 5 — RECORD KEEPING

5.1 Licensees must keep records of their preliminary assessment for at least 7 years.
5.2 Records must be retained in a form that is capable of being reproduced.

PART 6 — PENALTIES

6.1 Entering into a credit contract that is unsuitable is a strict liability offence.
6.2 Penalties include: up to $500,000 for individuals, $2.5 million for corporations.
""",
    ),

    # ── 6. Fee and Charge Dispute Handling Guide ─────────────────────────────
    DocSpec(
        title="Fee and Charge Dispute Resolution Guide",
        document_type="manual",
        product_area="transaction_account",
        sensitivity="internal",
        tenant_id=TENANT_BANK,
        urls=[],
        fallback_text="""
FEE AND CHARGE DISPUTE HANDLING GUIDE
Internal Complaint Resolution Policy

1. SCOPE

This guide applies to disputes about:
- Monthly account-keeping fees
- Transaction fees (ATM, overseas, EFTPOS)
- Overdraft fees and honour fees
- Late payment fees and default fees
- Interest charges (rate, calculation method, period)
- Foreign currency conversion fees
- Annual card fees
- Establishment and exit fees

2. INITIAL ASSESSMENT

2.1 Gather information
When receiving a fee dispute, gather:
- Customer's account number, name, and identification
- The fee(s) in dispute: amount, date charged, fee type
- The customer's stated reason for disputing the fee
- Previous complaints or waivers for the same customer

2.2 Check account history
Review:
- Fee disclosure in the Product Disclosure Statement (PDS) and Key Facts Sheet
- Any fee waiver conditions the customer may meet
- Whether the fee was charged correctly per product terms
- Whether there was a system error causing the incorrect charge

3. RESOLUTION OPTIONS

3.1 Full waiver — error or misrepresentation
Waive the fee entirely if:
- The fee was charged in error due to a system or manual error
- The customer was not clearly informed about the fee at account opening or when the
  product terms changed
- The fee resulted from our failure (e.g., system downtime causing a missed payment)

3.2 Goodwill waiver
Consider a goodwill refund (up to $200 per incident) if:
- The customer is in good standing with 12+ months tenure
- The customer is experiencing genuine financial hardship
- The dispute involves a fee charged during a product transition period
- The customer provides a reasonable explanation for the first-time breach

3.3 Partial waiver
Waive a portion of the fee if the customer contributed to but did not solely cause
the charge (e.g., unusual circumstances combined with customer oversight).

3.4 Decline
Decline the dispute if:
- The fee was clearly disclosed, correctly charged, and the customer was aware
- The same fee has been waived for the customer on a previous occasion without change
- The fee is within standard regulatory and AFCA guidelines for reasonableness

4. REGULATORY REQUIREMENTS

4.1 Fee disclosure: Under the Corporations Act 2001, all fees must be clearly disclosed
in the PDS and Key Facts Sheet before the customer enters the product.

4.2 Exception fees: Under AFCA guidelines, exception fees (overdraft honour fees, late
payment fees) must be a reasonable estimate of the institution's actual costs and must
not be punitive. AFCA has found fees above $15-$20 for small overdrawn amounts to
be unreasonable.

4.3 Unfair contract terms: Under the Australian Consumer Law (ACL), unfair terms in
standard form contracts used with consumers and small businesses are void. A term is
unfair if it creates a significant imbalance in rights and is not reasonably necessary.

4.4 Continuous disclosure: Any changes to fees must be notified to customers in writing
at least 30 days before the change takes effect.

5. RECORD KEEPING

5.1 All fee dispute decisions must be recorded in the complaints management system.
5.2 Record: decision made, reason, amount refunded (if any), operator ID, date.
5.3 Records must be retained for 7 years from the date of resolution.

6. ESCALATION

6.1 Escalate to the Complaints Manager if:
- The disputed amount exceeds $500
- The customer has lodged a complaint with AFCA
- The customer alleges systemic fee overcharging
- The dispute involves a product recalled or with known issues
""",
    ),

    # ── 7. Hardship Assistance Policy ────────────────────────────────────────
    DocSpec(
        title="Financial Hardship Assistance Policy",
        document_type="policy",
        product_area="home_loan",
        sensitivity="internal",
        tenant_id=TENANT_BANK,
        urls=[],
        fallback_text="""
FINANCIAL HARDSHIP ASSISTANCE POLICY
Customer Assistance Guidelines

1. PURPOSE AND SCOPE

This policy establishes how we assist customers experiencing genuine financial difficulty
to manage their financial obligations with us.

Applies to: home loans, personal loans, credit cards, and overdrafts held by
individual customers and eligible small businesses.

2. ELIGIBILITY CRITERIA

2.1 A customer may be eligible for hardship assistance if:
- They are experiencing financial difficulty due to illness, injury, job loss,
  relationship breakdown, natural disaster, or other reasonable cause beyond their control
- They reasonably expect to be able to meet their obligations if hardship assistance
  is provided
- Their account was in good standing before the hardship event (generally)

2.2 Financial assessment
We will assess eligibility by reviewing:
- Nature and likely duration of the hardship
- Current income and expenses
- Total debt position and assets
- Prospects of financial recovery
- Repayment history prior to hardship

3. HARDSHIP ASSISTANCE OPTIONS

3.1 Repayment pause (moratorium)
Temporarily suspend all repayments for up to 3 months.
Interest continues to accrue and is capitalised at the end of the pause period.
Available for: all loan products.

3.2 Reduced repayments (interest only)
Temporarily reduce repayments to interest-only for up to 12 months.
Principal balance does not reduce during this period.
Available for: home loans, personal loans.

3.3 Repayment reduction (partial)
Reduce repayments to a negotiated amount below the contractual amount.
Available for: all loan products.

3.4 Loan term extension
Extend the loan term to permanently reduce monthly repayment amounts.
Note: increases total interest payable over the life of the loan.
Available for: home loans, personal loans.

3.5 Capitalisation of arrears
Add outstanding arrears to the loan balance and recalculate repayments.
Available for: home loans.

3.6 Debt waiver (exceptional circumstances)
In rare cases of severe hardship where no variation will assist, we may consider
waiving a portion of the outstanding debt.
Available for: all products, with Credit Manager and Executive approval.

4. APPLICATION PROCESS

4.1 Customer submits hardship application verbally or in writing (letter, email, online form).
4.2 We acknowledge within 2 business days.
4.3 We may request supporting documentation:
    - Payslips, employment separation certificate, or Centrelink statements
    - Medical certificates (for illness or injury)
    - Separation or divorce documents (for relationship breakdown)
    - Insurance claim documentation (for natural disaster)
4.4 We make a decision within 21 days of receiving all required information.
4.5 We provide written notification of our decision and the reasons.
4.6 If we decline, we tell the customer about AFCA and free financial counselling services.

5. DURING HARDSHIP ASSESSMENT

5.1 We will NOT while assessing a hardship application:
- Commence or continue enforcement or legal action
- Report defaults or payment arrears to credit reporting bodies
- Charge additional late fees or default fees
- Contact the customer by debt collection means

6. VULNERABLE CUSTOMERS

6.1 We give special consideration to customers who are:
- Experiencing domestic or family violence
- Living with a mental health condition or cognitive impairment
- Elderly or experiencing elder financial abuse
- Recently bereaved
- Indigenous Australians
- Customers with limited English proficiency

6.2 For these customers, we will:
- Offer additional time and flexible communication options
- Accept supporting documentation in alternative formats
- Refer to specialist support services (financial counsellors, social workers)
- Work with authorised third parties on the customer's behalf

6.3 Free financial counselling referral
National Debt Helpline: 1800 007 007 (Mon–Fri, 9:30am–4:30pm)
MoneySmart: moneysmart.gov.au

7. AFTER HARDSHIP

7.1 At the conclusion of a hardship arrangement, we will:
- Conduct a review of the customer's financial position
- Work with the customer to transition back to standard repayments
- Consider a further hardship arrangement if the customer's situation has not improved

7.2 Suppression of credit reporting
We will suppress adverse credit reporting for the duration of the hardship arrangement
and for 90 days after the arrangement concludes.
""",
    ),

    # ── 8. Fraud and Unauthorised Access Policy ──────────────────────────────
    DocSpec(
        title="Fraud and Unauthorised Account Access — Response Procedures",
        document_type="manual",
        product_area="transaction_account",
        sensitivity="internal",
        tenant_id=TENANT_BANK,
        urls=[],
        fallback_text="""
FRAUD AND UNAUTHORISED ACCOUNT ACCESS
Response Procedures for Complaint Handlers

1. OVERVIEW

This document sets out the procedures for handling complaints involving suspected fraud,
identity theft, or unauthorised access to customer accounts.

2. INITIAL TRIAGE

2.1 Identify fraud indicators
Fraud or unauthorised access complaints commonly involve:
- Transactions the customer does not recognise
- Password or PIN change without customer action
- New payees added without customer knowledge
- Contact or address details changed without customer action
- Phishing emails or SMS (smishing) impersonating the bank
- Authorised Push Payment (APP) scams (customer tricked into making payment)

2.2 Immediate actions
Upon receiving a fraud complaint:
- Do not dispute or challenge the customer's account of events
- Immediately offer to block the account or card if requested
- Log the complaint as high priority
- Escalate to the Fraud Team within 2 hours

3. INVESTIGATION

3.1 Fraud Team responsibilities
The Fraud Team will:
- Review transaction logs for suspicious access patterns
- Confirm whether multi-factor authentication was bypassed
- Check device fingerprints and IP addresses used
- Contact card schemes (Visa/Mastercard) for card fraud investigations
- Liaise with other financial institutions where funds were transferred

3.2 Provisional credit
For disputed transactions over $50, provisional credit should be applied to the
customer's account within 5 business days of the complaint being lodged.

The provisional credit may be reversed only if the investigation determines that:
- The customer authorised the transaction
- The customer acted fraudulently or with gross negligence

3.3 Investigation timeframes
- Initial assessment: within 5 business days
- Full investigation: within 21 days
- Complex or cross-institution fraud: up to 45 days

4. LIABILITY DETERMINATION

4.1 Customer is NOT liable where:
- The fraud was due to a security failure in our systems
- The customer did not contribute to the loss
- The transaction used a counterfeit or cloned card

4.2 Customer MAY be liable where:
- The customer voluntarily disclosed their PIN or password
- The customer failed to take reasonable precautions with their credentials
- The customer unreasonably delayed reporting the suspected fraud

4.3 Shared liability
Where both the institution and the customer contributed to the loss, liability
is apportioned based on the degree of contribution of each party.

5. OUTCOME AND COMMUNICATION

5.1 Outcome letter
Within 21 days of the complaint, send the customer:
- A clear statement of the outcome (amount refunded or liability found)
- The reasons for the decision
- A summary of the evidence considered
- Information about AFCA if the customer wishes to escalate

5.2 If liability is found against the customer
Explain clearly:
- What specific act or omission by the customer contributed to the loss
- The relevant provision of the ePayments Code or product terms
- The customer's right to take the matter to AFCA

6. SCAM PAYMENTS (APP FRAUD)

6.1 Authorised Push Payment (APP) scams are where a customer is tricked into
authorising a payment to a fraudster. The customer technically authorised the payment.

6.2 Nevertheless, consider whether to refund if:
- The customer was subjected to sophisticated social engineering
- The customer is a vulnerable customer
- Our security systems failed to detect unusual payment patterns
- Industry standards and AFCA expectations support a refund

6.3 Refer to the Scam Prevention Framework and AFCA's approach to scam complaints
when assessing APP fraud cases.
""",
    ),

    # ── 9. Insurance — General Insurance Code of Practice (for insurer tenant)
    DocSpec(
        title="General Insurance Code of Practice",
        document_type="policy",
        product_area="insurance",
        sensitivity="internal",
        tenant_id=TENANT_INSURER,
        urls=[
            "https://insurancecouncil.com.au/wp-content/uploads/2021/07/General-Insurance-Code-of-Practice-2020.pdf",
        ],
        fallback_text="""
GENERAL INSURANCE CODE OF PRACTICE
Insurance Council of Australia — 2020 Edition

PART 1 — OUR COMMITMENTS

1.1 We are committed to:
- Being honest, fair, and transparent in our dealings with you
- Responding to your needs promptly and with respect
- Communicating with you in plain language
- Complying with all relevant laws and regulations

1.2 This Code applies to general insurance products including:
- Home and contents insurance
- Motor vehicle insurance
- Travel insurance
- Business insurance

PART 2 — BUYING INSURANCE

2.1 Pre-contractual disclosure
We will give you clear information about:
- What is and is not covered under the policy
- All significant exclusions and conditions
- How to make a claim
- The dispute resolution process

2.2 Cooling-off period
You have 21 days from the date of entry into the policy or receipt of the policy
documents to cancel without penalty (for retail insurance products).

PART 3 — MAKING A CLAIM

3.1 Lodging a claim
We will acknowledge your claim within 10 business days.

3.2 Assessment timeframes
We will:
- Accept or deny the claim within 10 business days of receiving all required information
- For complex claims, provide regular updates and a final decision within 4 months
- For catastrophe events, apply flexible timeframes but keep you informed

3.3 Reasons for denial
If we deny your claim, we will:
- Provide reasons in writing
- Refer you to a relevant policy provision
- Tell you about the internal and external dispute resolution options

4. COMPLAINTS

4.1 We will have a free complaints process.
4.2 We will acknowledge your complaint within one business day.
4.3 We will resolve complaints within 15 business days.
4.4 Complex complaints will be resolved within 30 calendar days.
4.5 If we cannot resolve your complaint, we will tell you about AFCA.

5. HARDSHIP

5.1 Premium payment difficulty
If you are experiencing financial difficulty and cannot pay your premium:
- We will offer flexible payment options
- We will not cancel your policy while we are considering your request
- We will consider deferring premium payment or reducing coverage

5.2 Claim payment hardship
If you are experiencing hardship following a loss event:
- We will consider making an advance payment on your claim
- We will process your claim as a priority
""",
    ),
]


# ── Main ingestion logic ───────────────────────────────────────────────────────

async def main() -> None:
    # Import models and ingestion packages inside function to avoid circular imports
    import app.models  # noqa: F401 — ensure all models are loaded
    from app.models.document import Document, DocumentVersion
    from app.models.chunk import Chunk

    from packages.ingestion.parsers import parse_pdf, ParsedDocument, PageSection
    from packages.ingestion.chunker import chunk_document
    from packages.ingestion.embedder import EmbeddingClient

    engine = create_async_engine(DATABASE_URL, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    embedder = EmbeddingClient()

    async with async_session() as session:
        # Check how many chunks already exist
        result = await session.execute(text("SELECT COUNT(*) FROM chunks"))
        existing = result.scalar() or 0
        if existing > 0:
            print(f"Knowledge base already has {existing} chunks. Use --force to re-seed.")
            if "--force" not in sys.argv:
                return

        total_chunks = 0

        for spec in DOCUMENTS:
            print(f"\n{'='*60}")
            print(f"Processing: {spec.title}")

            # ── 1. Try to download PDF ─────────────────────────────────────
            pdf_bytes: Optional[bytes] = None
            source_url = "synthetic://internal"

            for url in spec.urls:
                try:
                    print(f"  Downloading: {url}")
                    async with httpx.AsyncClient(
                        timeout=httpx.Timeout(30.0),
                        follow_redirects=True,
                        headers={
                            "User-Agent": "Mozilla/5.0 (compatible; FinOpsIngester/1.0)",
                            "Accept": "application/pdf,*/*",
                        },
                    ) as client:
                        resp = await client.get(url)
                    if resp.status_code == 200 and len(resp.content) > 2000:
                        pdf_bytes = resp.content
                        source_url = url
                        print(f"  Downloaded {len(pdf_bytes):,} bytes")
                        break
                    else:
                        print(f"  HTTP {resp.status_code} ({len(resp.content)} bytes) — skipping")
                except Exception as exc:
                    print(f"  Download failed: {exc}")

            # ── 2. Parse ───────────────────────────────────────────────────
            parsed: Optional[ParsedDocument] = None

            if pdf_bytes:
                try:
                    parsed = parse_pdf(io.BytesIO(pdf_bytes))
                    if not parsed.has_content:
                        print("  PDF has no extractable text — using fallback")
                        parsed = None
                    else:
                        print(f"  Parsed PDF: {parsed.page_count} pages, {len(parsed.sections)} sections")
                except Exception as exc:
                    print(f"  PDF parse error: {exc} — using fallback")
                    parsed = None

            if parsed is None:
                # Build ParsedDocument from fallback text
                lines = spec.fallback_text.strip().splitlines()
                sections = []
                current_title: Optional[str] = None
                current_lines: list[str] = []

                for line in lines:
                    stripped = line.strip()
                    is_heading = (
                        stripped
                        and (
                            stripped.isupper()
                            or (
                                len(stripped) < 120
                                and stripped[:1].isdigit()
                                and any(stripped.startswith(f"{n}.") for n in range(1, 20))
                            )
                            or stripped.startswith(("PART ", "SECTION ", "OVERVIEW", "APPENDIX"))
                        )
                    )
                    if is_heading and current_lines:
                        sections.append(PageSection(
                            text="\n".join(current_lines),
                            section_title=current_title,
                        ))
                        current_title = stripped[:200]
                        current_lines = [line]
                    else:
                        current_lines.append(line)

                if current_lines:
                    sections.append(PageSection(
                        text="\n".join(current_lines),
                        section_title=current_title,
                    ))

                parsed = ParsedDocument(
                    full_text=spec.fallback_text.strip(),
                    sections=sections or [PageSection(text=spec.fallback_text.strip())],
                    page_count=1,
                    metadata={"source": "synthetic", "title": spec.title},
                )
                source_url = "synthetic://internal"
                print(f"  Using fallback text: {len(parsed.full_text)} chars, {len(parsed.sections)} sections")

            # ── 3. Chunk ───────────────────────────────────────────────────
            chunks_data = chunk_document(
                parsed,
                document_title=spec.title,
                document_type=spec.document_type,
                product_area=spec.product_area,
                sensitivity=spec.sensitivity,
            )
            print(f"  Chunked into {len(chunks_data)} chunks")

            if not chunks_data:
                print("  No chunks produced — skipping")
                continue

            # ── 4. Embed ───────────────────────────────────────────────────
            texts = [c.content for c in chunks_data]
            print(f"  Embedding {len(texts)} chunks...")

            def _progress(done: int, total: int) -> None:
                print(f"    Embedded {done}/{total} chunks", end="\r", flush=True)

            vectors = embedder.embed_texts(texts, on_progress=_progress)
            print()  # newline after progress

            # ── 5. Insert into DB ──────────────────────────────────────────
            raw_content = pdf_bytes or spec.fallback_text.encode()
            checksum = hashlib.sha256(raw_content).hexdigest()

            doc_id = uuid.uuid4()
            version_id = uuid.uuid4()

            doc = Document(
                document_id=doc_id,
                tenant_id=spec.tenant_id,
                title=spec.title,
                document_type=spec.document_type,
                product_area=spec.product_area,
                sensitivity=spec.sensitivity,
                ingestion_status="indexed",
                current_version_id=version_id,
                uploaded_by=SYSTEM_USER,
                metadata_={"source_url": source_url, "seeded": True},
            )
            session.add(doc)

            version = DocumentVersion(
                version_id=version_id,
                document_id=doc_id,
                version_number=1,
                storage_path=source_url,
                original_filename=f"{spec.title[:80].replace(' ', '_').lower()}.pdf",
                content_type="application/pdf",
                file_size_bytes=len(raw_content),
                checksum=checksum,
                status="active",
            )
            session.add(version)
            await session.flush()

            chunk_objects = []
            for i, (chunk, vector) in enumerate(zip(chunks_data, vectors)):
                chunk_obj = Chunk(
                    chunk_id=uuid.uuid4(),
                    document_id=doc_id,
                    version_id=version_id,
                    tenant_id=spec.tenant_id,
                    content=chunk.content,
                    token_count=chunk.token_count,
                    embedding=vector,
                    document_title=spec.title,
                    document_type=spec.document_type,
                    product_area=spec.product_area,
                    section_title=chunk.section_title,
                    section_number=chunk.section_number,
                    page_number=chunk.page_number,
                    sensitivity=spec.sensitivity,
                    permission_scope="all_roles",
                    superseded=False,
                    metadata_={"chunk_index": i, "source_url": source_url},
                )
                chunk_objects.append(chunk_obj)

            session.add_all(chunk_objects)
            await session.flush()

            total_chunks += len(chunk_objects)
            print(f"  Inserted: 1 document + {len(chunk_objects)} chunks")

        await session.commit()

    print(f"\n{'='*60}")
    print(f"Seeding complete. Inserted {total_chunks} chunks across {len(DOCUMENTS)} documents.")
    print("Evidence Citations should now appear in workflow runs.")


if __name__ == "__main__":
    asyncio.run(main())
