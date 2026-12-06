# ADR 013: Development Account Governance and Tenant Onboarding

## Status

Accepted for implementation planning on 2026-08-25. This ADR applies to the Greenfield development
environment. It does not approve production authentication or feature activation.

## Context

The previous Web slice only accepts a development JWT issued by a command-line helper and exchanges it
for an HttpOnly cookie. It has no login page, credential store, tenant onboarding, invitation control,
account administration, or role-application workflow. The fixed 15-minute local-token lifetime makes
ordinary local testing impractical and is not an authentication design.

The product must retain tenant isolation, five non-hierarchical human roles, immutable audit, resource
scope checks, and System Administrator separation from Case content. A generic superuser or a permanent
shared tenant code would violate those constraints.

## Decision

1. Unauthenticated Web visitors are routed to login. Development also exposes a registration path.
2. Development authentication uses local accounts, password-derived credentials and opaque server-side
   sessions. Browser session identifiers are HttpOnly, Secure when HTTPS is used, SameSite, CSRF-protected
   and never available to client JavaScript. The prior `LOCAL_TOKEN_*` issuer is not the normal login path
   and is retired after migration validation.
3. A global user identity may have memberships in several tenants. A successful login selects exactly one
   active tenant membership; the server resolves roles, grants and scope for that membership on every
   authenticated request.
4. Tenant joining uses administrator-created invitation codes. Codes are shown once and persisted only as
   salted/peppered verifier material plus a non-secret fingerprint. They are bounded by tenant, expiry,
   usage policy, revocation and immutable audit. Registration produces only an active `case_handler`
   membership after the invitation is atomically consumed.
5. System Administrators manage accounts and invitations within their authorized tenant, but have no
   implicit Case, attachment, Evidence, Draft or policy-text access. Account deletion is a reversible
   deactivation; historical identity and audit records remain.
6. A user requests elevated roles through an immutable role-application record. All role, direct-permission
   and resource-grant elevation, revocation or restoration requires two different natural-person System
   Administrators. The applicant and proposer cannot supply either required approval for that request.
7. The first administrator is created only by an explicit deployment/bootstrap process with a bootstrap
   audit event. The normal UI cannot create a first administrator or bypass the two-administrator rule.
8. Production authentication remains an explicit future OIDC/SAML integration. Local accounts, the
   invitation register endpoint and development session configuration must fail closed outside development.

## Consequences

- The login page removes the need for users to obtain a 15-minute terminal token for normal testing.
- Existing direct JWT route tests remain valid as API authentication tests, but Web login tests must prove
  cookie/CSRF/origin handling, session revocation and role/scope resolution.
- This requires new migrations, Domain Services, API routes, BFF allowlist entries, management UI and
  audit events. Existing Case data and feature-enable gates do not change.
- Password policy, exact session lifetime, rate limits, lockout thresholds and recovery factors are security
  configuration values. They require an approved development-security configuration before enabling local
  credentials; no hard-coded 15-minute replacement is introduced.

## Rejected Alternatives

- A permanent plain-text tenant code: it is hard to revoke and can silently grant access after disclosure.
- A universal superuser: it breaks least privilege, Case scope and four-eyes approval.
- Making the existing JWT lifetime unlimited: it does not add login, revocation, invitation governance or
  account lifecycle controls.
- Shipping local credentials in production: financial-institution production identity must use a separately
  approved enterprise identity integration.
