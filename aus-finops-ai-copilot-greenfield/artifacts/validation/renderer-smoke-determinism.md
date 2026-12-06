# Renderer Candidate Smoke Evidence

Candidate: `gotenberg/gotenberg@sha256:88f9cc4a8b9468443220a0b945174c794880c1b6d3d583efba6e2319e509ac92`

The canonical dependency-free DOCX fixture was converted twice with the pinned image. Both
requests returned HTTP success and produced structurally valid PDF 1.7 files (`qpdf --check`), but
the output was not byte deterministic:

| Output | Bytes | SHA-256 |
| --- | ---: | --- |
| `renderer-smoke-output-1.pdf` | 14934 | `282887d9178645911fb759929973fdb79f562bc1794e02fbe021e5018cb6cad2` |
| `renderer-smoke-output-2.pdf` | 14934 | `99f27d0e1988e797ef29ad2df7d9eb768ad1875f4c59dd9294e034ecc1ba7f9e` |

`qpdf --show-object=14` showed the only observed metadata difference was the generated
`/CreationDate` (`D:20260818043401Z'` versus `D:20260818043402Z'`). The trailer `/DocChecksum` and
`/ID` also changed. This is a failed determinism check, not a renderer approval.

The candidate remains blocked until an approved adapter normalizes or explicitly binds these
metadata inputs and the resulting artifacts pass the complete DOCX/PDF, crash/retry, approval
recheck, checksum and idempotent publish matrix.
