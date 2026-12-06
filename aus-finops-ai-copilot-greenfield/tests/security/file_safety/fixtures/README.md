# File-safety fixtures

Only synthetic, non-malicious fixtures may be committed here. Tests generate their small TXT and
EICAR inputs at runtime. The EICAR string is never committed and live-malware tests require both
the isolated Docker profile and `FILE_SAFETY_LIVE_MALWARE=1`.
