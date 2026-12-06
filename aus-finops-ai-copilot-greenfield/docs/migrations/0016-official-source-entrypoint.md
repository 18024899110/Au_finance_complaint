# 0016 Official Source Entrypoint

This forward migration adds nullable `entrypoint_url` to immutable official-source allowlist
versions. It deliberately does not infer a URL from the previously approved origin and path
prefixes. Existing rows without an exact entrypoint remain fail-closed for background fetching.

To resume a source, a System Administrator proposes a new configuration version containing an
entrypoint inside the existing approved origin/path scope and a different System Administrator
approves it. Roll forward with a corrected new version; do not alter an immutable historical row.
