---
name: gewu-evidence
description: Signed evidence ledger, read-only Zotero/DOI retraction audit, Evidence Pack verification, and pre-release privacy gate for Gewu (格物). Hands off narrative drafting to Wenshu and visual figures/tables to Danqing.
---

# Gewu Evidence Verification & Three-Pillar Handoff (`gewu-evidence`)

Per `SUITE_INTEROP_CONTRACT_v1`, **`gewu` does NOT write manuscript prose or render visual figures**:
- **格物 (`gewu`)** verifies upstream `L0–L3` numbers, `CLAIMS_LEDGER.tsv` provenance, verified prior DOIs, and privacy hygiene, then exports a signed Evidence Pack (`export-evidence-pack`).
- **丹青 (`danqing`)** renders publication multi-panel layouts (`jianjia`), lossless vector recoloring, tables, and `*.cert.json` cross-modal fidelity receipts.
- **文枢 (`wenshu`)** owns story-archetype routing, narrative drafting, empirical discourse checks, and `.docx` compilation.

## Core Handoff Workflow

1. **Upstream Prior-Literature & Retraction Audit (`cite-check`)**:
   - Search local personal Zotero databases safely without acquiring write locks (`mode=ro&immutable=1`):
     ```bash
     python3 scripts/gewu_cli.py cite-check \
       --zotero-db /path/to/zotero.sqlite \
       --zotero-query "spatial transcriptomics" \
       --output 00_governance/zotero_hits.json
     ```
   - Audit `.bib` / `.md` DOIs against Crossref and EuropePMC (`--verify-online`, rate-limited) to confirm existence and screen for retractions before exporting `CITATIONS_VERIFIED.bib`.

2. **Signed Evidence Pack Export (`export-evidence-pack`, `gewu.evidence_bundle.v1.0`)**:
   - Recompute and verify every row in the 9-column `CLAIMS_LEDGER.tsv`, attach locked `design_constraints` (`allowed_claim_scope` enum + `forbidden_overclaim_terms`), first-class `negative_and_null_findings[]` (`mandatory_disclosure: true`), `danqing.fidelity_certificate.v1.0` receipts, and sign canonical `bundle_sha256`:
     ```bash
     python3 scripts/gewu_cli.py export-evidence-pack \
       --project-dir /path/to/project \
       --allowed-claim-scope ASSOCIATIVE \
       --strict-frozen \
       --output 00_governance/evidence_bundle.json
     ```

3. **Surgical Post-Writing Epistemic Gate (`verify-evidence-binding`)**:
   - Audit compiled manuscripts and `*.wenshu_manifest.json` (`wenshu.compile_manifest.v1.0`) for cryptographic provenance, scope-overclaim prevention, mandatory null non-omission, and privacy leaks:
     ```bash
     python3 scripts/gewu_cli.py verify-evidence-binding \
       --bundle 00_governance/evidence_bundle.json \
       --repo-root /path/to/project \
       --manifest deliverables/manuscript.wenshu_manifest.json \
       --output 00_governance/binding_report.json
     ```

4. **Pre-Release Privacy Leak Scan (`audit-privacy`)**:
   ```bash
   python3 scripts/gewu_cli.py audit-privacy \
     --target-dir /path/to/repo \
     --output /tmp/privacy_audit.json
   ```
   Confirm `0` leaked local home paths, private IPs, tokens, or personal emails before releasing skill bundles or handing artifacts externally.
