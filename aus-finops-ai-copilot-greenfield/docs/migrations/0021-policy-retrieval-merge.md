# 0021 Policy Retrieval Migration Merge

This revision merges the independent `0016_official_source_entrypoint` and
`0020_policy_lifecycle` branches. It contains no schema changes.

The merge keeps both predecessors in Alembic history, so a clean development database applies
both changes before reaching one unambiguous head. Downgrading the merge only restores the two
heads; normal rollback must then downgrade each predecessor according to its own documented
constraints. Forward migration is the supported recovery path after either predecessor has been
applied.
