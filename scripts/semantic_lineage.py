#!/usr/bin/env python3
"""
semantic_lineage.py — Empirical 20K Statistical Method & Variable/Sample-N Dataflow
Lineage Auditor for Gewu (格物) Empirical Research OS (100% Python 3.9+ stdlib).

Audit Scope:
  1. METHOD_CLAIM_CODE_DISCONNECT (CRITICAL): 9 statistical families grounded in
     GOLD_CLASSIC_20K (GLMM, LOMO/LOO, DESeq2/edgeR pseudobulk, BH-FDR, Cox/KM survival,
     non-parametric rank tests, logistic regression, cross-validation, permutation/bootstrap).
  2. PSEUDOREPLICATION_UNIT_MISMATCH (CRITICAL): Cell/spot/bin data flowing into inferential
     tests in Python AST or R without unit-level aggregation or mixed-effects modeling.
  3. DATAFLOW_PRE_SPLIT_LEAKAGE (CRITICAL): Python AST dataflow check catching scaler/PCA/
     feature-selector `.fit`/`.fit_transform` on `X` before `train_test_split`/`KFold` on `X`.
  4. PY_COLLINEAR_BATCH_CORRECTION & R_COLLINEAR_BATCH_CORRECTION (CRITICAL): Batch integration
     on Slide/Treatment/Arm/Condition without `# NON_COLLINEAR_DESIGN_VERIFIED:`.
  5. SILENT_NAN_ZERO_FILL_DILUTION & SILENT_SAMPLE_EXCLUSION (HIGH).
  6. SAMPLE_N_LINEAGE_MISMATCH (CRITICAL): Claimed sample size N contradicting code unit definitions.
  7. SURVIVAL_PH_ASSUMPTION_UNCHECKED (MEDIUM advisory).
"""
# UNIT_OF_INFERENCE: semantic_lineage_audit
from __future__ import annotations

import argparse
import ast
import csv
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union


def _set_safe_csv_field_limit() -> None:
    """Safely raise csv.field_size_limit so wide bioinformatics TSVs (>128 KB) never crash."""
    max_int = sys.maxsize
    while True:
        try:
            csv.field_size_limit(max_int)
            break
        except OverflowError:
            max_int //= 10


_set_safe_csv_field_limit()

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import r_forensics  # noqa: E402

_BENIGN_EXCLUSION_TOKENS = {
    "", "na", "nan", "null", "none", "fail", "failed", "unknown",
    "unassigned", "doublet", "doublets", "low_quality", "empty", "qc_fail",
}

_METHOD_LINEAGE_SPECS: List[Tuple[str, re.Pattern[str], re.Pattern[str], str]] = [
    (
        "MIXED_EFFECTS_GLMM",
        re.compile(r"\b(?:glmm|mixed[- ]effects?|mixed\s+model|lme\d?|lmer|glmer|random\s+intercept)\b", re.IGNORECASE),
        re.compile(r"\b(?:lmer|glmer|glmmTMB|lme|MixedLM|mixedlm|BinomialBayesMixedGLM|statsmodels\.formula\.api)\b"),
        "Mixed-effects / GLMM model call (lmer, glmer, glmmTMB, MixedLM, BinomialBayesMixedGLM)",
    ),
    (
        "LEAVE_ONE_UNIT_OUT",
        re.compile(r"\b(?:lomo|loso|loco|leave[- ]one[- ](?:mouse|sample|subject|cohort|unit)[- ]out)\b", re.IGNORECASE),
        re.compile(r"\b(?:LeaveOneOut|LeaveOneGroupOut|LOOCV|jackknife)\b|for\s+[A-Za-z0-9_]+\s+in\s+(?:mice|samples|subjects|cohorts|units|groups)\b|holdout_?(?:mouse|sample|unit)", re.IGNORECASE),
        "Leave-one-unit-out loop or scikit-learn LeaveOneOut/LeaveOneGroupOut",
    ),
    (
        "PSEUDOBULK_QLF_DESEQ2",
        re.compile(r"\b(?:deseq2|edger[- ]qlf|glmqlf|pseudobulk\s+(?:de|diff|glm|qlf))\b", re.IGNORECASE),
        re.compile(r"\b(?:DESeqDataSet(?:From[A-Za-z]+)?|DESeq|DeseqDataSet|glmQLFit|glmQLFTest|DGEList|edgeR)\b"),
        "Pseudobulk count model call (DESeqDataSet/DESeq, DGEList/glmQLFit/glmQLFTest)",
    ),
    (
        "BH_FDR_CORRECTION",
        re.compile(r"\b(?:bh[- ]fdr|benjamini[- ]hochberg|fdr[- ]adjusted|padj|q[- ]value)\b", re.IGNORECASE),
        re.compile(r"\b(?:p\.adjust|multipletests|false_discovery_control|fdrcorrection|qvalue|padj)\b"),
        "Multiple-testing FDR control call (p.adjust, multipletests, false_discovery_control, qvalue)",
    ),
    (
        "SURVIVAL_COX_KM",
        re.compile(r"\b(?:cox\s+proportional|coxph|hazard\s+ratio|kaplan[- ]meier|log[- ]rank)\b", re.IGNORECASE),
        re.compile(r"\b(?:coxph|survfit|survdiff|CoxPHFitter|KaplanMeierFitter|logrank_test|lifelines|survival)\b"),
        "Survival analysis call (coxph, survfit, survdiff, CoxPHFitter, KaplanMeierFitter, logrank_test)",
    ),
    (
        "NONPARAMETRIC_RANK_TEST",
        re.compile(r"\b(?:wilcoxon|mann[- ]whitney|kruskal[- ]wallis)\b", re.IGNORECASE),
        re.compile(r"\b(?:wilcox\.test|kruskal\.test|mannwhitneyu|wilcoxon|ranksums|kruskal)\b"),
        "Non-parametric rank test call (wilcox.test, kruskal.test, mannwhitneyu, wilcoxon, ranksums, kruskal)",
    ),
    (
        "LOGISTIC_REGRESSION",
        re.compile(r"\b(?:logistic\s+regression|odds\s+ratio)\b", re.IGNORECASE),
        re.compile(r"\b(?:LogisticRegression|Logit|smf\.logit)\b|family\s*=\s*['\"]?binomial"),
        "Logistic regression model call (LogisticRegression, Logit, smf.logit, glm family=binomial)",
    ),
    (
        "CROSS_VALIDATION",
        re.compile(r"\b(?:cross[- ]validation|k[- ]fold|stratified\s+k[- ]fold|group\s+k[- ]fold)\b", re.IGNORECASE),
        re.compile(r"\b(?:KFold|StratifiedKFold|GroupKFold|cross_val_score|cross_validate|vfold_cv|createFolds|trainControl|cv\.glmnet)\b"),
        "Cross-validation call (KFold, StratifiedKFold, GroupKFold, cross_val_score, vfold_cv, createFolds)",
    ),
    (
        "PERMUTATION_BOOTSTRAP",
        re.compile(r"\b(?:permutation\s+test|bootstrap)\b", re.IGNORECASE),
        re.compile(r"\b(?:permutation_test|bootstrap|resample|boot)\s*\(|np\.random\.permutation|rng\.permutation|replace\s*=\s*(?:TRUE|True)\b"),
        "Permutation or bootstrap resampling call (permutation_test, bootstrap, resample, boot, replace=TRUE)",
    ),
]

_ML_COMPBIO_LINEAGE_SPECS: List[Tuple[str, re.Pattern[str], re.Pattern[str], str]] = [
    (
        "CONTRASTIVE_INFONCE_LOSS",
        re.compile(r"\b(?:InfoNCE|contrastive\s+loss|NT-Xent)\b", re.IGNORECASE),
        re.compile(r"(?:InfoNCE|NTXent|contrastive_loss|log_softmax|cosine_similarity)"),
        "Contrastive InfoNCE / NT-Xent loss (InfoNCE, NTXent, contrastive_loss, log_softmax, cosine_similarity)",
    ),
    (
        "FOCAL_LOSS",
        re.compile(r"\bfocal\s+loss\b", re.IGNORECASE),
        re.compile(r"(?:FocalLoss|focal_loss|gamma.*alpha)"),
        "Focal loss implementation (FocalLoss, focal_loss, gamma/alpha weighting)",
    ),
    (
        "L1_LASSO_PENALTY",
        re.compile(r"\b(?:L1\s+regularization|LASSO|L1\s+penalty)\b", re.IGNORECASE),
        re.compile(r"(?:Lasso|l1_ratio|penalty\s*=\s*['\"]l1['\"]|alpha\s*=.*l1)"),
        "L1 / LASSO regularization (Lasso, l1_ratio, penalty='l1', alpha=...l1)",
    ),
    (
        "DROPOUT_REGULARIZATION",
        re.compile(r"\bdropout\b", re.IGNORECASE),
        re.compile(r"(?:Dropout|dropout)"),
        "Dropout regularization (Dropout, dropout)",
    ),
    (
        "SCT_OR_TMM_NORMALIZATION",
        re.compile(r"\b(?:SCTransform|TMM\s+normalization|trimmed\s+mean\s+of\s+M)\b", re.IGNORECASE),
        re.compile(r"(?:SCTransform|calcNormFactors|TMM)"),
        "SCTransform or TMM normalization (SCTransform, calcNormFactors, TMM)",
    ),
    (
        "SPATIAL_KNN_OR_DELAUNAY_GRAPH",
        re.compile(r"\b(?:Delaunay\s+triangulation|k-nearest\s+neighbor(?:s)?\s+graph|spatial\s+kNN\s+graph)\b", re.IGNORECASE),
        re.compile(r"(?:Delaunay|NearestNeighbors|kneighbors_graph|FindNeighbors|spatial_neighbors)"),
        "Spatial kNN or Delaunay graph construction (Delaunay, NearestNeighbors, kneighbors_graph, FindNeighbors, spatial_neighbors)",
    ),
]

_MANUSCRIPT_METHOD_SPECS: List[Tuple[str, re.Pattern[str], re.Pattern[str], str]] = (
    _METHOD_LINEAGE_SPECS + _ML_COMPBIO_LINEAGE_SPECS
)

_NEGATED_SENTENCE_RE = re.compile(
    r"\b(?:without|did\s+not|do\s+not|not\s+apply|rather\s+than|instead\s+of|excluded)\b",
    re.IGNORECASE,
)

_HYPERPARAM_SPECS: List[Tuple[str, str, re.Pattern[str], re.Pattern[str], bool]] = [
    (
        "dropout_rate",
        "dropout rate",
        re.compile(
            r"\bdropout\s*(?:rate|prob(?:ability)?)?\s*(?:\(\s*p\s*(?:of|=|:)\s*(0?\.\d+)\s*\)|(?:of|=|:)?\s*(0?\.\d+))",
            re.IGNORECASE,
        ),
        re.compile(r"(?:\bdropout(?:_rate|_p)?\s*(?:=|<-)\s*(0?\.\d+)|\bDropout\(\s*(?:p\s*=\s*)?(0?\.\d+))"),
        False,
    ),
    (
        "learning_rate",
        "learning rate",
        re.compile(r"\blearning\s+rate\s*(?:of|=|:)?\s*([0-9]+(?:\.[0-9]+)?[eE]-?\d+|0?\.\d+)\b", re.IGNORECASE),
        re.compile(r"\b(?:lr|learning_rate)\s*(?:=|<-)\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?\d+)?|0?\.\d+)\b"),
        False,
    ),
    (
        "permutation_count",
        "permutation count",
        re.compile(r"\b(\d{2,6})\s*permutations\b", re.IGNORECASE),
        re.compile(r"\b(?:n_perm|n_permutations|num_permutations|nperm)\s*(?:=|<-)\s*(\d+)\b", re.IGNORECASE),
        True,
    ),
    (
        "knn_k",
        "kNN k",
        re.compile(r"\bk\s*=\s*(\d+)\s*(?:nearest\s+neighbors?|neighbors?)\b", re.IGNORECASE),
        re.compile(r"\b(?:n_neighbors|k_neighbors|k)\s*(?:=|<-)\s*(\d+)\b", re.IGNORECASE),
        True,
    ),
]

_MD_REFS_HEADING_RE = re.compile(
    r"^\s{0,3}(#{1,6})\s*(?:References|Bibliography|Works\s+Cited)\b[^\n]*$",
    re.IGNORECASE | re.MULTILINE,
)
_TEX_REFS_HEADING_RE = re.compile(
    r"(?:\\(?:sub)*section\*?\{\s*(?:References|Bibliography)\s*\}|\\begin\{thebibliography\}|\\bibliography\s*\{)",
    re.IGNORECASE,
)
_MD_METHODS_HEADING_RE = re.compile(
    r"^\s{0,3}(#{1,6})\s*(?:STAR\s+Methods|Materials\s+and\s+Methods|Experimental\s+Procedures|Methodology|Methods)\b[^\n]*$",
    re.IGNORECASE | re.MULTILINE,
)
_TEX_METHODS_HEADING_RE = re.compile(
    r"\\((?:sub)*)section\*?\{\s*(?:STAR\s+Methods|Materials\s+and\s+Methods|Experimental\s+Procedures|Methodology|Methods)\s*\}",
    re.IGNORECASE,
)

_PY_ZERO_FILL_RE = re.compile(r"(?:\.fillna\s*\(\s*0(?:\.0+)?\s*[,)]|\bnp\.nan_to_num\s*\()")
_R_ZERO_FILL_RE = re.compile(
    r"(?:is\.na\s*\([^)]+\)\s*(?:<-|=)\s*0(?:\.0+)?\b|\breplace_na\s*\([^)]*0(?:\.0+)?\s*\))"
)
_R_BATCH_CALL_RE = re.compile(
    r"\b(?:RunHarmony|HarmonyMatrix|removeBatchEffect|ComBat|ComBat_seq|IntegrateLayers|IntegrateData|fastMNN|mnnCorrect)\s*\("
)
_COLLINEAR_VAR_RE = re.compile(
    r"(?:^|[^a-z0-9])(?:slide(?:_[a-z0-9]+)?|treatment(?:_[a-z0-9]+)?|arm|condition(?:_[a-z0-9]+)?)(?:$|[^a-z0-9])",
    re.IGNORECASE,
)
_UNIT_COL_RE = re.compile(r"^(?:sample|patient|mouse|subject|donor|slide|case|cohort|orig\.ident|specimen)(?:_id)?$", re.IGNORECASE)
_UNIT_COUNT_VAR_RE = re.compile(r"^(?:n_mice|n_mouse|n_samples|n_patients|n_subjects|n_units|n_donors)$", re.IGNORECASE)
_UNIT_LIST_VAR_RE = re.compile(r"^(?:sample_ids|mouse_ids|patient_ids|subject_ids|mice|patients|subjects|samples|cohorts)$", re.IGNORECASE)
_CELL_VAR_RE = re.compile(r"(?:cell|spot|bin|barcode|single_cell|adata)", re.IGNORECASE)
_PY_STAT_FUNCS = {"ttest_ind", "mannwhitneyu", "ranksums", "wilcoxon", "kruskal", "f_oneway", "ols", "OLS", "Logit", "logit"}
_PY_PREPROC_TYPES = {
    "StandardScaler", "MinMaxScaler", "RobustScaler", "PCA", "TruncatedSVD",
    "SelectKBest", "SelectPercentile", "RFE", "RFECV", "VarianceThreshold",
    "QuantileTransformer", "PowerTransformer", "MaxAbsScaler", "SMOTE", "ADASYN",
    "SimpleImputer", "KNNImputer", "TfidfVectorizer", "CountVectorizer",
}
_PY_SPLIT_FUNCS = {
    "train_test_split", "KFold", "StratifiedKFold", "GroupKFold",
    "RepeatedStratifiedKFold", "StratifiedGroupKFold", "LeaveOneOut",
    "LeaveOneGroupOut", "cross_val_score", "cross_validate",
    "GridSearchCV", "RandomizedSearchCV",
}
_POST_BASELINE_PRED_RE = re.compile(
    r"\b(?:(?:on_?tx|on_?treat(?:ment)?|post_?baseline|post_?tx|post_?treat(?:ment)?|landmark|"
    r"month_?\d+|m\d+_|week_?\d+|wk_?\d+|day_?(?!0\b)\d+|pb(?!0\b)\d+|follow_?up|delta_|change_)[A-Za-z0-9_]*|"
    r"[A-Za-z0-9_]+_(?:on_?tx|post|pb(?!0\b)\d+|delta|change|month\d+|wk\d+|landmark))\b",
    re.IGNORECASE,
)
_PY_BATCH_FUNCS = {"harmony_integrate", "run_harmony", "combat", "bbknn", "setup_anndata"}

_R_CELL_CONSTRUCT_RE = re.compile(
    r"(?:@meta\.data|\$meta\.data|\bFetchData\b|\bGetAssayData\b|\bcolData\b|\bcells_df\b|\bspots_df\b|\bbins_df\b|\bbarcodes\b)",
    re.IGNORECASE,
)
_R_AGG_OR_MIXED_RE = re.compile(
    r"\b(?:AggregateExpression|PseudobulkExpression|aggregateAcrossCells|DESeqDataSetFromMatrix|DGEList|summarizeToGene|lmer|glmer|glmmTMB|lme|group_by)\b"
)
_R_INF_TEST_RE = re.compile(r"\b(?:wilcox\.test|t\.test|kruskal\.test|FindMarkers|FindAllMarkers)\s*\(")
_R_SILENT_EXCL_RE = re.compile(
    r"(?:subset|filter)\s*\([^;]*(?:sample_id|mouse_id|patient_id|subject_id|Sample_ID|orig\.ident)\s*(?:!=|%in%)\s*([^)]+)\)|"
    r"\[\s*[^,\]]*(?:sample_id|mouse_id|patient_id|subject_id|Sample_ID)\s*!=\s*['\"]([^'\"]+)['\"]",
    re.IGNORECASE,
)

_PKG_SCAN_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("survival", re.compile(r"\b(?:library\s*\(\s*['\"]?survival|coxph|survfit|lifelines)\b")),
    ("Seurat", re.compile(r"\b(?:library\s*\(\s*['\"]?Seurat|FindMarkers|RunHarmony|AggregateExpression)\b")),
    ("DESeq2", re.compile(r"\b(?:library\s*\(\s*['\"]?DESeq2|DESeqDataSet|DESeq\s*\()\b")),
    ("limma", re.compile(r"\b(?:library\s*\(\s*['\"]?limma|removeBatchEffect|eBayes|lmFit)\b")),
    ("edgeR", re.compile(r"\b(?:library\s*\(\s*['\"]?edgeR|DGEList|glmQLFit|glmQLFTest)\b")),
    ("lme4", re.compile(r"\b(?:library\s*\(\s*['\"]?lme4|lmer\s*\(|glmer\s*\()\b")),
    ("scikit-learn", re.compile(r"\b(?:sklearn|train_test_split|StandardScaler|LogisticRegression|StratifiedKFold|GroupKFold)\b")),
    ("scanpy", re.compile(r"\b(?:import\s+scanpy|sc\.external\.pp\.harmony_integrate|sc\.pp\.combat|sc\.tl\.)\b")),
    ("statsmodels", re.compile(r"\b(?:statsmodels|MixedLM|mixedlm|multipletests|Logit)\b")),
    ("scipy", re.compile(r"\b(?:scipy\.stats|ttest_ind|mannwhitneyu|ranksums|kruskal)\b")),
]

_DEFAULT_NORMS_PATH = Path(__file__).resolve().parents[1] / "resources" / "gold_classic_20k_stat_norms.json"


def load_gold_20k_stat_norms(path: Optional[Path] = None) -> Dict[str, Any]:
    target = Path(path) if path else _DEFAULT_NORMS_PATH
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _read_ledger_rows(ledger_path: Optional[Path]) -> List[Dict[str, str]]:
    if ledger_path is None or not ledger_path.is_file():
        return []
    sep = "\t" if ledger_path.suffix.lower() in (".tsv", ".txt") else ","
    with open(ledger_path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        lines = [ln for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        return []
    return list(csv.DictReader(lines, delimiter=sep))


def _ctx_has(lines: Sequence[str], lineno: int, marker: str) -> bool:
    lo = max(0, lineno - 3)
    hi = min(len(lines), lineno + 1)
    return any(marker in ln for ln in lines[lo:hi])


def _call_name(node: ast.Call) -> str:
    fn = node.func
    if isinstance(fn, ast.Name):
        return fn.id
    if isinstance(fn, ast.Attribute):
        return fn.attr
    return ""


def _full_attr_str(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _full_attr_str(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    if isinstance(node, ast.Subscript):
        return _full_attr_str(node.value)
    if isinstance(node, ast.Call):
        return _full_attr_str(node.func)
    return ""


def _extract_names(node: ast.AST) -> Set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _is_pipeline_wrapped(call_node: ast.Call, parents: Dict[int, ast.AST]) -> bool:
    cur: Optional[ast.AST] = call_node
    for _ in range(6):
        cur = parents.get(id(cur))
        if cur is None:
            break
        if isinstance(cur, ast.Call) and _call_name(cur) in {"Pipeline", "make_pipeline"}:
            return True
    return False


def _collect_leaky_py_helpers(tree: ast.AST, parents: Dict[int, ast.AST]) -> Dict[str, int]:
    """Summarize helper functions that fit preprocessors without an internal CV split."""
    helpers: Dict[str, int] = {}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        local_prep: Set[str] = set()
        has_prep_fit = False
        has_internal_split = False
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                if _call_name(node.value) in _PY_PREPROC_TYPES:
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name):
                            local_prep.add(tgt.id)
            if isinstance(node, ast.Call):
                cn = _call_name(node)
                if cn in _PY_SPLIT_FUNCS or (
                    cn == "split"
                    and isinstance(node.func, ast.Attribute)
                    and any(k in _full_attr_str(node.func.value).lower() for k in ("kf", "skf", "gkf", "cv", "fold", "lopo", "loso", "leaveone"))
                ):
                    has_internal_split = True
                if cn in {"fit", "fit_transform"} and isinstance(node.func, ast.Attribute):
                    if not _is_pipeline_wrapped(node, parents):
                        recv_n = _full_attr_str(node.func.value)
                        recv_c = _call_name(node.func.value) if isinstance(node.func.value, ast.Call) else ""
                        if recv_n in local_prep or recv_c in _PY_PREPROC_TYPES:
                            has_prep_fit = True
        if has_prep_fit and not has_internal_split:
            helpers[fn.name] = getattr(fn, "lineno", 1)
    return helpers


def _audit_python_ast_lineage(
    sp: Path,
    text: str,
    lines: List[str],
    unit_counts_out: Dict[str, Set[int]],
) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    try:
        tree = ast.parse(text, filename=str(sp))
    except SyntaxError:
        return findings

    parents: Dict[int, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[id(child)] = parent

    leaky_py_helpers = _collect_leaky_py_helpers(tree, parents)
    has_landmark_verified = "# LANDMARK_SURVIVAL_VERIFIED:" in text
    has_leakage_checked = "# LEAKAGE_CHECKED:" in text

    # Track landmark duration variables or landmark time filtering in Python
    landmark_dur_cols: Set[str] = set()
    has_landmark_filter_py = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) or isinstance(node, ast.Assign):
            s_txt = ast.unparse(node) if hasattr(ast, "unparse") else ""
            if isinstance(node, ast.Assign) and "-" in s_txt and any(k in s_txt.lower() for k in ("landmark", "lm_", "tx_time", "onset", "post")):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        landmark_dur_cols.add(tgt.id)
                    elif isinstance(tgt, ast.Subscript) and isinstance(tgt.slice, ast.Constant) and isinstance(tgt.slice.value, str):
                        landmark_dur_cols.add(tgt.slice.value)
        if isinstance(node, ast.Compare):
            c_txt = ast.unparse(node) if hasattr(ast, "unparse") else ""
            if any(k in c_txt.lower() for k in ("landmark", "lm_time")) and any(isinstance(op, (ast.Gt, ast.GtE)) for op in node.ops):
                has_landmark_filter_py = True

    # 1. Extract literal unit counts (N)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            vname = node.targets[0].id
            if _UNIT_COUNT_VAR_RE.match(vname) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, int):
                if node.value.value > 0:
                    unit_counts_out.setdefault(sp.name, set()).add(int(node.value.value))
            elif _UNIT_LIST_VAR_RE.match(vname) and isinstance(node.value, (ast.List, ast.Tuple, ast.Set)):
                if len(node.value.elts) > 0:
                    unit_counts_out.setdefault(sp.name, set()).add(len(node.value.elts))

    # 2. Scope-ordered variable & dataflow checks
    scopes: List[ast.AST] = [tree] + [
        n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]

    seen_keys: Set[Tuple[str, int, str]] = set()

    def _emit(rule: str, severity: str, lineno: int, detail: str) -> None:
        key = (rule, lineno, sp.name)
        if key not in seen_keys:
            seen_keys.add(key)
            findings.append({"rule": rule, "severity": severity, "file": sp.name, "line": lineno, "detail": detail})

    has_coxph_fit = False
    cox_line = 0
    has_ph_check = ("check_assumptions" in text) or ("proportional_hazard_test" in text)

    for scope in scopes:
        body = getattr(scope, "body", [])
        cell_vars: Set[str] = set()
        agg_vars: Set[str] = set()
        preproc_vars: Set[str] = set()
        fit_on_var_lines: Dict[str, int] = {}
        helper_var_lines: Dict[str, Tuple[int, str]] = {}
        derived_from: Dict[str, str] = {}
        df_subset_cols: Dict[str, List[str]] = {}
        groupby_vars: Dict[str, str] = {}
        cv_loop_ranges: List[Tuple[int, int]] = []
        split_seen = False

        for n_sub in ast.walk(scope):
            if isinstance(n_sub, ast.For):
                it_dump = ast.dump(n_sub.iter).lower()
                if "attr='split'" in it_dump or any(cv.lower() in it_dump for cv in ("kfold", "stratifiedkfold", "groupkfold", "leaveone", "lopo", "loso")):
                    cv_loop_ranges.append((n_sub.lineno, getattr(n_sub, "end_lineno", n_sub.lineno)))

        # Seed function parameters whose names denote cell/spot/bin inputs
        if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for arg in list(scope.args.posonlyargs) + list(scope.args.args) + list(scope.args.kwonlyargs):
                if _CELL_VAR_RE.search(arg.arg):
                    cell_vars.add(arg.arg)

        def _walk_ordered(stmts: Sequence[ast.stmt]) -> None:
            nonlocal split_seen, has_coxph_fit, cox_line
            for st in stmts:
                # Skip nested def bodies inside module scope (they are audited as their own scopes)
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)) and st is not scope:
                    continue

                # Track assignments for variable provenance
                if isinstance(st, ast.Assign):
                    rhs_str = ast.unparse(st.value) if hasattr(ast, "unparse") else ""
                    rhs_names = _extract_names(st.value)
                    # Preprocessing object instantiation
                    if isinstance(st.value, ast.Call) and _call_name(st.value) in _PY_PREPROC_TYPES:
                        for tgt in st.targets:
                            if isinstance(tgt, ast.Name):
                                preproc_vars.add(tgt.id)
                    # Check unit-level aggregation vs cell-level origin
                    is_agg = bool(
                        re.search(r"\.groupby\s*\([^)]*(?:sample|patient|mouse|subject|donor|slide|case|cohort|unit)", rhs_str, re.IGNORECASE)
                        or "pseudobulk" in rhs_str.lower()
                    )
                    is_cell = (
                        bool(re.search(r"\badata\.(?:obs|X)\b|\b(?:cells_df|spots_df|bins_df|barcodes)\b", rhs_str))
                        or any(nm in cell_vars for nm in rhs_names)
                    ) and not is_agg

                    for tgt in st.targets:
                        if isinstance(tgt, ast.Name):
                            tname = tgt.id
                            if is_agg:
                                agg_vars.add(tname)
                                cell_vars.discard(tname)
                            elif is_cell or _CELL_VAR_RE.search(tname):
                                if tname not in agg_vars:
                                    cell_vars.add(tname)
                            # Propagate derived dataflow from scaler.fit_transform(X) or leaky helper(X)
                            if isinstance(st.value, ast.Call):
                                cname = _call_name(st.value)
                                if cname in {"fit_transform", "transform"} and isinstance(st.value.func, ast.Attribute):
                                    recv = _full_attr_str(st.value.func.value)
                                    recv_cls = _call_name(st.value.func.value) if isinstance(st.value.func.value, ast.Call) else ""
                                    if recv in preproc_vars or recv_cls in _PY_PREPROC_TYPES:
                                        if st.value.args and isinstance(st.value.args[0], ast.Name):
                                            src_nm = st.value.args[0].id
                                            derived_from[tname] = src_nm
                                elif cname in leaky_py_helpers and not has_leakage_checked:
                                    in_cv = any(s_l <= st.lineno <= e_l for s_l, e_l in cv_loop_ranges)
                                    arg0_txt = ast.unparse(st.value.args[0]).lower() if st.value.args and hasattr(ast, "unparse") else ""
                                    is_train_subset = split_seen and any(k in arg0_txt for k in ("train", "_tr", "trn", "fold"))
                                    if not in_cv and not is_train_subset:
                                        helper_var_lines[tname] = (st.lineno, cname)
                                        if st.value.args and isinstance(st.value.args[0], ast.Name):
                                            derived_from[tname] = st.value.args[0].id
                                elif cname == "groupby":
                                    g_cols = [
                                        a.value for a in st.value.args
                                        if isinstance(a, ast.Constant) and isinstance(a.value, str)
                                    ]
                                    if g_cols:
                                        groupby_vars[tname] = g_cols[0]
                            # Track df_sub = df[['time', 'status', 'on_tx_pred']]
                            if isinstance(st.value, ast.Subscript) and isinstance(st.value.slice, (ast.List, ast.Tuple)):
                                cols_sel = [
                                    e.value for e in st.value.slice.elts
                                    if isinstance(e, ast.Constant) and isinstance(e.value, str)
                                ]
                                if cols_sel:
                                    df_subset_cols[tname] = cols_sel

                # Check CV loop consuming pre-fitted helper output
                if isinstance(st, ast.For) and helper_var_lines and not has_leakage_checked:
                    s_l, e_l = st.lineno, getattr(st, "end_lineno", st.lineno)
                    if any(s_l == cs and e_l == ce for cs, ce in cv_loop_ranges):
                        for h_var, (h_ln, h_fn) in helper_var_lines.items():
                            if h_ln < s_l and h_var in _extract_names(st):
                                if not _ctx_has(lines, s_l, "# PRE_SPLIT_LEAKAGE_EXEMPT:"):
                                    _emit(
                                        "CROSS_FUNCTION_PRE_SPLIT_LEAKAGE",
                                        "CRITICAL",
                                        s_l,
                                        f"Output `{h_var}` from unsplit preprocessing helper `{h_fn}()` (line {h_ln}) enters CV/LOPO loop at line {s_l}.",
                                    )
                                    break

                # Walk Call expressions in this statement (in AST order)
                for node in ast.walk(st):
                    if not isinstance(node, ast.Call):
                        continue
                    cname = _call_name(node)
                    lineno = getattr(node, "lineno", getattr(st, "lineno", 1))

                    # CoxPHFitter.fit & KaplanMeierFitter.fit tracking + IMMORTAL_TIME_SURVIVAL_BIAS
                    if cname == "fit" and isinstance(node.func, ast.Attribute):
                        recv = _full_attr_str(node.func.value)
                        is_cox = ("Cox" in recv or "cph" in recv.lower() or "CoxPHFitter" in text) and ("CoxTimeVarying" not in recv and "CoxTimeVarying" not in text)
                        is_km = ("KaplanMeier" in recv or "kmf" in recv.lower() or "KaplanMeierFitter" in text)
                        if is_cox:
                            has_coxph_fit = True
                            cox_line = lineno
                        if (is_cox or is_km) and not has_landmark_verified and not _ctx_has(lines, lineno, "# LANDMARK_SURVIVAL_VERIFIED:"):
                            kw_map = {kw.arg: kw.value for kw in node.keywords if kw.arg}
                            has_counting_or_entry = any(k in kw_map for k in ("start_col", "stop_col", "entry", "entry_col"))
                            dur_node = kw_map.get("duration_col") or kw_map.get("durations") or (node.args[1] if is_cox and len(node.args) >= 2 else (node.args[0] if is_km and node.args else None))
                            dur_str = ast.unparse(dur_node) if dur_node is not None and hasattr(ast, "unparse") else ""
                            is_lm_dur = bool(
                                re.search(r"landmark|from_post|post_landmark|residual_time|-", dur_str, re.IGNORECASE)
                                or any(lc in dur_str for lc in landmark_dur_cols)
                                or (has_landmark_filter_py and any(k in dur_str.lower() for k in ("lm", "post")))
                            )
                            if not has_counting_or_entry and not is_lm_dur:
                                pred_hits: Set[str] = set()
                                # Check formula= kwarg, df[[...]], label=, or enclosing groupby
                                if "formula" in kw_map and isinstance(kw_map["formula"], ast.Constant) and isinstance(kw_map["formula"].value, str):
                                    for m_pb in _POST_BASELINE_PRED_RE.finditer(kw_map["formula"].value):
                                        pred_hits.add(m_pb.group(0))
                                if is_cox and node.args:
                                    df_arg = node.args[0]
                                    if isinstance(df_arg, ast.Name) and df_arg.id in df_subset_cols:
                                        for cn_sel in df_subset_cols[df_arg.id]:
                                            if _POST_BASELINE_PRED_RE.search(cn_sel):
                                                pred_hits.add(cn_sel)
                                    elif isinstance(df_arg, ast.Subscript) and isinstance(df_arg.slice, (ast.List, ast.Tuple)):
                                        for el in df_arg.slice.elts:
                                            if isinstance(el, ast.Constant) and isinstance(el.value, str) and _POST_BASELINE_PRED_RE.search(el.value):
                                                pred_hits.add(el.value)
                                if is_km:
                                    for k_arg in ("label",):
                                        if k_arg in kw_map and hasattr(ast, "unparse"):
                                            for m_pb in _POST_BASELINE_PRED_RE.finditer(ast.unparse(kw_map[k_arg])):
                                                pred_hits.add(m_pb.group(0))
                                    if dur_node is not None and hasattr(ast, "unparse"):
                                        for m_pb in _POST_BASELINE_PRED_RE.finditer(ast.unparse(dur_node)):
                                            if m_pb.group(0) not in dur_str.split("[")[0]:
                                                pred_hits.add(m_pb.group(0))
                                    # Enclosing groupby or df.loc[...] filter context
                                    for gvar, gcol in groupby_vars.items():
                                        if _POST_BASELINE_PRED_RE.search(gcol):
                                            pred_hits.add(gcol)
                                    # Also scan nearby lines for df[df['on_tx']...] / groupby('on_tx')
                                    ctx_slice = "\n".join(lines[max(0, lineno - 6) : lineno])
                                    for m_pb in _POST_BASELINE_PRED_RE.finditer(ctx_slice):
                                        pred_hits.add(m_pb.group(0))
                                if pred_hits:
                                    _emit(
                                        "IMMORTAL_TIME_SURVIVAL_BIAS",
                                        "CRITICAL",
                                        lineno,
                                        f"Survival model `fit()` uses post-baseline predictor(s) {sorted(pred_hits)} against single baseline duration without landmark/counting-process adjustment or `# LANDMARK_SURVIVAL_VERIFIED:`.",
                                    )

                    # Check pre-split preprocessing fit/fit_transform
                    if cname in {"fit", "fit_transform"} and isinstance(node.func, ast.Attribute):
                        if not _is_pipeline_wrapped(node, parents) and not split_seen:
                            recv_name = _full_attr_str(node.func.value)
                            recv_call = _call_name(node.func.value) if isinstance(node.func.value, ast.Call) else ""
                            if recv_name in preproc_vars or recv_call in _PY_PREPROC_TYPES:
                                for arg in node.args[:1]:
                                    if isinstance(arg, ast.Name):
                                        fit_on_var_lines.setdefault(arg.id, lineno)

                    # Check split call consuming pre-fitted variable (or its transformed alias / leaky helper)
                    if cname in _PY_SPLIT_FUNCS or (
                        cname == "split"
                        and isinstance(node.func, ast.Attribute)
                        and any(k in _full_attr_str(node.func.value).lower() for k in ("kf", "skf", "gkf", "cv", "kfold", "fold", "lopo", "loso", "leaveone"))
                    ):
                        split_seen = True
                        if not _ctx_has(lines, lineno, "# PRE_SPLIT_LEAKAGE_EXEMPT:") and not has_leakage_checked:
                            all_split_args = list(node.args) + [kw.value for kw in node.keywords]
                            for arg in all_split_args:
                                # Direct helper call inside split/CV: cross_val_score(clf, helper(X), y)
                                hit_cross_fn = False
                                for sub_call in ast.walk(arg):
                                    if isinstance(sub_call, ast.Call):
                                        sc_name = _call_name(sub_call)
                                        if sc_name in leaky_py_helpers:
                                            _emit(
                                                "CROSS_FUNCTION_PRE_SPLIT_LEAKAGE",
                                                "CRITICAL",
                                                lineno,
                                                f"Unsplit preprocessing helper `{sc_name}()` passed directly into `{cname}` at line {lineno}; move preprocessing inside CV Pipeline.",
                                            )
                                            hit_cross_fn = True
                                            break
                                if hit_cross_fn:
                                    break
                                for nm in _extract_names(arg):
                                    if nm in helper_var_lines:
                                        h_ln, h_fn = helper_var_lines[nm]
                                        _emit(
                                            "CROSS_FUNCTION_PRE_SPLIT_LEAKAGE",
                                            "CRITICAL",
                                            lineno,
                                            f"Output `{nm}` from unsplit preprocessing helper `{h_fn}()` (line {h_ln}) passed into `{cname}` at line {lineno}; fit transforms strictly inside CV folds.",
                                        )
                                        hit_cross_fn = True
                                        break
                                    origin = derived_from.get(nm, nm)
                                    if nm in fit_on_var_lines or origin in fit_on_var_lines:
                                        fit_ln = fit_on_var_lines.get(nm) or fit_on_var_lines.get(origin)
                                        _emit(
                                            "DATAFLOW_PRE_SPLIT_LEAKAGE",
                                            "CRITICAL",
                                            lineno,
                                            f"Preprocessing `.fit`/`.fit_transform` ran on `{origin}` at line {fit_ln} before split `{cname}` at line {lineno}; fit transforms strictly inside CV folds or Pipeline.",
                                        )
                                        break
                                if hit_cross_fn:
                                    break

                    # Check Python batch collinearity
                    if cname in _PY_BATCH_FUNCS and not _ctx_has(lines, lineno, "# NON_COLLINEAR_DESIGN_VERIFIED:"):
                        call_src = ast.unparse(node) if hasattr(ast, "unparse") else ""
                        for kw in node.keywords:
                            if kw.arg in {"key", "batch_key", "vars_use", "batch"}:
                                kw_src = ast.unparse(kw.value) if hasattr(ast, "unparse") else ""
                                if _COLLINEAR_VAR_RE.search(kw_src):
                                    _emit(
                                        "PY_COLLINEAR_BATCH_CORRECTION",
                                        "CRITICAL",
                                        lineno,
                                        f"Python batch integration `{cname}` passes `{kw.arg}={kw_src}` referencing Slide/Treatment/Arm without `# NON_COLLINEAR_DESIGN_VERIFIED:`.",
                                    )
                                    break
                        else:
                            if _COLLINEAR_VAR_RE.search(call_src):
                                _emit(
                                    "PY_COLLINEAR_BATCH_CORRECTION",
                                    "CRITICAL",
                                    lineno,
                                    f"Python batch integration `{cname}` references Slide/Treatment/Arm without `# NON_COLLINEAR_DESIGN_VERIFIED:`.",
                                )

                    # Check pseudoreplication: cell/spot/bin data passed directly into inferential tests
                    if cname in _PY_STAT_FUNCS and not _ctx_has(lines, lineno, "# DESCRIPTIVE_CELL_LEVEL_ONLY:"):
                        if "MixedLM" in text or "mixedlm" in text:
                            continue
                        all_arg_nodes = list(node.args) + [kw.value for kw in node.keywords]
                        hit_cell = False
                        for anode in all_arg_nodes:
                            astr = ast.unparse(anode) if hasattr(ast, "unparse") else _full_attr_str(anode)
                            if re.search(r"\badata\.(?:obs|X)\b|\b(?:cells_df|spots_df|bins_df|barcodes)\b", astr):
                                hit_cell = True
                                break
                            anames = _extract_names(anode)
                            if any(nm in cell_vars and nm not in agg_vars for nm in anames):
                                hit_cell = True
                                break
                        if hit_cell:
                            _emit(
                                "PSEUDOREPLICATION_UNIT_MISMATCH",
                                "CRITICAL",
                                lineno,
                                f"Inferential test `{cname}` consumes cell/spot/bin-level observations without unit-level aggregation (`groupby` sample/mouse/patient) or mixed-effects modeling.",
                            )

                # Recurse into control flow blocks
                for sub_attr in ("body", "orelse", "finalbody"):
                    sub = getattr(st, sub_attr, None)
                    if isinstance(sub, list):
                        _walk_ordered(sub)

        _walk_ordered(body)

    # 3. Silent sample exclusion checks on Python AST Compare / .isin()
    for node in ast.walk(tree):
        lineno = getattr(node, "lineno", 1)
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.NotEq):
            left_s = ast.unparse(node.left) if hasattr(ast, "unparse") else ""
            right_c = node.comparators[0]
            if re.search(r"\b(?:sample_id|mouse_id|patient_id|subject_id|donor_id|slide_id|orig\.ident)\b", left_s, re.IGNORECASE):
                if isinstance(right_c, ast.Constant) and isinstance(right_c.value, str):
                    tok = right_c.value.strip().lower()
                    if tok not in _BENIGN_EXCLUSION_TOKENS and not _ctx_has(lines, lineno, "# PREREGISTERED_QC_EXCLUSION:"):
                        _emit(
                            "SILENT_SAMPLE_EXCLUSION",
                            "HIGH",
                            lineno,
                            f"Script excludes sample `{right_c.value}` without `# PREREGISTERED_QC_EXCLUSION:` annotation.",
                        )
        elif isinstance(node, ast.Call) and _call_name(node) == "isin" and isinstance(node.func, ast.Attribute):
            recv_s = ast.unparse(node.func.value) if hasattr(ast, "unparse") else ""
            if re.search(r"\b(?:sample_id|mouse_id|patient_id|subject_id|donor_id|slide_id)\b", recv_s, re.IGNORECASE):
                par = parents.get(id(node))
                if isinstance(par, ast.UnaryOp) and isinstance(par.op, ast.Invert) and node.args and isinstance(node.args[0], (ast.List, ast.Tuple, ast.Set)):
                    vals = [
                        str(e.value)
                        for e in node.args[0].elts
                        if isinstance(e, ast.Constant) and isinstance(e.value, str) and e.value.strip().lower() not in _BENIGN_EXCLUSION_TOKENS
                    ]
                    if vals and not _ctx_has(lines, lineno, "# PREREGISTERED_QC_EXCLUSION:"):
                        _emit(
                            "SILENT_SAMPLE_EXCLUSION",
                            "HIGH",
                            lineno,
                            f"Script excludes named sample(s) {vals} via `~isin(...)` without `# PREREGISTERED_QC_EXCLUSION:`.",
                        )

    if has_coxph_fit and not has_ph_check and not _ctx_has(lines, cox_line, "# PH_ASSUMPTION_VERIFIED:"):
        _emit(
            "SURVIVAL_PH_ASSUMPTION_UNCHECKED",
            "MEDIUM",
            cox_line or 1,
            "CoxPHFitter.fit called without proportional hazards verification (`check_assumptions` / `proportional_hazard_test` or `# PH_ASSUMPTION_VERIFIED:`).",
        )

    return findings


_P10_SPECIALIST_PY_PKGS = {
    "rogue", "scgate", "crumblr", "cell2location", "rctd", "harmony", "harmonypy",
    "scvi", "tangram", "singler", "decoupler", "pyscenic", "commot", "infercnvpy",
    "copykat", "scevan", "cellcharter", "banksy", "spotsweeper", "bbknn", "scvelo",
    "palantir", "cellrank", "squidpy", "liana",
}
_P10_WEIGHT_VAR_RE = re.compile(
    r"^(?:w_mat|weights_mat|precision_weights|crumblr_weights|inv_var_weights|sample_weights|obs_weights|weight_matrix)$",
    re.IGNORECASE,
)
_P10_ANALYTICAL_CALLS = {
    "read_csv", "read_table", "read_h5ad", "read_parquet", "ttest_ind", "ttest_rel",
    "mannwhitneyu", "wilcoxon", "spearmanr", "pearsonr", "linregress", "kruskal",
    "OLS", "ols", "Logit", "MixedLM", "mixedlm", "run_ulm", "run_mlm", "run_wmean",
    "run_harmony", "harmony_integrate", "fit_transform", "CoxPHFitter", "KaplanMeierFitter",
}
_P10_BIO_TARGET_RE = re.compile(
    r"(?:gene|cytokine|feature|marker|pathway|signature|ligand|receptor|symbol|var_names|rownames|panel|protein|analyte|cell_?type|lineage)",
    re.IGNORECASE,
)
_P10_BIO_SYMBOL_PAT_RE = re.compile(
    r"^(?:M?CSF\d*|GMCSF|IL\d+[A-Z]?|IFNG?|TNFA?|TGFB\d*|CD\d+[A-Z]?|PDL?1|CTLA4|TIM3|LAG3|TIGIT|VEGF[A-D]?|EGF|FGF\d*|CCL\d+|CXCL\d+|CXCR\d+|CCR\d+|MYC|TP53|KRAS|EGFR|HER2|PTEN|FOXP3|SPP1|TREM2|GPNMB|ACTA2|COL1A1|ALB|AFP|EPCAM|HLA|MHC|FCGR\d*)(?:\|(?:M?CSF\d*|GMCSF|IL\d+[A-Z]?|IFNG?|TNFA?|TGFB\d*|CD\d+[A-Z]?|PDL?1|CTLA4|TIM3|LAG3|TIGIT|VEGF[A-D]?|EGF|FGF\d*|CCL\d+|CXCL\d+|CXCR\d+|CCR\d+|MYC|TP53|KRAS|EGFR|HER2|PTEN|FOXP3|SPP1|TREM2|GPNMB|ACTA2|COL1A1|ALB|AFP|EPCAM|HLA|MHC|FCGR\d*))*$"
)
_P10_MACRO_UNIT_RE = re.compile(
    r"(?:donor|patient|mouse|mice|subject|sample|biopsy|cohort|animal|slide|individual|lesion)",
    re.IGNORECASE,
)
_P11_CLINICAL_ANTONYM_RE = re.compile(
    r"(?:^|[|\s])(?:Tumor|Normal|Pre|Post|Responder|Non[-_ ]?Responder|Treated|Untreated|"
    r"Control|Case|Malignant|Benign|Primary|Metastatic|Positive|Negative)(?:$|[|\s-])",
    re.IGNORECASE,
)
_P11_SIMPLE_CLINICAL_PAT_RE = re.compile(r"^[A-Za-z0-9_|\s.-]{2,64}$")
_P11_NEG_PREFIX_EXCL_RE = re.compile(
    r"(?:~|!|\bnot\b)[^\n;]{0,90}(?:non[-_ ]?|un[-_ ]?|in[-_ ]?)",
    re.IGNORECASE,
)
_P11_ANNDATA_NORM_RE = re.compile(
    r"(?:\bnormalize_total\b|\bnormalize_per_cell\b|\bsc\.pp\.normalize\w*|\bnormalize_counts\b|"
    r"\blibrary_size_norm\b|\bpearson_residuals\b|\bsctransform\b|\blog1p\b|\bcpm\b|\bcp10k\b|"
    r"\btpm\b|\btot_?umi\b|\btotal_?counts\b|\blib_?size\b|\bn_?counts\b|\brow_?sums?\b)",
    re.IGNORECASE,
)
_P11_MICRON_UNIT_RE = re.compile(
    r"(?:\b(?:um|µm|μm|um2|µm2|microns?|rad_um|radius_um|dist_um|margin_radius_um|"
    r"r(?:25|50|75|100|150|200|250|300|500))\b|"
    r"(?:_|(?<=\d))(?:um|µm|μm|um2|µm2|microns?)\b|"
    r"\br(?:25|50|75|100|150|200|250|300|500)_)",
    re.IGNORECASE,
)
_P11_PX_TO_UM_RE = re.compile(
    r"(?:um_per_px|microns?_per_pixel|px_to_um|pixel_size|spot_diameter_fullres|"
    r"scale_factor|\bmpp\b|resolution_um|px_size|um_per_pixel|micron_per_px|"
    r"px2um|pixel_to_micron|physical_size)",
    re.IGNORECASE,
)
_P11_MICRON_COL_RE = re.compile(
    r"['\"](?:[xy]_?um|[xy]_?microns?|centroid_?[xy]?_?um|coord_?[xy]?_?um|[xy]_?location_?um|[xy]_?phys(?:ical)?)['\"]",
    re.IGNORECASE,
)


def _strip_py_comments(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))


def scan_python_p10_anti_cosplay(path: Path, text: str) -> List[Dict[str, Any]]:
    """Run P10 zero-tolerance anti-cosplay and deep statistical logic forensics on a Python script."""
    findings: List[Dict[str, Any]] = []
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError:
        return findings

    lines = text.splitlines()
    code_only = _strip_py_comments(text)
    file_lbl = str(path)
    seen: Set[Tuple[str, int]] = set()

    def _emit(rule: str, severity: str, lineno: int, detail: str) -> None:
        key = (rule, lineno)
        if key not in seen:
            seen.add(key)
            findings.append(
                {
                    "file": file_lbl,
                    "line": lineno,
                    "rule": rule,
                    "severity": severity,
                    "detail": detail,
                }
            )

    parents: Dict[int, ast.AST] = {}
    for par in ast.walk(tree):
        for ch in ast.iter_child_nodes(par):
            parents[id(ch)] = par

    # Pre-collect all loaded variable names in the module
    loaded_names: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            loaded_names.add(node.id)

    # 1. SILENT_EXCEPTION_SWALLOW
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        try_calls = {_call_name(n) for n in ast.walk(ast.Module(body=node.body, type_ignores=[])) if isinstance(n, ast.Call)}
        has_analytical_try = bool(try_calls & _P10_ANALYTICAL_CALLS)
        for handler in node.handlers:
            if not handler.body:
                continue
            is_silent_body = all(
                isinstance(st, (ast.Pass, ast.Continue))
                or (isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant) and st.value.value is Ellipsis)
                for st in handler.body
            )
            if not is_silent_body:
                continue
            h_line = getattr(handler, "lineno", getattr(node, "lineno", 1))
            if _ctx_has(lines, h_line, "# EXPECTED_FALLBACK_LOGGED:") or _ctx_has(lines, h_line, "# CLI_CLEANUP_OK:"):
                continue
            is_broad = handler.type is None
            if isinstance(handler.type, ast.Name) and handler.type.id in {"Exception", "BaseException"}:
                is_broad = True
            elif isinstance(handler.type, ast.Tuple):
                for el in handler.type.elts:
                    if isinstance(el, ast.Name) and el.id in {"Exception", "BaseException"}:
                        is_broad = True
            if is_broad or has_analytical_try:
                _emit(
                    "SILENT_EXCEPTION_SWALLOW",
                    "CRITICAL",
                    h_line,
                    "Exception handler silently swallows failures (pass/continue/...) without logging or # EXPECTED_FALLBACK_LOGGED:",
                )

    # 2. DEAD_METHOD_OR_WEIGHT_COSPLAY (unused specialist imports + unused weight matrices)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0].lower()
                bound_name = alias.asname or alias.name.split(".")[0]
                if root_mod in _P10_SPECIALIST_PY_PKGS and bound_name not in loaded_names:
                    _emit(
                        "DEAD_METHOD_OR_WEIGHT_COSPLAY",
                        "CRITICAL",
                        getattr(node, "lineno", 1),
                        f"Specialist library '{alias.name}' imported as '{bound_name}' but never referenced downstream",
                    )
        elif isinstance(node, ast.ImportFrom) and node.module:
            root_mod = node.module.split(".")[0].lower()
            if root_mod in _P10_SPECIALIST_PY_PKGS:
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    bound_name = alias.asname or alias.name
                    if bound_name not in loaded_names:
                        _emit(
                            "DEAD_METHOD_OR_WEIGHT_COSPLAY",
                            "CRITICAL",
                            getattr(node, "lineno", 1),
                            f"Specialist symbol '{node.module}.{alias.name}' imported as '{bound_name}' but never referenced downstream",
                        )
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and _P10_WEIGHT_VAR_RE.match(tgt.id) and tgt.id not in loaded_names:
                    _emit(
                        "DEAD_METHOD_OR_WEIGHT_COSPLAY",
                        "CRITICAL",
                        getattr(node, "lineno", 1),
                        f"Precision/sample weight matrix '{tgt.id}' assigned but never used downstream",
                    )
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            if _P10_WEIGHT_VAR_RE.match(node.target.id) and node.target.id not in loaded_names:
                _emit(
                    "DEAD_METHOD_OR_WEIGHT_COSPLAY",
                    "CRITICAL",
                    getattr(node, "lineno", 1),
                    f"Precision/sample weight matrix '{node.target.id}' assigned but never used downstream",
                )

    # 3. SILENT_UNCORRECTED_FALLBACK (batch-corrected -> pca, or paired -> unpaired)
    if "# UNCORRECTED_FALLBACK_DISCLOSED:" not in text:
        corr_rx = re.compile(r"\b(?:x_harmony|harmony|x_scvi|scvi|integrated|mnn|liger|scanorama|bbknn)\b", re.IGNORECASE)
        pca_rx = re.compile(r"['\"](?:x_pca|pca|raw_pca|uncorrected_pca)['\"]", re.IGNORECASE)
        paired_rx = re.compile(r"(?:\bwilcoxon\s*\(|\bttest_rel\s*\(|paired\s*=\s*True\b)")
        unpaired_rx = re.compile(r"(?:\bmannwhitneyu\s*\(|\bttest_ind\s*\(|\branksums\s*\(|paired\s*=\s*False\b)")

        for node in ast.walk(tree):
            if isinstance(node, ast.IfExp) and hasattr(ast, "unparse"):
                b_txt = ast.unparse(node.body)
                o_txt = ast.unparse(node.orelse)
                if (corr_rx.search(b_txt) and pca_rx.search(o_txt)) or (corr_rx.search(o_txt) and pca_rx.search(b_txt)):
                    _emit(
                        "SILENT_UNCORRECTED_FALLBACK",
                        "CRITICAL",
                        getattr(node, "lineno", 1),
                        "Conditional expression silently falls back from batch-corrected embedding to uncorrected PCA without # UNCORRECTED_FALLBACK_DISCLOSED:",
                    )
                elif (paired_rx.search(b_txt) and unpaired_rx.search(o_txt)) or (paired_rx.search(o_txt) and unpaired_rx.search(b_txt)):
                    _emit(
                        "SILENT_UNCORRECTED_FALLBACK",
                        "CRITICAL",
                        getattr(node, "lineno", 1),
                        "Conditional expression silently degrades paired statistical test to unpaired without # UNCORRECTED_FALLBACK_DISCLOSED:",
                    )
            elif isinstance(node, ast.If) and node.orelse and hasattr(ast, "unparse"):
                b_txt = "\n".join(ast.unparse(s) for s in node.body)
                o_txt = "\n".join(ast.unparse(s) for s in node.orelse)
                if corr_rx.search(b_txt) and pca_rx.search(o_txt):
                    _emit(
                        "SILENT_UNCORRECTED_FALLBACK",
                        "CRITICAL",
                        getattr(node, "lineno", 1),
                        "If/else branch silently falls back from batch-corrected embedding to uncorrected PCA without # UNCORRECTED_FALLBACK_DISCLOSED:",
                    )
                elif paired_rx.search(b_txt) and unpaired_rx.search(o_txt):
                    _emit(
                        "SILENT_UNCORRECTED_FALLBACK",
                        "CRITICAL",
                        getattr(node, "lineno", 1),
                        "If/else branch silently degrades paired statistical test to unpaired without # UNCORRECTED_FALLBACK_DISCLOSED:",
                    )
            elif isinstance(node, ast.Try) and node.handlers and hasattr(ast, "unparse"):
                b_txt = "\n".join(ast.unparse(s) for s in node.body)
                h_txt = "\n".join(ast.unparse(s) for h in node.handlers for s in h.body)
                if corr_rx.search(b_txt) and pca_rx.search(h_txt):
                    _emit(
                        "SILENT_UNCORRECTED_FALLBACK",
                        "CRITICAL",
                        getattr(node, "lineno", 1),
                        "Try/except silently falls back from batch-corrected embedding to uncorrected PCA without # UNCORRECTED_FALLBACK_DISCLOSED:",
                    )
                elif paired_rx.search(b_txt) and unpaired_rx.search(h_txt):
                    _emit(
                        "SILENT_UNCORRECTED_FALLBACK",
                        "CRITICAL",
                        getattr(node, "lineno", 1),
                        "Try/except silently degrades paired statistical test to unpaired without # UNCORRECTED_FALLBACK_DISCLOSED:",
                    )
            elif isinstance(node, ast.Call) and _call_name(node) == "get" and len(node.args) >= 2 and hasattr(ast, "unparse"):
                a0 = ast.unparse(node.args[0])
                a1 = ast.unparse(node.args[1])
                if corr_rx.search(a0) and pca_rx.search(a1):
                    _emit(
                        "SILENT_UNCORRECTED_FALLBACK",
                        "CRITICAL",
                        getattr(node, "lineno", 1),
                        ".get() silently falls back from batch-corrected embedding to uncorrected PCA without # UNCORRECTED_FALLBACK_DISCLOSED:",
                    )

    # 4. FUZZY_ENTITY_REGEX_MATCH (P10 bio symbols + P11 clinical antonyms)
    if "# EXACT_ENTITY_MATCH_VERIFIED:" not in text and "# REGEX_ANCHORED_OK:" not in text:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            cn = _call_name(node)
            pat_str: Optional[str] = None
            target_str = ""
            is_regex_false = False
            if cn in {"contains", "match"} and isinstance(node.func, ast.Attribute):
                recv_full = _full_attr_str(node.func.value)
                if recv_full.endswith(".str") or recv_full == "str":
                    pat_node: Optional[ast.AST] = node.args[0] if node.args else None
                    if pat_node is None:
                        for kw in node.keywords:
                            if kw.arg in {"pat", "pattern"}:
                                pat_node = kw.value
                                break
                    for kw in node.keywords:
                        if kw.arg == "regex" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                            is_regex_false = True
                    if isinstance(pat_node, ast.Constant) and isinstance(pat_node.value, str):
                        pat_str = pat_node.value
                        target_str = ast.unparse(node.func.value) if hasattr(ast, "unparse") else recv_full
            elif cn in {"search", "match", "findall"} and isinstance(node.func, ast.Attribute) and _full_attr_str(node.func.value) == "re":
                pat_node = node.args[0] if node.args else None
                tgt_node: Optional[ast.AST] = node.args[1] if len(node.args) >= 2 else None
                for kw in node.keywords:
                    if kw.arg == "pattern" and pat_node is None:
                        pat_node = kw.value
                    elif kw.arg == "string" and tgt_node is None:
                        tgt_node = kw.value
                if isinstance(pat_node, ast.Constant) and isinstance(pat_node.value, str) and tgt_node is not None:
                    pat_str = pat_node.value
                    target_str = ast.unparse(tgt_node) if hasattr(ast, "unparse") else ""
            if not pat_str:
                continue
            has_anchor = any(anc in pat_str for anc in ("^", "$", "\\b", "\\A", "\\Z", "(?<!", "(?!"))
            if has_anchor:
                continue
            if is_regex_false and not (_P11_SIMPLE_CLINICAL_PAT_RE.match(pat_str) and _P11_CLINICAL_ANTONYM_RE.search(pat_str)):
                continue
            is_bio_sym = bool(_P10_BIO_SYMBOL_PAT_RE.match(pat_str))
            is_short_bio_tgt = bool(_P10_BIO_TARGET_RE.search(target_str)) and bool(re.fullmatch(r"[A-Za-z0-9_|.-]{2,40}", pat_str))
            is_clinical_antonym = False
            if _P11_SIMPLE_CLINICAL_PAT_RE.match(pat_str) and _P11_CLINICAL_ANTONYM_RE.search(pat_str):
                ln_no = getattr(node, "lineno", 1)
                stmt_cur: Optional[ast.AST] = node
                for _ in range(12):
                    par = parents.get(id(stmt_cur)) if stmt_cur is not None else None
                    if par is None:
                        break
                    stmt_cur = par
                    if isinstance(par, ast.stmt):
                        break
                stmt_src = (
                    ast.unparse(stmt_cur)
                    if (stmt_cur is not None and hasattr(ast, "unparse"))
                    else (lines[ln_no - 1] if 1 <= ln_no <= len(lines) else "")
                )
                if not _P11_NEG_PREFIX_EXCL_RE.search(stmt_src):
                    is_clinical_antonym = True
            if is_bio_sym or is_short_bio_tgt or is_clinical_antonym:
                reason = (
                    f"Unanchored clinical antonym substring search '{pat_str}' risks antonym collisions (e.g., Non-Tumor / Non-Responder / Untreated); anchor with ^/$ or \\b, explicitly exclude Non-/Un-/In-, or use exact ==/isin()"
                    if is_clinical_antonym and not (is_bio_sym or is_short_bio_tgt)
                    else f"Unanchored substring regex '{pat_str}' on biological symbols risks false entity collisions (e.g. GMCSF); anchor with ^/$ or \\b, or use exact ==/isin()"
                )
                _emit(
                    "FUZZY_ENTITY_REGEX_MATCH",
                    "CRITICAL",
                    getattr(node, "lineno", 1),
                    reason,
                )

    # 5. INVALID_STOUFFER_ON_FISHER_Z
    if "# PRECISION_WEIGHTED_META_VERIFIED:" not in text:
        fz_vars: Set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and hasattr(ast, "unparse"):
                rhs_s = ast.unparse(node.value)
                if re.search(r"\b(?:arctanh|atanh|fisherz|fisher_z)\b", rhs_s, re.IGNORECASE):
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name):
                            fz_vars.add(tgt.id)
        has_prec_wt = bool(
            re.search(
                r"(?:(?:\bn(?:_[a-z0-9_]+|s)?|\)|\]|\bsize|\bcount)\s*-\s*3(?:\.0)?\b|\bse_z\b|\bvar_z\b|\btau2\b|\binv_var\b|\bivw\b|\bdersimonian\b|\bweights?\b\s*\*)",
                code_only,
                re.IGNORECASE,
            )
        )
        if not has_prec_wt:
            for node in ast.walk(tree):
                if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Mult)) and hasattr(ast, "unparse"):
                    left_s = ast.unparse(node.left)
                    right_s = ast.unparse(node.right)
                    has_sqrt_r = bool(re.search(r"\bsqrt\s*\(", right_s))
                    has_fz_in_left = bool(
                        re.search(r"\b(?:arctanh|atanh|fisherz|fisher_z)\b", left_s, re.IGNORECASE)
                        or any(re.search(rf"\b{re.escape(v)}\b", left_s) for v in fz_vars)
                    )
                    if isinstance(node.op, ast.Div) and has_sqrt_r and has_fz_in_left and re.search(r"\b(?:sum|fsum)\s*\(", left_s):
                        _emit(
                            "INVALID_STOUFFER_ON_FISHER_Z",
                            "CRITICAL",
                            getattr(node, "lineno", 1),
                            "Unweighted Stouffer combination of Fisher-z values (sum/sqrt(K)) ignores sample-size variance 1/(n-3)",
                        )
                    elif isinstance(node.op, ast.Mult) and has_sqrt_r and has_fz_in_left and re.search(r"\bmean\s*\(", left_s):
                        _emit(
                            "INVALID_STOUFFER_ON_FISHER_Z",
                            "CRITICAL",
                            getattr(node, "lineno", 1),
                            "Unweighted Fisher-z mean*sqrt(K) combination ignores sample-size variance 1/(n-3)",
                        )

    # 6. UNALIGNED_SHARD_PCA_CONCAT
    if "# UNIFIED_EMBEDDING_RECOMPUTED:" not in text:
        concat_calls: List[Tuple[int, bool]] = []
        pca_lines: List[int] = []
        downstream_embed_lines: List[int] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            cn = _call_name(node)
            ln = getattr(node, "lineno", 1)
            recv = _full_attr_str(node.func.value) if isinstance(node.func, ast.Attribute) else ""
            if (cn == "concat" and recv in {"ad", "anndata"}) or cn == "concatenate":
                is_outer = any(
                    kw.arg == "join" and isinstance(kw.value, ast.Constant) and str(kw.value.value).lower() == "outer"
                    for kw in node.keywords
                )
                concat_calls.append((ln, is_outer))
            elif cn in {"pca", "run_pca", "PCA"}:
                pca_lines.append(ln)
            elif cn in {"neighbors", "umap", "leiden", "louvain", "velocity", "velocity_graph", "diffmap", "paga"}:
                downstream_embed_lines.append(ln)
        if concat_calls:
            first_concat_ln, any_outer = min(concat_calls, key=lambda x: x[0])[0], any(x[1] for x in concat_calls)
            has_post_pca = any(pl > first_concat_ln for pl in pca_lines)
            has_shard_or_pca_ctx = bool(re.search(r"['\"](?:X_pca|Ms|Mu)['\"]|\bshard", code_only)) or any(
                dl > first_concat_ln for dl in downstream_embed_lines
            )
            if not has_post_pca and (any_outer or has_shard_or_pca_ctx):
                _emit(
                    "UNALIGNED_SHARD_PCA_CONCAT",
                    "CRITICAL",
                    first_concat_ln,
                    "AnnData concatenation (join='outer' or shard X_pca/Ms/Mu) without recomputing unified PCA afterward",
                )

    # 7. COMMENT_VS_CODE_UNIT_MISMATCH
    unit_m = re.search(r"#\s*UNIT_OF_INFERENCE:\s*([^\n]+)", text)
    declares_macro_unit = bool(unit_m and _P10_MACRO_UNIT_RE.search(unit_m.group(1)))
    if declares_macro_unit and "# DESCRIPTIVE_CELL_LEVEL_ONLY:" not in text and "# DESCRIPTIVE_ONLY:" not in text and "# PSEUDOBULK_AGGREGATED:" not in text:
        has_agg_or_me = bool(
            re.search(r"\.groupby\s*\([^)]*(?:donor|patient|mouse|subject|sample|biopsy|cohort|slide)|\bpseudobulk\b|\bMixedLM\b|\bmixedlm\b", code_only, re.IGNORECASE)
        )
        has_cell_arr_ctx = bool(re.search(r"\b(?:adata\.(?:obs|X|n_obs)|cells_df|spots_df|bins_df|barcodes|cell_scores|spot_scores)\b", code_only))
        if not has_agg_or_me and has_cell_arr_ctx:
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and hasattr(ast, "unparse"):
                    rhs_s = ast.unparse(node.value)
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name) and tgt.id.lower() in {"dof", "df", "df_resid", "deg_freedom"}:
                            if re.search(r"(?:len\s*\(|\.shape\[0\]|n_obs|n_cells|n_spots)\s*[^,\n]*-\s*\d+", rhs_s):
                                _emit(
                                    "COMMENT_VS_CODE_UNIT_MISMATCH",
                                    "CRITICAL",
                                    getattr(node, "lineno", 1),
                                    f"Declares macro '# UNIT_OF_INFERENCE: {unit_m.group(1).strip()}' yet computes '{tgt.id} = {rhs_s}' on cell/spot-level array",
                                )
                elif isinstance(node, ast.Call) and _call_name(node) in {
                    "ttest_ind", "ttest_rel", "spearmanr", "pearsonr", "mannwhitneyu", "wilcoxon", "kruskal", "OLS", "ols", "linregress",
                }:
                    c_src = ast.unparse(node) if hasattr(ast, "unparse") else ""
                    if re.search(r"\b(?:adata\.(?:obs|X)|cells_df|spots_df|bins_df|cell_scores|spot_scores)\b", c_src):
                        _emit(
                            "COMMENT_VS_CODE_UNIT_MISMATCH",
                            "CRITICAL",
                            getattr(node, "lineno", 1),
                            f"Declares macro '# UNIT_OF_INFERENCE: {unit_m.group(1).strip()}' yet runs '{_call_name(node)}()' directly on cell/spot-level array without unit aggregation",
                        )

    # 8. CONTRAST_DESIGN_MATRIX_ALIAS
    if "# CONTRAST_LINEAR_COMBO_VERIFIED:" not in text:
        has_marg_py = bool(re.search(r"\b(?:emmeans|t_test|f_test|wald_test|lincomb|margins|make_contrasts|contrast_matrix)\b", code_only))
        has_complex_fml = bool(
            re.search(
                r"~[^\n'\"]*(?:is_?post|post\b|treatment|treated|\barm\b)[^\n'\"]*(?:post_?log_?days|post_?days|post_?time|time_?post|days_?post|post_?r\b|post_?nr\b|post_?responder|:\s*[A-Za-z]|\*\s*[A-Za-z])",
                code_only,
                re.IGNORECASE,
            )
        )
        has_overall_lbl = bool(
            re.search(r"(?:paired_post_vs_pre|overall_post_vs_pre|overall_effect|marginal_effect|post_vs_pre)", code_only, re.IGNORECASE)
        )
        if has_complex_fml and has_overall_lbl and not has_marg_py:
            for ln_no, raw_ln in enumerate(lines, start=1):
                if raw_ln.lstrip().startswith("#"):
                    continue
                if re.search(r"(?:params|pvalues|coefs?|bse|tvalues)\s*\[\s*['\"](?:is_?post|post|treatment|treated)['\"]\s*\]|coef\s*=\s*['\"](?:is_?post|post|treatment|treated)['\"]", raw_ln, re.IGNORECASE):
                    _emit(
                        "CONTRAST_DESIGN_MATRIX_ALIAS",
                        "CRITICAL",
                        ln_no,
                        "Extracts single main-effect coefficient from interaction/time-offset model as an overall paired contrast without marginalization/linear-combination",
                    )
                    break

    # 9. GENE_LEVEL_ULM_PSEUDOREPLICATION
    if "# PATIENT_LEVEL_ACTIVITY_TESTED:" not in text:
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _call_name(node) in {"run_ulm", "run_mlm", "run_wmean", "decouple"}:
                c_src = ast.unparse(node) if hasattr(ast, "unparse") else ""
                if re.search(r"\b(?:logfc|log2fc|lfc|t_stat|tstat|wald|contrast|deg_df|de_res|de_df|diff_expr|stat_df|stat_vec)\b", c_src, re.IGNORECASE):
                    if re.search(r"\b(?:pvals?|p_val|padj|fdr|p_value)\b", code_only, re.IGNORECASE):
                        _emit(
                            "GENE_LEVEL_ULM_PSEUDOREPLICATION",
                            "CRITICAL",
                            getattr(node, "lineno", 1),
                            f"'{_call_name(node)}()' invoked on DE contrast vector; gene-level p-values are pseudoreplicated without patient-level pseudobulk activity testing",
                        )

    # 10. DOUBLE_CENSORED_ZERO_DELTA_OLS
    if "# DOUBLE_ZERO_CENSORING_HANDLED:" not in text:
        has_zero_guard = bool(
            re.search(r"(?:==\s*0|>\s*0|!=\s*0|\bnonzero\b|\bnon_zero\b|\btobit\b|\bcensored\b|\bhurdle\b|\bzero_inflated\b|\bboth_zero\b|\bdouble_zero\b)", code_only, re.IGNORECASE)
        )
        has_abund_ctx = bool(
            re.search(r"(?:count|abund|expr|freq|clonotype|fraction|proportion|prop_|_prop|umi|reads|cpm|tpm|density|tcr|bcr)", code_only, re.IGNORECASE)
        )
        if not has_zero_guard and has_abund_ctx:
            delta_vars: Set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.BinOp) and isinstance(node.value.op, ast.Sub) and hasattr(ast, "unparse"):
                    rhs_s = ast.unparse(node.value)
                    if re.search(r"(?:post|on_?tx|t1|followup)", rhs_s, re.IGNORECASE) and re.search(r"(?:pre|baseline|t0)", rhs_s, re.IGNORECASE):
                        for tgt in node.targets:
                            if isinstance(tgt, ast.Name):
                                delta_vars.add(tgt.id)
                            elif isinstance(tgt, ast.Subscript) and isinstance(tgt.slice, ast.Constant) and isinstance(tgt.slice.value, str):
                                delta_vars.add(tgt.slice.value)
            if delta_vars:
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and _call_name(node) in {"OLS", "ols", "linregress", "spearmanr", "pearsonr", "GLM", "glm"}:
                        c_src = ast.unparse(node) if hasattr(ast, "unparse") else ""
                        if any(re.search(rf"\b{re.escape(dv)}\b", c_src) for dv in delta_vars):
                            _emit(
                                "DOUBLE_CENSORED_ZERO_DELTA_OLS",
                                "CRITICAL",
                                getattr(node, "lineno", 1),
                                f"Paired abundance/count delta {sorted(delta_vars)} fed directly into '{_call_name(node)}()' without handling double-left-censored (0 - 0 = 0) ties",
                            )

    # 11. POST_HOC_SAP_SUBGROUP_RESCUE (AST-driven so regex definitions never self-trigger)
    if "# EXPLORATORY_SUBGROUP_ONLY_NO_UPGRADE:" not in text:
        _rescue_ident_re = re.compile(
            r"^(?:any_ind_att|any_subgroup_sig|subgroup_rescue|rescue_confirmed|any_cohort_sig|any_stratum_sig|rescue_flag)$",
            re.IGNORECASE,
        )
        _upgraded_verdicts = {"CONFIRMED", "SUPPORTED", "PARTIALLY_SUPPORTED", "PASS", "VALIDATED", "CONFIRMED_ROBUST"}
        _refuted_verdicts = {"REFUTED", "OPPOSITE", "FAILED", "NULL", "PRIMARY_REFUTED"}
        flagged_rescue = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and _rescue_ident_re.match(node.id):
                _emit(
                    "POST_HOC_SAP_SUBGROUP_RESCUE",
                    "CRITICAL",
                    getattr(node, "lineno", 1),
                    f"Post-hoc subgroup rescue identifier '{node.id}' detected; subgroup significance cannot upgrade a refuted primary SAP verdict",
                )
                flagged_rescue = True
                break
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and _rescue_ident_re.match(node.value.strip()):
                _emit(
                    "POST_HOC_SAP_SUBGROUP_RESCUE",
                    "CRITICAL",
                    getattr(node, "lineno", 1),
                    f"Post-hoc subgroup rescue key '{node.value}' detected; subgroup significance cannot upgrade a refuted primary SAP verdict",
                )
                flagged_rescue = True
                break
        if not flagged_rescue:
            all_str_lits = {
                n.value.strip().upper()
                for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
            }
            if (all_str_lits & _refuted_verdicts) and (all_str_lits & _upgraded_verdicts):
                for node in ast.walk(tree):
                    if isinstance(node, (ast.If, ast.IfExp)) and hasattr(ast, "unparse"):
                        cond_s = ast.unparse(node.test)
                        body_nodes = node.body if isinstance(node.body, list) else [node.body]
                        body_strs = {
                            n.value.strip().upper()
                            for bn in body_nodes
                            for n in ast.walk(bn)
                            if isinstance(n, ast.Constant) and isinstance(n.value, str)
                        }
                        if (body_strs & _upgraded_verdicts) and re.search(
                            r"\b(?:subgroup|indication|stratum|any_cohort|rescue|any_ind|secondary)\b",
                            cond_s,
                            re.IGNORECASE,
                        ):
                            _emit(
                                "POST_HOC_SAP_SUBGROUP_RESCUE",
                                "CRITICAL",
                                getattr(node, "lineno", 1),
                                "Branch upgrades a primary REFUTED/OPPOSITE/FAILED verdict to CONFIRMED/SUPPORTED/PASS via subgroup rescue logic",
                            )
                            break

    # 12. NON_DETERMINISTIC_PYTHON_HASH
    if "# NON_CRYPTO_HASH_OK:" not in text:
        hash_ctx_re = re.compile(
            r"(?:jitter|seed|random|rng|default_rng|RandomState|offset|coord|pos|x_jit|y_jit|%)",
            re.IGNORECASE,
        )
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "hash":
                # Inspect ancestors up to statement level for jitter/seed/random/modulo context
                cur: Optional[ast.AST] = node
                stmt_anc: Optional[ast.AST] = None
                for _ in range(8):
                    par = parents.get(id(cur)) if cur is not None else None
                    if par is None:
                        break
                    stmt_anc = par
                    if isinstance(par, ast.stmt):
                        break
                    cur = par
                ctx_src = ast.unparse(stmt_anc) if (stmt_anc is not None and hasattr(ast, "unparse")) else ""
                if hash_ctx_re.search(ctx_src):
                    _emit(
                        "NON_DETERMINISTIC_PYTHON_HASH",
                        "HIGH",
                        getattr(node, "lineno", 1),
                        "Built-in hash() is PYTHONHASHSEED-salted across runs; use deterministic hashlib (e.g., sha256) for seeds/jitter/offsets",
                    )

    return findings


def _root_ident(node: ast.AST) -> str:
    cur = node
    while True:
        if isinstance(cur, ast.Name):
            return cur.id
        if isinstance(cur, ast.Attribute):
            cur = cur.value
        elif isinstance(cur, ast.Subscript):
            cur = cur.value
        elif isinstance(cur, ast.Call):
            if isinstance(cur.func, ast.Attribute):
                cur = cur.func.value
            elif cur.args:
                cur = cur.args[0]
            else:
                return ""
        else:
            return ""


def _read_h5ad_assigned_var(stmt: ast.stmt) -> Optional[str]:
    """Return assigned variable name if stmt directly assigns a read_h5ad(...) call."""
    cand_stmts: List[ast.stmt] = [stmt]
    if isinstance(stmt, (ast.With, ast.AsyncWith, ast.Try)):
        cand_stmts.extend(stmt.body)
    for st in cand_stmts:
        if isinstance(st, ast.Assign):
            has_h5 = any(isinstance(n, ast.Call) and _call_name(n) == "read_h5ad" for n in ast.walk(st.value))
            if has_h5:
                for tgt in st.targets:
                    if isinstance(tgt, ast.Name):
                        return tgt.id
        elif isinstance(st, ast.AnnAssign) and st.value is not None and isinstance(st.target, ast.Name):
            has_h5 = any(isinstance(n, ast.Call) and _call_name(n) == "read_h5ad" for n in ast.walk(st.value))
            if has_h5:
                return st.target.id
    return None


def _block_has_anndata_norm(block_stmts: Sequence[ast.stmt]) -> bool:
    """Check whether block_stmts performs explicit library-size/log normalization."""
    block_code = "\n".join(ast.unparse(s) for s in block_stmts) if hasattr(ast, "unparse") else ""
    if not block_code:
        return False
    # Direct scanpy/anndata normalization or explicit CPM/CP10k/log1p call
    if re.search(
        r"\b(?:normalize_total|normalize_per_cell|normalize_counts|library_size_norm|"
        r"pearson_residuals|sctransform|log1p|cpm|cp10k)\b",
        block_code,
        re.IGNORECASE,
    ):
        return True
    # log2 / log combined with library-size / UMI / row-sum division
    has_log = bool(re.search(r"\b(?:log2|log10|log1p|np\.log)\s*\(", block_code))
    has_div = "/" in block_code
    has_lib_denom = bool(
        re.search(
            r"(?:\btot_?umi\b|\btotal_?counts\b|\blib_?size\b|\bn_?counts\b|\brow_?sums?\b|"
            r"\.sum\s*\(\s*axis\s*=\s*1|\b1e[46]\b|\b10000(?:00)?\b)",
            block_code,
            re.IGNORECASE,
        )
    )
    if (has_log and has_div and has_lib_denom) or (has_div and has_lib_denom and re.search(r"\*\s*(?:1e[46]|10000(?:00)?)", block_code)):
        return True
    return False


def _expr_has_non_unity_float_mult(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.BinOp) and isinstance(sub.op, (ast.Mult, ast.Div)):
            for side in (sub.left, sub.right):
                if isinstance(side, ast.Constant) and isinstance(side.value, float):
                    if 0.005 <= abs(side.value) <= 50.0 and abs(abs(side.value) - 1.0) > 1e-6:
                        return True
        elif isinstance(sub, ast.AugAssign) and isinstance(sub.op, (ast.Mult, ast.Div)):
            if isinstance(sub.value, ast.Constant) and isinstance(sub.value.value, float):
                if 0.005 <= abs(sub.value.value) <= 50.0 and abs(abs(sub.value.value) - 1.0) > 1e-6:
                    return True
    return False


def _expr_is_px_to_um_scaled(expr_node: ast.AST, stmt_src: str) -> bool:
    if _P11_MICRON_COL_RE.search(stmt_src):
        return True
    has_mul_div = any(
        (isinstance(sub, ast.BinOp) and isinstance(sub.op, (ast.Mult, ast.Div)))
        or (isinstance(sub, ast.AugAssign) and isinstance(sub.op, (ast.Mult, ast.Div)))
        for sub in ast.walk(expr_node)
    )
    if has_mul_div and (_P11_PX_TO_UM_RE.search(stmt_src) or _expr_has_non_unity_float_mult(expr_node)):
        return True
    return False


def scan_python_p11_physics(path: Path, text: str) -> List[Dict[str, Any]]:
    """P11 measurement-physics forensics: UNNORMALIZED_ANNDATA_RAW_MEAN & UNSCALED_SPATIAL_PIXEL_AS_MICRON."""
    findings: List[Dict[str, Any]] = []
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError:
        return findings

    lines = text.splitlines()
    file_lbl = str(path)
    seen: Set[Tuple[str, int]] = set()
    header_text = "\n".join(lines[:15])

    def _emit(rule: str, severity: str, lineno: int, detail: str) -> None:
        key = (rule, lineno)
        if key not in seen:
            seen.add(key)
            findings.append(
                {
                    "file": file_lbl,
                    "line": lineno,
                    "rule": rule,
                    "severity": severity,
                    "detail": detail,
                }
            )

    # 1. UNNORMALIZED_ANNDATA_RAW_MEAN (per-variable, per-block tracking)
    def _audit_stmt_list_h5ad(stmts: Sequence[ast.stmt]) -> None:
        h5_positions: List[Tuple[int, str]] = []
        for idx, st in enumerate(stmts):
            var_nm = _read_h5ad_assigned_var(st)
            if var_nm:
                h5_positions.append((idx, var_nm))

        for pos_i, (start_idx, ad_var) in enumerate(h5_positions):
            end_idx = h5_positions[pos_i + 1][0] if pos_i + 1 < len(h5_positions) else len(stmts)
            block_stmts = stmts[start_idx:end_idx]
            blk_start_ln = getattr(block_stmts[0], "lineno", 1)
            blk_end_ln = max(getattr(s, "end_lineno", getattr(s, "lineno", blk_start_ln)) for s in block_stmts)
            blk_raw_slice = "\n".join(lines[max(0, blk_start_ln - 4) : min(len(lines), blk_end_ln)])
            if "# ANNDATA_X_SCALE_VERIFIED:" in blk_raw_slice or "# ANNDATA_X_SCALE_VERIFIED:" in header_text:
                continue

            # Track .X extraction from ad_var and downstream tainted variables inside THIS block
            x_vars: Set[str] = set()
            x_read_ln: Optional[int] = None
            mean_hit_ln: Optional[int] = None

            def _node_reads_ad_x(n: ast.AST) -> bool:
                for sub in ast.walk(n):
                    if isinstance(sub, ast.Attribute) and sub.attr == "X" and _root_ident(sub.value) == ad_var:
                        return True
                return False

            def _walk_h5_block(sub_stmts: Sequence[ast.stmt]) -> None:
                nonlocal x_read_ln, mean_hit_ln
                for st in sub_stmts:
                    if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    if isinstance(st, ast.Assign):
                        reads_x = _node_reads_ad_x(st.value)
                        uses_x_var = bool(_extract_names(st.value) & x_vars)
                        if reads_x and x_read_ln is None:
                            x_read_ln = getattr(st, "lineno", blk_start_ln)
                        if reads_x or uses_x_var:
                            for tgt in st.targets:
                                if isinstance(tgt, ast.Name):
                                    x_vars.add(tgt.id)
                    elif isinstance(st, ast.AnnAssign) and st.value is not None and isinstance(st.target, ast.Name):
                        reads_x = _node_reads_ad_x(st.value)
                        uses_x_var = bool(_extract_names(st.value) & x_vars)
                        if reads_x and x_read_ln is None:
                            x_read_ln = getattr(st, "lineno", blk_start_ln)
                        if reads_x or uses_x_var:
                            x_vars.add(st.target.id)
                    elif isinstance(st, (ast.For, ast.AsyncFor)):
                        if _node_reads_ad_x(st.iter) or bool(_extract_names(st.iter) & x_vars):
                            for tn in ast.walk(st.target):
                                if isinstance(tn, ast.Name):
                                    x_vars.add(tn.id)
                    # Check mean / nanmean calls on ad_var.X or tainted x_vars
                    for sub in ast.walk(st):
                        if isinstance(sub, ast.Call):
                            cn = _call_name(sub)
                            if cn in {"mean", "nanmean"}:
                                is_x_mean = False
                                if isinstance(sub.func, ast.Attribute):
                                    recv_root = _root_ident(sub.func.value)
                                    if _node_reads_ad_x(sub.func.value) or recv_root in x_vars:
                                        is_x_mean = True
                                for a in sub.args[:1]:
                                    if _node_reads_ad_x(a) or bool(_extract_names(a) & x_vars):
                                        is_x_mean = True
                                if is_x_mean:
                                    if x_read_ln is None and _node_reads_ad_x(sub):
                                        x_read_ln = getattr(sub, "lineno", blk_start_ln)
                                    if mean_hit_ln is None:
                                        mean_hit_ln = getattr(sub, "lineno", blk_start_ln)
                    for attr in ("body", "orelse", "finalbody"):
                        child_list = getattr(st, attr, None)
                        if isinstance(child_list, list):
                            _walk_h5_block(child_list)
                    if isinstance(st, ast.Try):
                        for h in st.handlers:
                            _walk_h5_block(h.body)

            _walk_h5_block(block_stmts)
            if x_read_ln is not None and mean_hit_ln is not None and not _block_has_anndata_norm(block_stmts):
                _emit(
                    "UNNORMALIZED_ANNDATA_RAW_MEAN",
                    "CRITICAL",
                    mean_hit_ln,
                    f"AnnData '{ad_var}' .X aggregated via mean/nanmean without library-size/log normalization in the same block or # ANNDATA_X_SCALE_VERIFIED:",
                )

        # Recurse into child blocks (functions, loops, branches, with/try)
        for st in stmts:
            for attr in ("body", "orelse", "finalbody"):
                child_list = getattr(st, attr, None)
                if isinstance(child_list, list):
                    _audit_stmt_list_h5ad(child_list)
            if isinstance(st, ast.Try):
                for h in st.handlers:
                    _audit_stmt_list_h5ad(h.body)

    _audit_stmt_list_h5ad(tree.body)

    # 2. UNSCALED_SPATIAL_PIXEL_AS_MICRON (per-tree dependency-traced scaling check)
    scopes: List[ast.AST] = [tree] + [
        n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    for scope in scopes:
        # Collect statements directly owned by this scope (excluding nested FunctionDef bodies)
        scope_stmts: List[ast.stmt] = []

        def _collect_scope_stmts(stmt_list: Sequence[ast.stmt]) -> None:
            for st in stmt_list:
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)) and st is not scope:
                    continue
                scope_stmts.append(st)
                for attr in ("body", "orelse", "finalbody"):
                    ch = getattr(st, attr, None)
                    if isinstance(ch, list):
                        _collect_scope_stmts(ch)
                if isinstance(st, ast.Try):
                    for h in st.handlers:
                        _collect_scope_stmts(h.body)

        _collect_scope_stmts(getattr(scope, "body", []))
        if not scope_stmts:
            continue

        sc_start_ln = min(getattr(s, "lineno", 1) for s in scope_stmts)
        sc_end_ln = max(getattr(s, "end_lineno", getattr(s, "lineno", 1)) for s in scope_stmts)
        scope_raw = "\n".join(lines[max(0, sc_start_ln - 3) : min(len(lines), sc_end_ln)])
        if "# COORDINATES_VERIFIED_MICRONS:" in scope_raw or "# COORDINATES_VERIFIED_MICRONS:" in header_text:
            continue

        # Index assignments in this scope: var_name -> list of (lineno, rhs_node, stmt_src)
        assigns_by_var: Dict[str, List[Tuple[int, ast.AST, str]]] = {}
        tree_calls: List[Tuple[int, ast.Call, str]] = []

        for st in scope_stmts:
            st_ln = getattr(st, "lineno", 1)
            st_src = ast.unparse(st) if hasattr(ast, "unparse") else ""
            assigned_var = ""
            if isinstance(st, ast.Assign):
                for tgt in st.targets:
                    if isinstance(tgt, ast.Name):
                        assigns_by_var.setdefault(tgt.id, []).append((st_ln, st.value, st_src))
                        assigned_var = tgt.id
                    elif isinstance(tgt, ast.Subscript) and isinstance(tgt.value, ast.Name):
                        assigns_by_var.setdefault(tgt.value.id, []).append((st_ln, st.value, st_src))
            elif isinstance(st, ast.AnnAssign) and st.value is not None and isinstance(st.target, ast.Name):
                assigns_by_var.setdefault(st.target.id, []).append((st_ln, st.value, st_src))
                assigned_var = st.target.id
            elif isinstance(st, ast.AugAssign):
                t_nm = _root_ident(st.target)
                if t_nm:
                    assigns_by_var.setdefault(t_nm, []).append((st_ln, st, st_src))

            # Inspect only direct expressions of this statement (avoid double-counting child block stmts)
            expr_roots: List[ast.AST] = []
            if isinstance(st, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Expr, ast.Return)):
                if getattr(st, "value", None) is not None:
                    expr_roots.append(st.value)
            elif isinstance(st, (ast.If, ast.While)):
                expr_roots.append(st.test)
            elif isinstance(st, (ast.For, ast.AsyncFor)):
                expr_roots.append(st.iter)
            for er in expr_roots:
                for sub in ast.walk(er):
                    if isinstance(sub, ast.Call) and _call_name(sub) in {"cKDTree", "KDTree", "BallTree"}:
                        tree_calls.append((getattr(sub, "lineno", st_ln), sub, assigned_var))

        for c_line, call_node, tree_var in tree_calls:
            local_ctx_raw = "\n".join(lines[max(0, c_line - 6) : min(len(lines), c_line + 2)])
            if "# COORDINATES_VERIFIED_MICRONS:" in local_ctx_raw:
                continue

            coords_expr: Optional[ast.AST] = call_node.args[0] if call_node.args else None
            if coords_expr is None:
                for kw in call_node.keywords:
                    if kw.arg == "data":
                        coords_expr = kw.value
                        break
            if coords_expr is None:
                continue

            # Build surrounding block code asserting physical micron units
            coord_names = _extract_names(coords_expr)
            surrounding_parts: List[str] = []
            for st in scope_stmts:
                st_ln = getattr(st, "lineno", 1)
                st_src = ast.unparse(st) if hasattr(ast, "unparse") else ""
                near_call = (c_line - 20 <= st_ln <= c_line + 30)
                refs_tree = bool(tree_var and re.search(rf"\b{re.escape(tree_var)}\b", st_src))
                if near_call or refs_tree:
                    surrounding_parts.append(st_src)
            surrounding_code = "\n".join(surrounding_parts)
            if not _P11_MICRON_UNIT_RE.search(surrounding_code):
                continue

            # Trace coordinate scaling upstream up to 4 hops
            coords_src = ast.unparse(coords_expr) if hasattr(ast, "unparse") else ""
            is_scaled = _expr_is_px_to_um_scaled(coords_expr, coords_src)
            if not is_scaled:
                visited: Set[str] = set()
                frontier: Set[str] = set(coord_names)
                for _ in range(4):
                    if not frontier or is_scaled:
                        break
                    next_frontier: Set[str] = set()
                    for var_nm in frontier:
                        if var_nm in visited:
                            continue
                        visited.add(var_nm)
                        for a_ln, a_rhs, a_src in assigns_by_var.get(var_nm, []):
                            if a_ln <= c_line:
                                if _expr_is_px_to_um_scaled(a_rhs, a_src):
                                    is_scaled = True
                                    break
                                next_frontier.update(_extract_names(a_rhs) - visited)
                        if is_scaled:
                            break
                    frontier = next_frontier

            if not is_scaled:
                _emit(
                    "UNSCALED_SPATIAL_PIXEL_AS_MICRON",
                    "CRITICAL",
                    c_line,
                    f"Spatial tree '{_call_name(call_node)}({coords_src})' operates in a micron-unit context without pixel-to-micron coordinate scaling (um_per_px/microns_per_pixel) or # COORDINATES_VERIFIED_MICRONS:",
                )

    return findings


_P12_STAT_GSEA_FUNCS: Set[str] = {
    "spearmanr", "pearsonr", "ttest_ind", "ttest_rel", "mannwhitneyu",
    "wilcoxon", "kruskal", "linregress", "ols", "mixedlm", "coxphfitter",
    "gsea", "prerank", "enrichr", "run_ulm", "run_mlm", "deseq", "edger",
    "deseqdataset", "glmqlftest",
}
_P12_PLOT_FUNCS: Set[str] = {
    "scatter", "plot", "stripplot", "swarmplot", "boxplot", "violinplot",
    "hist", "kdeplot", "regplot", "imshow", "hexbin", "errorbar", "bar",
    "barh", "fill_between", "annotate", "text",
}
_P12_PLOT_FN_NAME_RE = re.compile(r"^(?:plot|draw|render|make_fig|save_fig|vis_|visualize)", re.IGNORECASE)
_P12_MULTI_SEED_BOUND_RE = re.compile(
    r"^(?:n_boot\w*|n_perm\w*|n_iter\w*|n_rep\w*|n_seeds?|n_resamp\w*|seeds?|b)$",
    re.IGNORECASE,
)
_P12_SEED_ITER_VAR_RE = re.compile(
    r"^(?:seeds|boot_seeds|perm_seeds|resamp_seeds|seed_list|rng_seeds|n_seeds)$",
    re.IGNORECASE,
)


def _eval_const_int(node: ast.AST, const_ints: Dict[str, int]) -> Optional[int]:
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return int(node.value)
    if isinstance(node, ast.Name) and node.id in const_ints:
        return const_ints[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _eval_const_int(node.operand, const_ints)
        return -inner if inner is not None else None
    return None


def _is_multi_seed_iter(
    iter_node: ast.AST,
    const_ints: Dict[str, int],
    const_lens: Dict[str, int],
) -> bool:
    cur = iter_node
    for _ in range(4):
        if isinstance(cur, ast.Call) and _call_name(cur).lower() in {"enumerate", "tqdm", "iter", "reversed", "sorted", "list", "tuple"} and cur.args:
            cur = cur.args[0]
        else:
            break
    if isinstance(cur, ast.Call) and _call_name(cur).lower() in {"range", "trange", "arange"}:
        if len(cur.args) == 1:
            stop_v = _eval_const_int(cur.args[0], const_ints)
            if stop_v is not None:
                return stop_v >= 50
            if isinstance(cur.args[0], ast.Name) and _P12_MULTI_SEED_BOUND_RE.match(cur.args[0].id):
                return True
            if isinstance(cur.args[0], ast.Attribute) and _P12_MULTI_SEED_BOUND_RE.match(cur.args[0].attr):
                return True
            return False
        if len(cur.args) >= 2:
            start_v = _eval_const_int(cur.args[0], const_ints)
            stop_v = _eval_const_int(cur.args[1], const_ints)
            step_v = _eval_const_int(cur.args[2], const_ints) if len(cur.args) >= 3 else 1
            if start_v is not None and stop_v is not None and step_v is not None and step_v != 0:
                cnt = max(0, (stop_v - start_v + (step_v - 1 if step_v > 0 else step_v + 1)) // step_v)
                return cnt >= 50
            if stop_v is not None:
                return stop_v >= 50
            if isinstance(cur.args[1], ast.Name) and _P12_MULTI_SEED_BOUND_RE.match(cur.args[1].id):
                return True
            if isinstance(cur.args[1], ast.Attribute) and _P12_MULTI_SEED_BOUND_RE.match(cur.args[1].attr):
                return True
            return False
    if isinstance(cur, (ast.List, ast.Tuple, ast.Set)):
        return len(cur.elts) >= 50
    if isinstance(cur, ast.Name):
        if cur.id in const_lens:
            return const_lens[cur.id] >= 50
        if _P12_SEED_ITER_VAR_RE.match(cur.id):
            return True
    if isinstance(cur, ast.Attribute) and _P12_SEED_ITER_VAR_RE.match(cur.attr):
        return True
    return False


def scan_python_p12_subsampling(path: Path, text: str) -> List[Dict[str, Any]]:
    """P12-9(a): Detect single-seed without-replacement subsampling feeding statistical/GSEA tests."""
    if "# SIMULATION_ONLY:" in text or "# MULTI_SEED_SENSITIVITY_VERIFIED:" in text:
        return []
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError:
        return []

    has_stat_or_gsea = any(
        isinstance(n, ast.Call) and _call_name(n).lower() in _P12_STAT_GSEA_FUNCS
        for n in ast.walk(tree)
    )
    if not has_stat_or_gsea:
        return []

    parents: Dict[int, ast.AST] = {}
    for par in ast.walk(tree):
        for ch in ast.iter_child_nodes(par):
            parents[id(ch)] = par

    const_ints: Dict[str, int] = {}
    const_lens: Dict[str, int] = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            vn = n.targets[0].id
            iv = _eval_const_int(n.value, const_ints)
            if iv is not None:
                const_ints[vn] = iv
            elif isinstance(n.value, (ast.List, ast.Tuple, ast.Set)):
                const_lens[vn] = len(n.value.elts)
            elif isinstance(n.value, ast.Call):
                inner = n.value.args[0] if (_call_name(n.value).lower() in {"list", "tuple"} and n.value.args) else n.value
                if isinstance(inner, ast.Call) and _call_name(inner).lower() in {"range", "arange"}:
                    if len(inner.args) == 1:
                        sv = _eval_const_int(inner.args[0], const_ints)
                        if sv is not None:
                            const_lens[vn] = max(0, sv)
                    elif len(inner.args) >= 2:
                        a0 = _eval_const_int(inner.args[0], const_ints)
                        a1 = _eval_const_int(inner.args[1], const_ints)
                        if a0 is not None and a1 is not None:
                            const_lens[vn] = max(0, a1 - a0)

    def _in_multi_seed_loop(node: ast.AST) -> bool:
        cur: Optional[ast.AST] = node
        while cur is not None:
            cur = parents.get(id(cur))
            if isinstance(cur, ast.For) and _is_multi_seed_iter(cur.iter, const_ints, const_lens):
                return True
            if isinstance(cur, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                if any(_is_multi_seed_iter(g.iter, const_ints, const_lens) for g in cur.generators):
                    return True
        return False

    def _enclosing_scope(node: ast.AST) -> ast.AST:
        cur: Optional[ast.AST] = node
        while cur is not None:
            cur = parents.get(id(cur))
            if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return cur
        return tree

    def _is_plot_call(cnode: ast.Call) -> bool:
        cn_low = _call_name(cnode).lower()
        if cn_low in _P12_PLOT_FUNCS:
            return True
        if isinstance(cnode.func, ast.Attribute):
            recv_low = _full_attr_str(cnode.func.value).lower()
            if recv_low in {"plt", "ax", "sns", "fig"} or recv_low.startswith(("ax.", "plt.", "sns.", "ax_", "axes[")):
                return True
        return False

    def _is_plotting_only_subsample(call_node: ast.Call) -> bool:
        scope = _enclosing_scope(call_node)
        if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _P12_PLOT_FN_NAME_RE.match(scope.name):
                fn_has_stat = any(
                    isinstance(sn, ast.Call) and _call_name(sn).lower() in _P12_STAT_GSEA_FUNCS
                    for sn in ast.walk(scope)
                )
                if not fn_has_stat:
                    return True
        # Directly inside a plotting call argument
        cur: Optional[ast.AST] = call_node
        while cur is not None:
            par = parents.get(id(cur))
            if isinstance(par, ast.Call):
                if _call_name(par).lower() in _P12_STAT_GSEA_FUNCS:
                    return False
                if _is_plot_call(par):
                    return True
            if isinstance(par, ast.stmt):
                break
            cur = par
        # Assigned to a variable used exclusively in plotting calls
        stmt_cur: Optional[ast.AST] = call_node
        while stmt_cur is not None and not isinstance(stmt_cur, ast.stmt):
            stmt_cur = parents.get(id(stmt_cur))
        tgt_names: List[str] = []
        if isinstance(stmt_cur, ast.Assign):
            tgt_names = [t.id for t in stmt_cur.targets if isinstance(t, ast.Name)]
        elif isinstance(stmt_cur, ast.AnnAssign) and isinstance(stmt_cur.target, ast.Name):
            tgt_names = [stmt_cur.target.id]
        if tgt_names:
            all_loads: List[ast.Name] = [
                n for n in ast.walk(scope)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in tgt_names
            ]
            if all_loads:
                all_in_plot = True
                for ld in all_loads:
                    anc: Optional[ast.AST] = ld
                    in_plot = False
                    while anc is not None and anc is not scope:
                        anc = parents.get(id(anc))
                        if isinstance(anc, ast.Return):
                            all_in_plot = False
                            break
                        if isinstance(anc, ast.Call):
                            if _call_name(anc).lower() in _P12_STAT_GSEA_FUNCS:
                                all_in_plot = False
                                break
                            if _is_plot_call(anc):
                                in_plot = True
                                break
                    if not in_plot or not all_in_plot:
                        all_in_plot = False
                        break
                if all_in_plot:
                    return True
        return False

    lines = text.splitlines()
    findings: List[Dict[str, Any]] = []
    seen_lines: Set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        cn = _call_name(node)
        is_subsampling = False
        if cn == "choice":
            if any(kw.arg == "replace" and isinstance(kw.value, ast.Constant) and kw.value.value is False for kw in node.keywords):
                is_subsampling = True
        elif cn == "resample":
            if any(kw.arg == "replace" and isinstance(kw.value, ast.Constant) and kw.value.value is False for kw in node.keywords):
                is_subsampling = True
        elif cn == "sample":
            has_replace_true = any(
                kw.arg == "replace" and isinstance(kw.value, ast.Constant) and kw.value.value is True
                for kw in node.keywords
            )
            has_sample_args = bool(node.args) or any(
                kw.arg in {"n", "frac", "random_state", "replace", "axis"} for kw in node.keywords
            )
            if not has_replace_true and has_sample_args:
                is_subsampling = True
        if not is_subsampling:
            continue
        lineno = getattr(node, "lineno", 1)
        if lineno in seen_lines:
            continue
        if _ctx_has(lines, lineno, "# MULTI_SEED_SENSITIVITY_VERIFIED:") or _ctx_has(lines, lineno, "# PLOT_SUBSAMPLE_ONLY:"):
            continue
        if _in_multi_seed_loop(node):
            continue
        if _is_plotting_only_subsample(node):
            continue
        seen_lines.add(lineno)
        call_disp = _full_attr_str(node.func) or cn
        findings.append(
            {
                "file": str(path),
                "line": lineno,
                "rule": "SINGLE_SEED_SUBSAMPLING_VARIANCE",
                "severity": "HIGH",
                "detail": (
                    f"Without-replacement subsampling '{call_disp}()' in statistical/GSEA script runs outside "
                    "a multi-seed resampling loop (B >= 50); verify multi-seed stability or annotate # MULTI_SEED_SENSITIVITY_VERIFIED:"
                ),
            }
        )
    return findings


def scan_python_cross_fn_and_immortal_time(path: Path, text: str) -> List[Dict[str, Any]]:
    """Expose CROSS_FUNCTION_PRE_SPLIT_LEAKAGE, IMMORTAL_TIME_SURVIVAL_BIAS, P10, P11 & P12 rules for audit-code."""
    dummy_counts: Dict[str, Set[int]] = {}
    lines = text.splitlines()
    raw = _audit_python_ast_lineage(path, text, lines, dummy_counts)
    out: List[Dict[str, Any]] = []
    for f in raw:
        if f.get("rule") in {"CROSS_FUNCTION_PRE_SPLIT_LEAKAGE", "IMMORTAL_TIME_SURVIVAL_BIAS"}:
            out.append({**f, "file": str(path)})
    out.extend(scan_python_p10_anti_cosplay(path, text))
    out.extend(scan_python_p11_physics(path, text))
    out.extend(scan_python_p12_subsampling(path, text))
    return out


def _audit_r_dataflow_lineage(
    sp: Path,
    text: str,
    lines: List[str],
    unit_counts_out: Dict[str, Set[int]],
) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    has_agg_or_mixed = bool(_R_AGG_OR_MIXED_RE.search(text))
    has_r_cell_src = bool(_R_CELL_CONSTRUCT_RE.search(text))
    has_coxph = bool(re.search(r"\bcoxph\s*\(", text))
    has_cox_zph = bool(re.search(r"\bcox\.zph\s*\(", text))
    cox_line = 0

    for idx, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        if _R_ZERO_FILL_RE.search(line) and not _ctx_has(lines, idx, "# INTENTIONAL_COUNT_ZERO_FILL:"):
            findings.append(
                {
                    "rule": "SILENT_NAN_ZERO_FILL_DILUTION",
                    "severity": "HIGH",
                    "file": sp.name,
                    "line": idx,
                    "detail": (
                        "R script replaces NA with 0 without `# INTENTIONAL_COUNT_ZERO_FILL:`; "
                        "verify missing observations are not diluted into zero."
                    ),
                }
            )
        if _R_BATCH_CALL_RE.search(line):
            call_window = "\n".join(lines[idx - 1 : min(len(lines), idx + 4)])
            if _COLLINEAR_VAR_RE.search(call_window) and not _ctx_has(lines, idx, "# NON_COLLINEAR_DESIGN_VERIFIED:"):
                findings.append(
                    {
                        "rule": "R_COLLINEAR_BATCH_CORRECTION",
                        "severity": "CRITICAL",
                        "file": sp.name,
                        "line": idx,
                        "detail": (
                            "R batch-correction call references Slide/Treatment/Arm/Condition without "
                            "`# NON_COLLINEAR_DESIGN_VERIFIED:`; risks erasing true biological signal."
                        ),
                    }
                )

        # Sample count (N) extraction from R assignments
        m_cnt = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:<-|=)\s*(\d+)\b", line)
        if m_cnt and _UNIT_COUNT_VAR_RE.match(m_cnt.group(1)):
            val = int(m_cnt.group(2))
            if val > 0:
                unit_counts_out.setdefault(sp.name, set()).add(val)
        m_vec = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:<-|=)\s*c\(([^)]+)\)", line)
        if m_vec and _UNIT_LIST_VAR_RE.match(m_vec.group(1)):
            items = [x.strip() for x in m_vec.group(2).split(",") if x.strip()]
            if items:
                unit_counts_out.setdefault(sp.name, set()).add(len(items))

        # R pseudoreplication detection
        m_inf = _R_INF_TEST_RE.search(line)
        if m_inf and not has_agg_or_mixed and not _ctx_has(lines, idx, "# DESCRIPTIVE_CELL_LEVEL_ONLY:"):
            call_window = "\n".join(lines[idx - 1 : min(len(lines), idx + 3)])
            if _R_CELL_CONSTRUCT_RE.search(call_window) or (
                m_inf.group(0).startswith("Find") and has_r_cell_src
            ) or re.search(r"\b(?:wilcox\.test|t\.test|kruskal\.test)\s*\(", line) and has_r_cell_src and not re.search(r"\bpseudobulk|mouse|patient|sample_means\b", call_window, re.IGNORECASE):
                findings.append(
                    {
                        "rule": "PSEUDOREPLICATION_UNIT_MISMATCH",
                        "severity": "CRITICAL",
                        "file": sp.name,
                        "line": idx,
                        "detail": (
                            f"R inferential test `{m_inf.group(0).rstrip('(').strip()}` operates on cell/spot-level observations "
                            "without unit-level pseudobulk aggregation or mixed-effects modeling."
                        ),
                    }
                )

        # R silent sample exclusion
        m_ex = _R_SILENT_EXCL_RE.search(line)
        if m_ex and not _ctx_has(lines, idx, "# PREREGISTERED_QC_EXCLUSION:"):
            raw_tok = (m_ex.group(1) or m_ex.group(2) or "").strip()
            lits = [t.strip().strip("'\"").lower() for t in re.split(r"[,\s]+", raw_tok) if t.strip().strip("'\"")]
            if any(t not in _BENIGN_EXCLUSION_TOKENS and t != "c(" for t in lits):
                findings.append(
                    {
                        "rule": "SILENT_SAMPLE_EXCLUSION",
                        "severity": "HIGH",
                        "file": sp.name,
                        "line": idx,
                        "detail": "R script excludes named sample(s) without `# PREREGISTERED_QC_EXCLUSION:` annotation.",
                    }
                )

        if re.search(r"\bcoxph\s*\(", line) and cox_line == 0:
            cox_line = idx

    if has_coxph and not has_cox_zph and not _ctx_has(lines, cox_line, "# PH_ASSUMPTION_VERIFIED:"):
        findings.append(
            {
                "rule": "SURVIVAL_PH_ASSUMPTION_UNCHECKED",
                "severity": "MEDIUM",
                "file": sp.name,
                "line": cox_line or 1,
                "detail": "R `coxph` called without `cox.zph` proportional hazards test or `# PH_ASSUMPTION_VERIFIED:`.",
            }
        )

    r_findings, _ = r_forensics.scan_r_file(sp, text, strict=True)
    _forwarded_r_rules = {
        "CROSS_FUNCTION_PRE_SPLIT_LEAKAGE",
        "IMMORTAL_TIME_SURVIVAL_BIAS",
        "SILENT_EXCEPTION_SWALLOW",
        "DEAD_METHOD_OR_WEIGHT_COSPLAY",
        "SILENT_UNCORRECTED_FALLBACK",
        "FUZZY_ENTITY_REGEX_MATCH",
        "INVALID_STOUFFER_ON_FISHER_Z",
        "COMMENT_VS_CODE_UNIT_MISMATCH",
        "CONTRAST_DESIGN_MATRIX_ALIAS",
        "GENE_LEVEL_ULM_PSEUDOREPLICATION",
        "DOUBLE_CENSORED_ZERO_DELTA_OLS",
        "POST_HOC_SAP_SUBGROUP_RESCUE",
    }
    for rf in r_findings:
        if rf.get("rule") in _forwarded_r_rules:
            findings.append({**rf, "file": sp.name})

    return findings


def _scan_script_integrity(script_paths: Sequence[Path]) -> Tuple[List[Dict[str, Any]], Dict[str, Set[int]]]:
    findings: List[Dict[str, Any]] = []
    unit_counts_by_file: Dict[str, Set[int]] = {}
    for sp in script_paths:
        text = sp.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        ext = sp.suffix.lower()
        if ext == ".py":
            for idx, line in enumerate(lines, start=1):
                if line.lstrip().startswith("#"):
                    continue
                if _PY_ZERO_FILL_RE.search(line) and not _ctx_has(lines, idx, "# INTENTIONAL_COUNT_ZERO_FILL:"):
                    findings.append(
                        {
                            "rule": "SILENT_NAN_ZERO_FILL_DILUTION",
                            "severity": "HIGH",
                            "file": sp.name,
                            "line": idx,
                            "detail": (
                                "Python statistical script fills NaN with 0 without `# INTENTIONAL_COUNT_ZERO_FILL:`; "
                                "keep missing strata as NaN to prevent zero-dilution bias."
                            ),
                        }
                    )
            findings.extend(_audit_python_ast_lineage(sp, text, lines, unit_counts_by_file))
            for pf in scan_python_p10_anti_cosplay(sp, text):
                findings.append({**pf, "file": sp.name})
            for p11f in scan_python_p11_physics(sp, text):
                findings.append({**p11f, "file": sp.name})
            for p12f in scan_python_p12_subsampling(sp, text):
                findings.append({**p12f, "file": sp.name})
        elif ext == ".r":
            findings.extend(_audit_r_dataflow_lineage(sp, text, lines, unit_counts_by_file))
    return findings, unit_counts_by_file


def _extract_claimed_n(row: Dict[str, str], desc: str) -> Optional[int]:
    raw_col = str(row.get("n_units") or row.get("sample_n") or "").strip()
    if raw_col.isdigit() and int(raw_col) > 0:
        return int(raw_col)
    m = re.search(r"\bN\s*=\s*(\d+)\s*(?:mice|mouse|patients|samples|subjects|units|donors)?\b", desc)
    if m and int(m.group(1)) > 0:
        return int(m.group(1))
    m2 = re.search(r"\b(\d+)\s+(?:mice|patients|subjects|donors)\b", desc, re.IGNORECASE)
    if m2 and int(m2.group(1)) > 0:
        return int(m2.group(1))
    return None


def _detect_packages_used(combined_corpus: str) -> List[str]:
    return [pkg for pkg, pat in _PKG_SCAN_PATTERNS if pat.search(combined_corpus)]


def _strip_references_sections(text: str) -> str:
    cleaned = text
    m_tex = _TEX_REFS_HEADING_RE.search(cleaned)
    if m_tex:
        end_doc = re.search(r"\\end\{document\}", cleaned[m_tex.end() :])
        if end_doc:
            cleaned = cleaned[: m_tex.start()] + cleaned[m_tex.end() + end_doc.start() :]
        else:
            cleaned = cleaned[: m_tex.start()]
    while True:
        m_md = _MD_REFS_HEADING_RE.search(cleaned)
        if not m_md:
            break
        lvl = len(m_md.group(1))
        next_hd = re.search(rf"^\s{{0,3}}#{{1,{lvl}}}(?!#)\s+\S", cleaned[m_md.end() :], re.MULTILINE)
        if next_hd:
            cleaned = cleaned[: m_md.start()] + cleaned[m_md.end() + next_hd.start() :]
        else:
            cleaned = cleaned[: m_md.start()]
    return cleaned


def _extract_methods_section(raw_text: str, suffix: str = ".md") -> str:
    text = raw_text
    if suffix.lower() == ".tex":
        text = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("%"))
    cleaned = _strip_references_sections(text)

    m_md = _MD_METHODS_HEADING_RE.search(cleaned)
    if m_md:
        lvl = len(m_md.group(1))
        body_start = m_md.end()
        next_hd = re.search(rf"^\s{{0,3}}#{{1,{lvl}}}(?!#)\s+\S", cleaned[body_start:], re.MULTILINE)
        return cleaned[body_start : body_start + next_hd.start()].strip() if next_hd else cleaned[body_start:].strip()

    m_tex = _TEX_METHODS_HEADING_RE.search(cleaned)
    if m_tex:
        sub_prefix = m_tex.group(1) or ""
        body_start = m_tex.end()
        if sub_prefix == "":
            end_pat = re.compile(r"\\section\*?\{|\\end\{document\}")
        elif sub_prefix == "sub":
            end_pat = re.compile(r"\\(?:sub)?section\*?\{|\\end\{document\}")
        else:
            end_pat = re.compile(r"\\(?:sub)*section\*?\{|\\end\{document\}")
        next_sec = end_pat.search(cleaned[body_start:])
        return cleaned[body_start : body_start + next_sec.start()].strip() if next_sec else cleaned[body_start:].strip()

    if suffix.lower() == ".tex":
        beg = re.search(r"\\begin\{document\}", cleaned)
        if beg:
            sub = cleaned[beg.end() :]
            end_d = re.search(r"\\end\{document\}", sub)
            return sub[: end_d.start()].strip() if end_d else sub.strip()
    return cleaned.strip()


def _split_methods_sentences(methods_text: str) -> List[str]:
    blocks = re.split(
        r"\n\s*\n+|\n(?=\s*(?:[-*•]\s+|\d+\.\s+|#{1,6}\s+|\\(?:sub)*section))",
        methods_text,
    )
    out: List[str] = []
    for block in blocks:
        norm = re.sub(r"\s*\n\s*", " ", block).strip()
        if not norm:
            continue
        for sent in re.split(r"(?<=[.!?])\s+", norm):
            s = sent.strip()
            if s:
                out.append(s)
    return out


def _first_nonempty_group(m: re.Match[str]) -> str:
    for grp in m.groups():
        if grp is not None and grp != "":
            return grp
    return ""


def audit_manuscript_method_code_alignment(
    manuscript_path: Path,
    code_corpus: str,
    script_paths: Sequence[Path],
) -> Dict[str, Any]:
    """Reconcile manuscript Methods prose and explicit hyperparameters against upstream code."""
    mpath = Path(manuscript_path).expanduser().resolve()
    if not mpath.is_file():
        return {
            "checked": False,
            "manuscript_file": mpath.name,
            "methods_chars": 0,
            "matched_families": [],
            "disconnected_families": [],
            "hyperparam_drift_count": 0,
            "findings": [
                {
                    "rule": "MANUSCRIPT_FILE_MISSING",
                    "severity": "CRITICAL",
                    "file": mpath.name,
                    "line": 1,
                    "detail": f"Manuscript file '{mpath.name}' not found for Method-Code alignment audit.",
                }
            ],
        }

    raw_text = mpath.read_text(encoding="utf-8", errors="replace")
    methods_text = _extract_methods_section(raw_text, suffix=mpath.suffix)
    sentences = _split_methods_sentences(methods_text)
    active_sentences = [s for s in sentences if not _NEGATED_SENTENCE_RE.search(s)]

    matched_families: List[str] = []
    disconnected_families: List[str] = []
    findings: List[Dict[str, Any]] = []

    for spec_name, prose_pat, code_pat, expected_hint in _MANUSCRIPT_METHOD_SPECS:
        claimed_sent = next((s for s in active_sentences if prose_pat.search(s)), None)
        if claimed_sent is None:
            continue
        if code_pat.search(code_corpus):
            matched_families.append(spec_name)
        else:
            disconnected_families.append(spec_name)
            findings.append(
                {
                    "rule": "MANUSCRIPT_METHOD_CODE_DISCONNECT",
                    "severity": "CRITICAL",
                    "file": mpath.name,
                    "line": 1,
                    "method_family": spec_name,
                    "detail": (
                        f"Manuscript Methods asserts {spec_name} (e.g. '{claimed_sent[:120]}'), "
                        f"but upstream scripts ({len(script_paths)} scanned) lack matching implementation ({expected_hint})."
                    ),
                }
            )

    active_prose = "\n".join(active_sentences)
    hyperparam_drift_count = 0
    for param_key, label, prose_pat, code_pat, is_int in _HYPERPARAM_SPECS:
        code_vals: List[Tuple[str, float]] = []
        for cm in code_pat.finditer(code_corpus):
            raw_c = _first_nonempty_group(cm)
            if not raw_c:
                continue
            try:
                code_vals.append((raw_c, float(raw_c)))
            except ValueError:
                continue
        if not code_vals:
            continue

        seen_prose_vals: List[float] = []
        for pm in prose_pat.finditer(active_prose):
            raw_p = _first_nonempty_group(pm)
            if not raw_p:
                continue
            try:
                p_num = float(raw_p)
            except ValueError:
                continue
            already_checked = any(
                (int(round(p_num)) == int(round(prev)) if is_int else math.isclose(p_num, prev, rel_tol=1e-9, abs_tol=1e-12))
                for prev in seen_prose_vals
            )
            if already_checked:
                continue
            seen_prose_vals.append(p_num)

            has_match = any(
                (int(round(p_num)) == int(round(c_num)) if is_int else math.isclose(p_num, c_num, rel_tol=1e-9, abs_tol=1e-12))
                for _, c_num in code_vals
            )
            if not has_match:
                hyperparam_drift_count += 1
                observed_code = sorted({c_raw for c_raw, _ in code_vals})
                findings.append(
                    {
                        "rule": "HYPERPARAM_PROSE_CODE_DRIFT",
                        "severity": "HIGH",
                        "file": mpath.name,
                        "line": 1,
                        "parameter": param_key,
                        "prose_value": raw_p,
                        "code_values": observed_code,
                        "detail": (
                            f"Methods prose reports {label}={raw_p}, whereas upstream code specifies "
                            f"{observed_code} with zero matching value in code_corpus."
                        ),
                    }
                )

    return {
        "checked": True,
        "manuscript_file": mpath.name,
        "methods_chars": len(methods_text),
        "matched_families": sorted(matched_families),
        "disconnected_families": sorted(disconnected_families),
        "hyperparam_drift_count": hyperparam_drift_count,
        "findings": findings,
    }


def audit_claim_code_lineage(
    *,
    scripts_dir: str | Path,
    ledger_path: str | Path | None = None,
    archetype: str | None = None,
    manuscript_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Audit statistical method & AST/dataflow lineage between CLAIMS_LEDGER and .py/.R scripts."""
    sdir = Path(scripts_dir).expanduser().resolve()
    lpath = Path(ledger_path).expanduser().resolve() if ledger_path else None

    script_paths = sorted(
        [
            p
            for p in sdir.rglob("*")
            if p.is_file()
            and p.suffix.lower() in (".py", ".r")
            and ".venv" not in p.parts
            and "__pycache__" not in p.parts
        ]
    )
    findings, unit_counts_by_file = _scan_script_integrity(script_paths)

    scripts_text_by_name = {p.name: p.read_text(encoding="utf-8", errors="replace") for p in script_paths}
    scripts_text_by_rel = {
        str(p.relative_to(sdir)): p.read_text(encoding="utf-8", errors="replace")
        for p in script_paths
    }
    combined_corpus = "\n".join(scripts_text_by_name.values())

    rows = _read_ledger_rows(lpath)
    claims_checked = 0
    for r_idx, row in enumerate(rows, start=2):
        cid = str(row.get("claim_id") or row.get("id") or f"ROW_{r_idx}").strip()
        desc = " ".join(
            str(row.get(k) or "")
            for k in ("description", "claim_text", "stat_method", "method", "notes")
        ).strip()
        if not desc:
            continue
        claims_checked += 1

        target_ref = str(row.get("script_path") or row.get("source_script") or "").strip()
        if target_ref:
            ref_name = Path(target_ref).name
            if target_ref in scripts_text_by_rel:
                code_scope = scripts_text_by_rel[target_ref]
                scope_label = target_ref
                scope_counts = unit_counts_by_file.get(ref_name, set())
            elif ref_name in scripts_text_by_name:
                code_scope = scripts_text_by_name[ref_name]
                scope_label = ref_name
                scope_counts = unit_counts_by_file.get(ref_name, set())
            else:
                code_scope = ""
                scope_label = target_ref
                scope_counts = set()
        else:
            code_scope = combined_corpus
            scope_label = str(sdir.name)
            scope_counts = {n for vals in unit_counts_by_file.values() for n in vals}

        for spec_name, claim_pat, code_pat, expected_hint in _METHOD_LINEAGE_SPECS:
            if claim_pat.search(desc) and not code_pat.search(code_scope):
                findings.append(
                    {
                        "rule": "METHOD_CLAIM_CODE_DISCONNECT",
                        "severity": "CRITICAL",
                        "file": lpath.name if lpath else scope_label,
                        "line": r_idx,
                        "claim_id": cid,
                        "method_family": spec_name,
                        "detail": (
                            f"Claim {cid} asserts {spec_name}, but upstream code ({scope_label}) "
                            f"lacks matching implementation ({expected_hint})."
                        ),
                    }
                )

        claimed_n = _extract_claimed_n(row, desc)
        if claimed_n is not None and scope_counts and claimed_n not in scope_counts:
            findings.append(
                {
                    "rule": "SAMPLE_N_LINEAGE_MISMATCH",
                    "severity": "CRITICAL",
                    "file": lpath.name if lpath else scope_label,
                    "line": r_idx,
                    "claim_id": cid,
                    "claimed_n": claimed_n,
                    "code_n_values": sorted(scope_counts),
                    "detail": (
                        f"Claim {cid} reports sample count N={claimed_n}, whereas upstream code ({scope_label}) "
                        f"defines unit count(s) {sorted(scope_counts)}."
                    ),
                }
            )

    norms = load_gold_20k_stat_norms()
    detected_pkgs = _detect_packages_used(combined_corpus)
    arch_profile: Dict[str, Any] = {}
    if archetype and isinstance(norms.get("by_archetype"), dict):
        arch_profile = norms["by_archetype"].get(archetype, {})

    manuscript_summary: Optional[Dict[str, Any]] = None
    if manuscript_path is not None:
        m_res = audit_manuscript_method_code_alignment(
            Path(manuscript_path).expanduser().resolve(),
            combined_corpus,
            script_paths,
        )
        findings.extend(m_res.get("findings", []))
        manuscript_summary = {
            "checked": m_res["checked"],
            "manuscript_file": m_res["manuscript_file"],
            "methods_chars": m_res["methods_chars"],
            "matched_families": m_res["matched_families"],
            "disconnected_families": m_res["disconnected_families"],
            "hyperparam_drift_count": m_res["hyperparam_drift_count"],
        }

    crit = sum(1 for f in findings if f.get("severity") == "CRITICAL")
    high = sum(1 for f in findings if f.get("severity") == "HIGH")
    med = sum(1 for f in findings if f.get("severity") == "MEDIUM")
    verdict = "REJECTED" if (crit > 0 or high > 0) else "STATIC-CLEAN"
    report: Dict[str, Any] = {
        "schema_version": "gewu.semantic_lineage.v2.0",
        "verdict": verdict,
        "scripts_scanned": len(script_paths),
        "claims_checked": claims_checked,
        "critical_count": crit,
        "high_count": high,
        "medium_count": med,
        "total_findings": len(findings),
        "extracted_sample_n_lineage": {k: sorted(v) for k, v in sorted(unit_counts_by_file.items())},
        "empirical_20k_norms_context": {
            "norms_loaded": bool(norms),
            "source_total_papers": norms.get("total_papers", 0),
            "archetype": archetype,
            "detected_packages": detected_pkgs,
            "archetype_expected_families": arch_profile.get("expected_method_families", []),
            "archetype_watch_batch_tools": arch_profile.get("batch_collinearity_watch_tools", []),
        },
        "findings": findings,
    }
    if manuscript_summary is not None:
        report["manuscript_method_alignment"] = manuscript_summary
    return report


def cmd_audit_lineage(args: argparse.Namespace) -> int:
    rep = audit_claim_code_lineage(
        scripts_dir=args.scripts_dir,
        ledger_path=args.ledger,
        archetype=getattr(args, "archetype", None),
        manuscript_path=getattr(args, "manuscript", None),
    )
    payload = json.dumps(rep, ensure_ascii=False, indent=2) + "\n"
    if getattr(args, "output", None):
        out_p = Path(args.output).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload, encoding="utf-8")
    print(payload, end="")
    return 0 if rep["verdict"] == "STATIC-CLEAN" else 1
