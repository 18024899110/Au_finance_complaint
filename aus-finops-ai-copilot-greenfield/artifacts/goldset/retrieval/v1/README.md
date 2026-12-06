# Retrieval Gold Set v1

This is a synthetic, content-free retrieval evaluation fixture. It contains no customer Case,
attachment, policy, or production query data. The manifest binds the JSONL hash, a corpus manifest
hash, and the Plan 01 experiment protocol reference.

The five source groups are isolated across `development`, `locked_holdout`, `hard_safety`,
`capacity`, and `business_uat`. The locked holdout is not an approval to tune or activate a
retrieval configuration. A candidate must still pass the registered experiment protocol, hard
security gates, human review, and Plan 09 controlled enablement.
