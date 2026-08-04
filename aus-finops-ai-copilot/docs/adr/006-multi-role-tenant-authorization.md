# ADR 006 - Multi-role tenant authorization and trusted actor resolution

**Date:** 2026-08-04
**Status:** Accepted

## Context

The legacy API stores one tenant and one ordered role on each user. JWT role claims and a universal
development token can therefore become authorization truth, while the numeric role hierarchy lets
an administrator inherit unrelated Case access. That model cannot enforce tenant memberships,
resource scope, multiple independent duties, or separation of human approvers.

## Decision

One global user identity may have active memberships in multiple tenants. Each request selects one
tenant in the JWT, and the API resolves the current user, tenant, membership, roles, direct grants,
and resource grants from PostgreSQL into an immutable `AuthorizedActor`. Token role claims are
ignored.

The five human roles are independent and multi-valued:

- Case Handler;
- Compliance Reviewer;
- Knowledge Manager;
- System Administrator;
- Audit / Risk Reader.

Permissions use a closed, explicit vocabulary. There is no role rank, wildcard grant, prefix
matching, or `admin = all` rule. Independent permissions such as Case assignment, escalation,
Legal Hold, and platform Kill Switch authority require explicit grants.

## Resource scope

- A Case Handler can access a Case they created, are currently assigned to, or hold an active
  explicit Case resource grant for.
- A Compliance Reviewer can access only assigned review Cases.
- An Audit / Risk Reader can access Case-domain data only through an active explicit Case grant.
- A System Administrator has operational audit, configuration, identity, metrics, and tenant Kill
  Switch capabilities, but no default Case body, attachment, Evidence, Draft, or Case audit access.
- Repository queries apply tenant and resource scope in SQL. Tenant-wide reads followed by Python
  filtering are prohibited.

Object reads conceal tenant or grant mismatches with `404`; prohibited actions on an otherwise
authorized object return `403`. Unknown permissions fail closed and produce a redacted operational
audit event.

## Four-eyes administration

High-risk access changes, security feature enablement, and Kill Switch restoration require two
different active human System Administrators with the required permission at decision time. A
person cannot approve their own proposal even when they hold several roles. Agents, Workers,
service accounts, and system actors cannot satisfy a human approval step.

Emergency engagement or suspension remains an immediate action for one explicitly authorized
human. Restoration follows the independent approval path. Global Kill Switch authority uses
separately bootstrapped platform permissions and is not implied by tenant administration.

## Authentication and migration

Local development uses short-lived ordinary JWTs for seeded database identities. The universal
`dev-token` bypass is removed, and staging or production cannot enable the local issuer.

Migration follows expand, migrate, contract. The new membership and grant schema is populated
first; legacy `users.tenant_id` and `users.role` values are retained temporarily as nullable
`legacy_tenant_id` and `legacy_role` reconciliation evidence. Runtime authorization stops reading
them before a later validated migration removes them.

## Audit visibility

System Administrators can read redacted tenant operational events required for configuration,
identity, health, and Kill Switch management. Audit / Risk Readers can read tenant operational
events and Case-domain audit only when their explicit Case scope permits it. Operational access
never exposes Case before/after bodies by default.

## Rejected alternatives

- Ordered roles or implicit administrator inheritance;
- JWT role claims as current authorization truth;
- a broad administrator with default business-content access;
- tenant-wide repository reads filtered in application memory;
- a universal development authentication bypass;
- allowing a service account or one natural person to satisfy both approval steps.

## Consequences

Every user-facing service receives one typed `AuthorizedActor`. PostgreSQL becomes the durable
authorization truth, so revoked roles and grants take effect on the next request without replacing
the JWT. Resource-aware authorization adds explicit queries and tests, but prevents tenant and
Case enumeration and gives later Agent, policy, Draft, and experience domains one consistent
security boundary.
