# Export Renderer Candidate Report

## Status

The candidate is **not approved or activated**. This report records discovery evidence only.
The runtime must remain fail-closed until the security scan, real DOCX/PDF fidelity and crash
matrix, configuration binding, and human approval checkpoint are complete.

## Candidate

- Image: `gotenberg/gotenberg:8.36.0-libreoffice`
- Immutable reference: `gotenberg/gotenberg@sha256:88f9cc4a8b9468443220a0b945174c794880c1b6d3d583efba6e2319e509ac92`
- Image ID: `sha256:88f9cc4a8b9468443220a0b945174c794880c1b6d3d583efba6e2319e509ac92`
- Image size: `437032086` bytes
- Gotenberg version: `8.36.0` (OCI image label)
- LibreOffice: `26.2.5.2 620(Build:2)`
- Font manifest SHA-256: `30cabd5829763e80df83835e958a6c2d0500c19ac93b1ab114ba905cde332b81`

## Evidence Collected

1. `docker pull` completed and returned the immutable digest above.
2. `docker image inspect` returned the same immutable digest and image ID.
3. The image ran with `--network none`; no default route was present and no proxy environment
   variable was injected.
4. The image reports the expected Gotenberg help surface and LibreOffice version.
5. Gotenberg's repository license is MIT. The bundled LibreOffice package declares MPL-2.0 and
   includes third-party notices in `/usr/share/doc/libreoffice-core/copyright`.

## Outstanding Gates

- Docker Scout or an equivalent approved vulnerability scanner has not run because the local
  Docker Scout CLI requires authentication. No clean security result is claimed.
- A real pinned-image smoke conversion produced structurally valid PDFs, but repeated conversion
  of the same DOCX changed `/CreationDate`, `/DocChecksum` and trailer `/ID`; the two 14934-byte
  outputs had different SHA-256 values. Deterministic metadata normalization is therefore still
  required before artifact identity can be trusted.
- The real canonical DOCX fixture, PDF conversion, page/text/order checks, font substitution
  report, timeout, crash/retry, approval invalidation during render, object checksum and idempotent
  artifact publication tests are not yet complete.
- The candidate has not been added to Compose, dependency configuration, or capability activation.
- User approval of this exact immutable candidate is still required after the missing security and
  fidelity evidence is attached.
