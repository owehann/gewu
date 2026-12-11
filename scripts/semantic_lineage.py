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


def scan_python_cross_fn_and_immortal_time(path: Path, text: str) -> List[Dict[str, Any]]:
    """Expose CROSS_FUNCTION_PRE_SPLIT_LEAKAGE & IMMORTAL_TIME_SURVIVAL_BIAS for audit-code."""
    dummy_counts: Dict[str, Set[int]] = {}
    lines = text.splitlines()
    raw = _audit_python_ast_lineage(path, text, lines, dummy_counts)
    out: List[Dict[str, Any]] = []
    for f in raw:
        if f.get("rule") in {"CROSS_FUNCTION_PRE_SPLIT_LEAKAGE", "IMMORTAL_TIME_SURVIVAL_BIAS"}:
            out.append({**f, "file": str(path)})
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
    for rf in r_findings:
        if rf.get("rule") in {"CROSS_FUNCTION_PRE_SPLIT_LEAKAGE", "IMMORTAL_TIME_SURVIVAL_BIAS"}:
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
