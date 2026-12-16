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
   - Search local personal Zotero databases safely without acquiring write locks (`mode=ro&immutable=1`), or audit `.bib` / `--dois-file` (`.txt`/`.tsv`/`.csv`/`.json`) online via the **3-Source DOI Cascade** (`Crossref / OpenAlex -> NCBI PubMed E-Utilities -> doi.org/api/handles`) so recently minted (`<30`-day) DOIs resolve cleanly alongside retraction screening:
     ```bash
     python3 scripts/gewu_cli.py cite-check \
       --dois-file 00_governance/dois.tsv \
       --provider auto \
       --output 00_governance/cite_check.json
     ```

2. **Signed Evidence Pack Export (`export-evidence-pack`, `gewu.evidence_bundle.v1.0` / `v1.1` / `v2.0` + `RO-Crate 1.1`)**:
   - Recompute and verify `CLAIMS_LEDGER.tsv`, attach `design_constraints`, `negative_and_null_findings[]` (`mandatory_disclosure: true`), `danqing.fidelity_certificate.v1.0` receipts, optional `v1.1`/`v2.2` blocks (`--recompute-report`, `--timestamp-anchor`, `--curated-modules-json`, `--superseded-identifiers-json`, `--domain-kb-json`, `--visual-intent-json` -> `visual_intent_hints[]` mapping `stat_type` to canonical Danqing `recipe_id`s + `cutpoint_policy` so Wenshu and Danqing skip mundane default plots), Contract E `--defect-tickets`, and `--ro-crate-out` (`RO-Crate 1.1` / `W3C PROV-O`), signing canonical `bundle_sha256`. Confirm monotonic DAG order (`Data/Stats < PNG < Notes < Cloud < Freeze < Bundle`), post-run `Tool_Status` reference re-sync, and single-release table homogeneity prior to export:
     ```bash
     python3 scripts/domain_kb.py export-context \
       --db 00_governance/research_world.sqlite \
       --output 00_governance/domain_knowledge_context.json
     python3 scripts/gewu_cli.py export-evidence-pack \
       --project-dir /path/to/project \
       --allowed-claim-scope ASSOCIATIVE \
       --strict-frozen \
       --domain-kb-json 00_governance/domain_knowledge_context.json \
       --curated-modules-json 00_governance/curated_modules.json \
       --superseded-identifiers-json 00_governance/superseded_ids.json \
       --recompute-report results/recompute.json \
       --ro-crate-out deliverables/ro_crate \
       --output 00_governance/evidence_bundle.json
     ```

3. **Surgical Post-Writing Epistemic Gate (`verify-evidence-binding`)**:
   - Audit compiled manuscripts and `*.wenshu_manifest.json` (`wenshu.compile_manifest.v1.0`) for cryptographic provenance, scope-overclaim prevention (with negation-prefix guard), mandatory null non-omission, `curated_modules_provenance[]` & `superseded_identifiers[]` integrity, the **Public Display Vocabulary Firewall** (`PUBLIC_INTERNAL_JARGON_LEAK`), Contract E `--defect-tickets` / `--emit-defect-tickets` round-trip, and privacy leaks:
     ```bash
     python3 scripts/gewu_cli.py verify-evidence-binding \
       --bundle 00_governance/evidence_bundle.json \
       --repo-root /path/to/project \
       --manifest deliverables/manuscript.wenshu_manifest.json \
       --emit-defect-tickets 00_governance/defect_tickets.json \
       --output 00_governance/binding_report.json
     ```

4. **Pre-Release Privacy & Public-Vocabulary Scan (`audit-privacy`)**:
   ```bash
   python3 scripts/gewu_cli.py audit-privacy \
     --target-dir /path/to/repo \
     --check-public-jargon \
     --output /tmp/privacy_audit.json
   ```
   Confirm `0` leaked local home paths, private IPs, tokens, or personal emails (and `0` internal-audit jargon leaks when `--check-public-jargon` is enabled on public deliverables).
