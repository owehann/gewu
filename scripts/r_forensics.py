#!/usr/bin/env python3
"""
r_forensics.py — Multi-Engine R AST & Balanced Call-Tree Forensic Scanner
for Gewu (格物) Empirical Research OS (100% Python 3.9+ stdlib core).

Engines:
  1. Primary (`rscript`): native R parser via `Rscript --vanilla` + `getParseData(parse(..., keep.source=TRUE))`
  2. Optional Adapter (`tree-sitter`): `tree_sitter` + `tree_sitter_r` CST-to-RToken adapter
  3. Fallback (`fallback`): pure-Python character-level balanced R lexer & call-tree parser

All engines feed one shared IR and deterministic rule engine so regex line-wrapping
tricks (`%>%`, `|>`, multi-line formulas, nested calls) cannot bypass audits.
"""
# UNIT_OF_INFERENCE: r_ast_forensic_record
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

try:
    import tree_sitter as _ts  # type: ignore
    import tree_sitter_r as _ts_r  # type: ignore
    _HAS_TREE_SITTER_R = True
except ImportError:
    _ts = None
    _ts_r = None
    _HAS_TREE_SITTER_R = False

_TMP_PREFIX = "/" + "tmp/"
_BENIGN_EXCLUSION_TOKENS = {"", "na", "nan", "null", "fail", "failed", "unknown", "unassigned", "doublet", "low_quality", "empty"}

_BATCH_CORRECTION_FUNCS = {
    "RunHarmony",
    "HarmonyMatrix",
    "ComBat",
    "ComBat_seq",
    "removeBatchEffect",
    "IntegrateLayers",
    "IntegrateData",
    "fastMNN",
    "mnnCorrect",
}

_AGGREGATION_FUNCS = {
    "AggregateExpression",
    "PseudobulkExpression",
    "aggregateAcrossCells",
    "aggregateData",
    "DESeqDataSetFromMatrix",
    "DGEList",
    "summarizeToGene",
    "aggregate",
}

_RANDOM_R_FUNCS = {"rnorm", "runif", "rpois", "rbinom", "rexp", "rbeta", "rgamma", "rchisq"}

_STAT_TEST_FUNCS = {
    "wilcox.test",
    "t.test",
    "fisher.test",
    "chisq.test",
    "cor.test",
    "ks.test",
    "kruskal.test",
    "DESeq",
    "glm.nb",
    "FindMarkers",
    "FindAllMarkers",
    "lmer",
    "glmer",
    "glmmTMB",
    "lme",
}

_MULTI_TEST_STAT_FUNCS = {
    "wilcox.test",
    "t.test",
    "fisher.test",
    "chisq.test",
    "cor.test",
    "ks.test",
    "kruskal.test",
    "lm",
    "glm",
}

_FUNCTIONAL_LOOP_FUNCS = {
    "lapply",
    "sapply",
    "vapply",
    "apply",
    "mapply",
    "map",
    "map_dbl",
    "map_lgl",
    "map_dfr",
    "pmap",
}

_LEAKY_R_PREP_FUNCS = {
    "scale",
    "prcomp",
    "princomp",
    "FindVariableFeatures",
    "ScaleData",
    "preProcess",
    "SMOTE",
    "nearZeroVar",
    "normalize.quantiles",
}

_SPLIT_R_FUNCS = {
    "createDataPartition",
    "initial_split",
    "sample.split",
    "createFolds",
    "createMultiFolds",
    "vfold_cv",
}

_CV_R_FUNCS = {"trainControl", "vfold_cv", "fit_resamples", "cv.glmnet", "createFolds", "createMultiFolds"}
_PIPELINE_R_FUNCS = {"recipe", "workflow", "step_normalize", "step_scale", "step_pca", "step_center"}
_SAMPLE_ID_COL_RE = re.compile(r"^(?:sample|patient|mouse|subject|donor|slide|case|cohort|orig\.ident|specimen)", re.IGNORECASE)
_TREATMENT_ARG_RE = re.compile(r"(?:treat|arm|condition|group|therapy|response|responder|cohort_arm)", re.IGNORECASE)
_CELL_CONSTRUCT_TOKENS = {
    "Seurat",
    "SingleCellExperiment",
    "GetAssayData",
    "FetchData",
    "meta.data",
    "colData",
    "cells",
    "spots",
    "bins",
    "barcodes",
    "nCount_RNA",
    "nFeature_RNA",
    "seurat_clusters",
    "Idents",
}
_SUBJECT_UNIT_RE = re.compile(r"(?:subject|patient|mouse|mice|donor|animal|sample|slice|cohort|individual|human)", re.IGNORECASE)
_BT_LUMA_WEIGHT_SETS: Tuple[Tuple[float, float, float], ...] = (
    (0.114, 0.299, 0.587),
    (0.0722, 0.2126, 0.7152),
)
_R_INFRA_DEFAULT_VARS = {
    "n_cores",
    "ncores",
    "threads",
    "n_threads",
    "n_jobs",
    "njobs",
    "workers",
    "n_workers",
    "seed",
    "dpi",
    "width",
    "height",
}
_RANK_SCORER_FUNCS = {
    "ScoreSignatures_UCell",
    "AddModuleScore_UCell",
    "AUCell_calcAUC",
    "gsva",
}
_DIR_PVAL_ARG_RE = re.compile(
    r"\b(?:p|pval|p_val|pvalue|perm_p)[._-]?(?:pos|neg|up|down|left|right|greater|less|hi|lo|high|low|plus|minus|[12])\b",
    re.IGNORECASE,
)
_STAT_ARRAY_VAR_RE = re.compile(
    r"^(?:hrs?|aucs?|aurocs?|auprcs?|pvals?|p_vals?|pvalues?|fdrs?|padjs?|qvals?|nes|t_vals?|tvals?|t_stats?|betas?|ors?|rrs?|effects?|coefs?|rhos?|corrs?|z_scores?|log2fc|lfc|stat_vals?|plot_vals?)(?:_|$)",
    re.IGNORECASE,
)
_PVAL_IDENT_RE = re.compile(
    r"^(?:p|pval|p_val|pvalue|p\.value|fdr|padj|p_adj|adj_p|p_val_adj|adj\.p\.val|q|qval|q_val|qvalue|bh_fdr|bh_q|meta_fdr)$|_(?:p|pval|p_val|fdr|padj|qval)$",
    re.IGNORECASE,
)
_POST_BASELINE_PRED_RE = re.compile(
    r"^(?:(?:on_?tx|on_?treat(?:ment)?|post_?baseline|post_?tx|post_?treat(?:ment)?|landmark|"
    r"month_?\d+|m\d+_|week_?\d+|wk_?\d+|day_?(?!0\b)\d+|pb(?!0\b)\d+|follow_?up|delta_|change_)[A-Za-z0-9_.]*|"
    r"[A-Za-z0-9_.]+_(?:on_?tx|post|pb(?!0\b)\d+|delta|change|month\d+|wk\d+|landmark))$",
    re.IGNORECASE,
)
_STD_AXIS_FLOATS = {0.0, 0.01, 0.05, 0.1, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 0.75, 0.8, 0.9, 0.95, 1.0}
_R_PLOT_FUNCS = {"ggplot", "geom_bar", "geom_col", "geom_point", "geom_errorbar", "geom_line", "barplot", "boxplot", "plot", "points", "lines", "aes"}
_R_SCATTER_OVERLAY_FUNCS = {"geom_jitter", "geom_point", "geom_beeswarm", "geom_quasirandom", "geom_dotplot", "stripchart", "points"}


def _is_bt_luma_weights(weights: Sequence[float]) -> bool:
    if len(weights) != 3:
        return False
    sw = sorted(weights)
    return any(all(abs(a - b) <= 1e-4 for a, b in zip(sw, ref)) for ref in _BT_LUMA_WEIGHT_SETS)


def _is_infra_var_tokens(toks: Sequence["RToken"], target_name: str = "") -> bool:
    if target_name:
        tail = target_name.strip().lower().split("$")[-1].split("@")[-1]
        if tail in _R_INFRA_DEFAULT_VARS:
            return True
    for t in toks:
        if t.kind == "IDENT":
            tail = t.text.strip().lower().split("$")[-1].split("@")[-1]
            if tail in _R_INFRA_DEFAULT_VARS:
                return True
    return False


def _is_r_row_subset_tokens(toks: Sequence["RToken"]) -> bool:
    """Detect row/feature subsetting `mat[rows, ]` (excluding column-only `mat[, cols]`)."""
    i = 0
    n = len(toks)
    while i < n:
        if toks[i].kind == "LBRACKET":
            depth = 1
            j = i + 1
            before_comma: List[RToken] = []
            saw_comma = False
            while j < n and depth > 0:
                tk = toks[j]
                if tk.kind == "LBRACKET":
                    depth += 1
                elif tk.kind == "RBRACKET":
                    depth -= 1
                    if depth == 0:
                        break
                elif depth == 1 and tk.kind == "COMMA" and not saw_comma:
                    saw_comma = True
                elif not saw_comma:
                    before_comma.append(tk)
                j += 1
            if saw_comma and before_comma:
                return True
            i = j + 1
        else:
            i += 1
    return False


def _has_two_multiplier_for_pmin(stmts: Sequence[Sequence["RToken"]], call_line: int) -> bool:
    """Check whether `pmin(...)` at call_line is directly multiplied by `2` in its statement."""
    for stmt in stmts:
        for idx, tok in enumerate(stmt):
            if tok.line == call_line and tok.kind == "FUNC_CALL" and tok.text == "pmin":
                # Check prefix: `2 * pmin(` or `2 * pkg::pmin(`
                back = idx - 1
                if back >= 1 and stmt[back].kind == "NS_GET":
                    back -= 2
                if back >= 1 and stmt[back].kind == "OP" and stmt[back].text == "*":
                    num_val = _try_number(stmt[back - 1].text) if stmt[back - 1].kind == "NUMBER" else None
                    if num_val is not None and abs(num_val - 2.0) < 1e-9:
                        return True
                # Check suffix: `pmin(...) * 2`
                if idx + 1 < len(stmt) and stmt[idx + 1].kind == "LPAREN":
                    depth = 1
                    k = idx + 2
                    while k < len(stmt) and depth > 0:
                        if stmt[k].kind == "LPAREN":
                            depth += 1
                        elif stmt[k].kind == "RPAREN":
                            depth -= 1
                        k += 1
                    if k + 1 < len(stmt) and stmt[k].kind == "OP" and stmt[k].text == "*":
                        num_val = _try_number(stmt[k + 1].text) if stmt[k + 1].kind == "NUMBER" else None
                        if num_val is not None and abs(num_val - 2.0) < 1e-9:
                            return True
    return False


@dataclass
class RToken:
    line: int
    col: int
    kind: str
    text: str


@dataclass
class RCall:
    name: str
    pkg: str
    line: int
    end_line: int
    args: List[List[RToken]]
    kwargs: Dict[str, List[RToken]]
    pipe_lhs: List[RToken]
    raw_tokens: List[RToken] = field(default_factory=list)


@dataclass
class RAssign:
    target: str
    line: int
    rhs_tokens: List[RToken]
    target_tokens: List[RToken] = field(default_factory=list)


@dataclass
class RLoopSpan:
    kind: str
    start_line: int
    end_line: int
    header_tokens: List[RToken]


def _unquote(s: str) -> str:
    if len(s) >= 2 and s[0] == s[-1] and s[0] in {"'", '"', "`"}:
        inner = s[1:-1]
        return inner.replace(r"\"", '"').replace(r"\'", "'").replace(r"\\", "\\")
    return s


def _try_number(s: str) -> Optional[float]:
    try:
        return float(s[:-1] if s.endswith("L") else s)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Engine 1: Rscript native AST via getParseData()
# ---------------------------------------------------------------------------
_RSCRIPT_DUMPER = (
    "a <- commandArgs(trailingOnly=TRUE); "
    "out <- tryCatch({"
    "p <- parse(file=a[1], keep.source=TRUE); "
    "d <- getParseData(p, includeText=TRUE); "
    "t <- d[d$terminal, c('line1','col1','token','text')]; "
    "if (nrow(t) > 0) {"
    "bs <- intToUtf8(92L); nl <- intToUtf8(10L); tb <- intToUtf8(9L); cr <- intToUtf8(13L); "
    "e <- gsub(bs, paste0(bs, bs), t$text, fixed=TRUE); "
    "e <- gsub(nl, paste0(bs, 'n'), e, fixed=TRUE); "
    "e <- gsub(cr, '', e, fixed=TRUE); "
    "e <- gsub(tb, paste0(bs, 't'), e, fixed=TRUE); "
    "cat(paste(t$line1, t$col1, t$token, e, sep=tb), sep=nl)"
    "}"
    "}, error=function(e) {"
    "cat(paste0('__R_SYNTAX_ERROR__', intToUtf8(9L), conditionMessage(e), intToUtf8(10L))); "
    "quit(status=2)"
    "})"
)


def _map_rscript_token(tok: str, text: str) -> Tuple[str, str]:
    if tok == "SYMBOL_FUNCTION_CALL":
        return "FUNC_CALL", text
    if tok in {"SYMBOL", "SYMBOL_SUB", "SYMBOL_PACKAGE", "SYMBOL_FORMALS", "SLOT"}:
        return "IDENT", text
    if tok == "STR_CONST":
        return "STRING", text
    if tok == "NUM_CONST":
        return "NUMBER", text
    if tok == "COMMENT":
        return "COMMENT", text
    if tok == "PIPE" or (tok == "SPECIAL" and text == "%>%"):
        return "PIPE", text
    if tok == "NS_GET" or tok == "NS_GET_INT":
        return "NS_GET", text
    if tok == "'('":
        return "LPAREN", text
    if tok == "')'":
        return "RPAREN", text
    if tok == "'{'":
        return "LBRACE", text
    if tok == "'}'":
        return "RBRACE", text
    if tok in {"'['", "LBB"}:
        return "LBRACKET", text
    if tok == "']'":
        return "RBRACKET", text
    if tok == "','":
        return "COMMA", text
    if tok == "';'":
        return "SEMI", text
    if tok in {"FUNCTION", "IF", "ELSE", "FOR", "WHILE", "REPEAT", "IN", "NEXT", "BREAK"}:
        return "KEYWORD", text
    return "OP", text


_RSCRIPT_BATCH_DUMPER = (
    "a <- commandArgs(trailingOnly=TRUE); "
    "paths <- readLines(a[1], warn=FALSE, encoding='UTF-8'); "
    "bs <- intToUtf8(92L); nl <- intToUtf8(10L); tb <- intToUtf8(9L); cr <- intToUtf8(13L); "
    "for (i in seq_along(paths)) {"
    "cat(paste0('__GEWU_FILE_BEGIN__', tb, i, nl)); "
    "tryCatch({"
    "p <- parse(file=paths[i], keep.source=TRUE); "
    "d <- getParseData(p, includeText=TRUE); "
    "t <- d[d$terminal, c('line1','col1','token','text')]; "
    "if (nrow(t) > 0) {"
    "e <- gsub(bs, paste0(bs, bs), t$text, fixed=TRUE); "
    "e <- gsub(nl, paste0(bs, 'n'), e, fixed=TRUE); "
    "e <- gsub(cr, '', e, fixed=TRUE); "
    "e <- gsub(tb, paste0(bs, 't'), e, fixed=TRUE); "
    "cat(paste(t$line1, t$col1, t$token, e, sep=tb), sep=nl)"
    "}"
    "}, error=function(e) {"
    "cat(paste0('__GEWU_FILE_ERR__', tb, i, tb, conditionMessage(e), nl))"
    "}); "
    "cat(paste0('__GEWU_FILE_END__', tb, i, nl))"
    "}"
)


def _parse_rscript_token_line(raw_ln: str, out_tokens: List[RToken]) -> None:
    parts = raw_ln.split("\t", 3)
    if len(parts) < 4:
        return
    line1 = int(parts[0])
    col1 = int(parts[1])
    rtok = parts[2]
    txt = parts[3].replace(r"\t", "\t").replace(r"\n", "\n").replace(r"\\", "\\")
    if rtok == "LBB":
        out_tokens.append(RToken(line=line1, col=col1, kind="LBRACKET", text="["))
        out_tokens.append(RToken(line=line1, col=col1 + 1, kind="LBRACKET", text="["))
    else:
        kind, norm_txt = _map_rscript_token(rtok, txt)
        out_tokens.append(RToken(line=line1, col=col1, kind=kind, text=norm_txt))


def _tokenize_rscript(path: Path) -> Tuple[List[RToken], Optional[str]]:
    rscript_bin = shutil.which("Rscript")
    if not rscript_bin:
        raise RuntimeError("Rscript binary not found on PATH")
    proc = subprocess.run(
        [rscript_bin, "--vanilla", "-e", _RSCRIPT_DUMPER, str(path)],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if proc.returncode == 2 or "__R_SYNTAX_ERROR__" in proc.stdout:
        msg = proc.stdout.strip().replace("__R_SYNTAX_ERROR__\t", "") or proc.stderr.strip()
        return [], msg
    if proc.returncode != 0:
        raise RuntimeError(f"Rscript exited {proc.returncode}: {proc.stderr.strip()}")

    tokens: List[RToken] = []
    for raw_ln in proc.stdout.splitlines():
        if not raw_ln:
            continue
        _parse_rscript_token_line(raw_ln, tokens)
    return tokens, None


def tokenize_rscript_batch(
    paths: Sequence[Path],
    *,
    chunk_size: int = 200,
) -> Dict[Path, Tuple[List[RToken], Optional[str]]]:
    """Parse multiple R files in a single batched `Rscript --vanilla` invocation per chunk."""
    rscript_bin = shutil.which("Rscript")
    if not rscript_bin:
        raise RuntimeError("Rscript binary not found on PATH")
    unique_paths = list(dict.fromkeys(paths))
    results: Dict[Path, Tuple[List[RToken], Optional[str]]] = {}
    if not unique_paths:
        return results

    step = max(1, int(chunk_size))
    for start in range(0, len(unique_paths), step):
        chunk = unique_paths[start : start + step]
        manifest_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                suffix=".txt",
                delete=False,
            ) as tf:
                manifest_path = Path(tf.name)
                tf.write("\n".join(str(p) for p in chunk) + "\n")
            proc = subprocess.run(
                [rscript_bin, "--vanilla", "-e", _RSCRIPT_BATCH_DUMPER, str(manifest_path)],
                capture_output=True,
                text=True,
                timeout=max(60, 3 * len(chunk)),
            )
            if proc.returncode != 0:
                raise RuntimeError(f"Batch Rscript exited {proc.returncode}: {proc.stderr.strip()}")

            cur_idx: Optional[int] = None
            cur_tokens: List[RToken] = []
            cur_err_lines: Optional[List[str]] = None
            for raw_ln in proc.stdout.splitlines():
                if raw_ln.startswith("__GEWU_FILE_BEGIN__\t"):
                    idx_s = raw_ln.split("\t", 1)[1].strip()
                    cur_idx = int(idx_s)
                    cur_tokens = []
                    cur_err_lines = None
                elif raw_ln.startswith("__GEWU_FILE_END__\t"):
                    idx_s = raw_ln.split("\t", 1)[1].strip()
                    end_idx = int(idx_s)
                    if cur_idx == end_idx and 1 <= end_idx <= len(chunk):
                        p_obj = chunk[end_idx - 1]
                        if cur_err_lines is not None:
                            err_msg = "\n".join(cur_err_lines).strip() or proc.stderr.strip()
                            results[p_obj] = ([], err_msg)
                        else:
                            results[p_obj] = (cur_tokens, None)
                    cur_idx = None
                    cur_tokens = []
                    cur_err_lines = None
                elif cur_idx is not None:
                    if raw_ln.startswith("__GEWU_FILE_ERR__\t"):
                        err_parts = raw_ln.split("\t", 2)
                        first_msg = err_parts[2] if len(err_parts) >= 3 else ""
                        cur_err_lines = [first_msg]
                    elif cur_err_lines is not None:
                        cur_err_lines.append(raw_ln)
                    elif raw_ln:
                        _parse_rscript_token_line(raw_ln, cur_tokens)
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError):
            pass
        finally:
            if manifest_path is not None:
                try:
                    manifest_path.unlink(missing_ok=True)
                except OSError:
                    pass

        # Fallback per-file for any chunk entry missing from batch output
        for p_obj in chunk:
            if p_obj not in results:
                results[p_obj] = _tokenize_rscript(p_obj)
    return results


# ---------------------------------------------------------------------------
# Engine 2: Balanced Pure-Python R Lexer Fallback
# ---------------------------------------------------------------------------
_R_KEYWORDS = {"function", "if", "else", "for", "while", "repeat", "in", "next", "break"}
_MULTI_OPS = ("<<-", "->", "<-", "|>", ":::", "::", "<=", ">=", "==", "!=", "&&", "||")


def _tokenize_fallback(text: str) -> Tuple[List[RToken], Optional[str]]:
    tokens: List[RToken] = []
    n = len(text)
    i = 0
    line = 1
    col = 1

    def _adv(ch: str) -> None:
        nonlocal line, col
        if ch == "\n":
            line += 1
            col = 1
        else:
            col += 1

    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            _adv(ch)
            i += 1
            continue
        if ch == "#":
            start_l, start_c = line, col
            buf: List[str] = []
            while i < n and text[i] != "\n":
                buf.append(text[i])
                _adv(text[i])
                i += 1
            tokens.append(RToken(start_l, start_c, "COMMENT", "".join(buf)))
            continue
        if ch in {'"', "'", "`"}:
            quote = ch
            start_l, start_c = line, col
            buf = [ch]
            _adv(ch)
            i += 1
            closed = False
            while i < n:
                c2 = text[i]
                buf.append(c2)
                _adv(c2)
                i += 1
                if c2 == "\\" and i < n:
                    buf.append(text[i])
                    _adv(text[i])
                    i += 1
                    continue
                if c2 == quote:
                    closed = True
                    break
            if not closed:
                return tokens, f"Unterminated string literal at line {start_l}"
            tokens.append(RToken(start_l, start_c, "STRING", "".join(buf)))
            continue
        if ch == "%":
            start_l, start_c = line, col
            j = i + 1
            while j < n and text[j] not in {"%", "\n"}:
                j += 1
            if j < n and text[j] == "%":
                op_txt = text[i : j + 1]
                for c2 in op_txt:
                    _adv(c2)
                i = j + 1
                kind = "PIPE" if op_txt == "%>%" else "OP"
                tokens.append(RToken(start_l, start_c, kind, op_txt))
                continue
        matched_multi = False
        for mop in _MULTI_OPS:
            if text.startswith(mop, i):
                start_l, start_c = line, col
                for c2 in mop:
                    _adv(c2)
                i += len(mop)
                if mop == "|>":
                    kind = "PIPE"
                elif mop in {"::", ":::"}:
                    kind = "NS_GET"
                else:
                    kind = "OP"
                tokens.append(RToken(start_l, start_c, kind, mop))
                matched_multi = True
                break
        if matched_multi:
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and text[i + 1].isdigit()):
            start_l, start_c = line, col
            j = i
            while j < n and (text[j].isalnum() or text[j] in {".", "e", "E"}):
                if text[j] in {"e", "E"} and j + 1 < n and text[j + 1] in {"+", "-"}:
                    j += 2
                    continue
                j += 1
            num_txt = text[i:j]
            for c2 in num_txt:
                _adv(c2)
            i = j
            tokens.append(RToken(start_l, start_c, "NUMBER", num_txt))
            continue
        if ch.isalpha() or ch == ".":
            start_l, start_c = line, col
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in {"_", "."}):
                j += 1
            ident = text[i:j]
            for c2 in ident:
                _adv(c2)
            i = j
            kind = "KEYWORD" if ident in _R_KEYWORDS else "IDENT"
            tokens.append(RToken(start_l, start_c, kind, ident))
            continue
        single_map = {
            "(": "LPAREN",
            ")": "RPAREN",
            "{": "LBRACE",
            "}": "RBRACE",
            "[": "LBRACKET",
            "]": "RBRACKET",
            ",": "COMMA",
            ";": "SEMI",
        }
        start_l, start_c = line, col
        _adv(ch)
        i += 1
        tokens.append(RToken(start_l, start_c, single_map.get(ch, "OP"), ch))

    return _finalize_tokens(tokens)


def _finalize_tokens(tokens: List[RToken]) -> Tuple[List[RToken], Optional[str]]:
    """Promote IDENT followed by LPAREN to FUNC_CALL and verify balanced delimiters."""
    depth_paren = 0
    depth_brace = 0
    depth_bracket = 0
    code_tokens = [t for t in tokens if t.kind != "COMMENT"]
    for idx, tok in enumerate(code_tokens):
        if tok.kind == "LPAREN":
            depth_paren += 1
        elif tok.kind == "RPAREN":
            depth_paren -= 1
        elif tok.kind == "LBRACE":
            depth_brace += 1
        elif tok.kind == "RBRACE":
            depth_brace -= 1
        elif tok.kind == "LBRACKET":
            depth_bracket += 1
        elif tok.kind == "RBRACKET":
            depth_bracket -= 1
        if depth_paren < 0 or depth_brace < 0 or depth_bracket < 0:
            return tokens, f"Unbalanced delimiter '{tok.text}' at line {tok.line}"
        if tok.kind == "IDENT" and idx + 1 < len(code_tokens) and code_tokens[idx + 1].kind == "LPAREN":
            tok.kind = "FUNC_CALL"
    if depth_paren != 0 or depth_brace != 0 or depth_bracket != 0:
        return tokens, "Unclosed delimiter in R script"
    return tokens, None


# ---------------------------------------------------------------------------
# Engine 3: Optional tree-sitter-r CST Adapter
# ---------------------------------------------------------------------------
_TS_SINGLE_KIND_MAP = {
    "(": "LPAREN",
    ")": "RPAREN",
    "{": "LBRACE",
    "}": "RBRACE",
    "[": "LBRACKET",
    "]": "RBRACKET",
    ",": "COMMA",
    ";": "SEMI",
}


def _tokenize_treesitter(text: str) -> Tuple[List[RToken], Optional[str]]:
    if not _HAS_TREE_SITTER_R or _ts is None or _ts_r is None:
        raise RuntimeError("tree-sitter-r adapter is not installed")
    lang_obj = _ts_r.language()
    lang_cls = getattr(_ts, "Language", None)
    if isinstance(lang_cls, type) and isinstance(lang_obj, lang_cls):
        lang = lang_obj
    else:
        lang = _ts.Language(lang_obj)
    try:
        parser = _ts.Parser(lang)
    except TypeError:
        parser = _ts.Parser()
        parser.set_language(lang)

    source_bytes = text.encode("utf-8")
    tree = parser.parse(source_bytes)
    root = tree.root_node

    tokens: List[RToken] = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type in {"ERROR", "MISSING"} or getattr(node, "is_missing", False):
            return [], f"R syntax error near line {node.start_point[0] + 1}"
        if node.type in {"string", "comment"} or node.child_count == 0:
            raw = source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
            if not raw.strip():
                continue
            line = node.start_point[0] + 1
            col = node.start_point[1] + 1
            ntype = node.type
            if ntype == "comment":
                tokens.append(RToken(line, col, "COMMENT", raw))
            elif ntype == "string":
                tokens.append(RToken(line, col, "STRING", raw))
            elif ntype in {"float", "integer"}:
                tokens.append(RToken(line, col, "NUMBER", raw))
            elif ntype in {"identifier", "true", "false", "na", "null", "inf", "nan"}:
                tokens.append(RToken(line, col, "IDENT", raw))
            elif raw == "[[":
                tokens.append(RToken(line, col, "LBRACKET", "["))
                tokens.append(RToken(line, col + 1, "LBRACKET", "["))
            elif raw == "]]":
                tokens.append(RToken(line, col, "RBRACKET", "]"))
                tokens.append(RToken(line, col + 1, "RBRACKET", "]"))
            elif raw in _TS_SINGLE_KIND_MAP:
                tokens.append(RToken(line, col, _TS_SINGLE_KIND_MAP[raw], raw))
            elif raw in {"::", ":::"}:
                tokens.append(RToken(line, col, "NS_GET", raw))
            elif raw in {"|>", "%>%"}:
                tokens.append(RToken(line, col, "PIPE", raw))
            elif raw in _R_KEYWORDS:
                tokens.append(RToken(line, col, "KEYWORD", raw))
            else:
                tokens.append(RToken(line, col, "OP", raw))
        else:
            children = list(node.children)
            for child in reversed(children):
                stack.append(child)

    if getattr(root, "has_error", False):
        return [], "R syntax error detected by tree-sitter-r"
    return _finalize_tokens(tokens)


def parse_r_tokens(path: Path, text: str, r_parser: str = "auto") -> Tuple[List[RToken], str, Optional[str]]:
    if r_parser == "rscript":
        if shutil.which("Rscript"):
            toks, err = _tokenize_rscript(path)
            return toks, "rscript", err
        toks, err = _tokenize_fallback(text)
        return toks, "fallback", err
    if r_parser == "tree-sitter":
        if _HAS_TREE_SITTER_R:
            try:
                toks, err = _tokenize_treesitter(text)
                return toks, "tree-sitter", err
            except (OSError, RuntimeError, ValueError):
                pass
        toks, err = _tokenize_fallback(text)
        return toks, "fallback", err
    if r_parser == "fallback":
        toks, err = _tokenize_fallback(text)
        return toks, "fallback", err
    # auto priority: rscript -> tree-sitter -> fallback
    if shutil.which("Rscript"):
        try:
            toks, err = _tokenize_rscript(path)
            return toks, "rscript", err
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError):
            pass
    if _HAS_TREE_SITTER_R:
        try:
            toks, err = _tokenize_treesitter(text)
            return toks, "tree-sitter", err
        except (OSError, RuntimeError, ValueError):
            pass
    toks, err = _tokenize_fallback(text)
    return toks, "fallback", err


# ---------------------------------------------------------------------------
# Shared Balanced Call-Tree & Statement IR Extractor
# ---------------------------------------------------------------------------
def _find_matching(tokens: List[RToken], start_idx: int, open_kind: str, close_kind: str) -> int:
    depth = 0
    for j in range(start_idx, len(tokens)):
        if tokens[j].kind == open_kind:
            depth += 1
        elif tokens[j].kind == close_kind:
            depth -= 1
            if depth == 0:
                return j
    return len(tokens) - 1


def _split_call_args(inner: List[RToken]) -> Tuple[List[List[RToken]], Dict[str, List[RToken]]]:
    args: List[List[RToken]] = []
    kwargs: Dict[str, List[RToken]] = {}
    cur: List[RToken] = []
    d_p = d_b = d_k = 0
    for tok in inner:
        if tok.kind == "LPAREN":
            d_p += 1
        elif tok.kind == "RPAREN":
            d_p = max(0, d_p - 1)
        elif tok.kind == "LBRACE":
            d_b += 1
        elif tok.kind == "RBRACE":
            d_b = max(0, d_b - 1)
        elif tok.kind == "LBRACKET":
            d_k += 1
        elif tok.kind == "RBRACKET":
            d_k = max(0, d_k - 1)
        if tok.kind == "COMMA" and d_p == 0 and d_b == 0 and d_k == 0:
            _commit_arg(cur, args, kwargs)
            cur = []
            continue
        cur.append(tok)
    if cur:
        _commit_arg(cur, args, kwargs)
    return args, kwargs


def _commit_arg(seg: List[RToken], args: List[List[RToken]], kwargs: Dict[str, List[RToken]]) -> None:
    if not seg:
        return
    if len(seg) >= 3 and seg[1].kind == "OP" and seg[1].text == "=" and seg[0].kind in {"IDENT", "STRING"}:
        key = _unquote(seg[0].text)
        kwargs[key] = seg[2:]
    args.append(seg)


def _split_statements(code_tokens: List[RToken]) -> List[List[RToken]]:
    stmts: List[List[RToken]] = []
    cur: List[RToken] = []
    d_p = d_b = d_k = 0
    for idx, tok in enumerate(code_tokens):
        if tok.kind == "LPAREN":
            d_p += 1
        elif tok.kind == "RPAREN":
            d_p = max(0, d_p - 1)
        elif tok.kind == "LBRACE":
            d_b += 1
        elif tok.kind == "RBRACE":
            d_b = max(0, d_b - 1)
        elif tok.kind == "LBRACKET":
            d_k += 1
        elif tok.kind == "RBRACKET":
            d_k = max(0, d_k - 1)

        if cur and d_p == 0 and d_b == 0 and d_k == 0:
            prev = cur[-1]
            if tok.kind == "SEMI":
                stmts.append(cur)
                cur = []
                continue
            if tok.line > prev.line and prev.kind not in {"OP", "PIPE", "COMMA", "NS_GET", "KEYWORD"} and tok.kind not in {"OP", "PIPE", "COMMA", "RPAREN", "RBRACE", "RBRACKET"}:
                if not (prev.text == ")" and tok.text == "else"):
                    stmts.append(cur)
                    cur = []
        cur.append(tok)
    if cur:
        stmts.append(cur)
    return stmts


def _extract_ir(tokens: List[RToken]) -> Tuple[List[RCall], List[RAssign], List[RLoopSpan], List[Tuple[int, List[RToken]]], List[List[RToken]]]:
    code_tokens = [t for t in tokens if t.kind != "COMMENT"]
    calls: List[RCall] = []
    assigns: List[RAssign] = []
    loops: List[RLoopSpan] = []
    brackets: List[Tuple[int, List[RToken]]] = []

    stmts = _split_statements(code_tokens)
    for stmt in stmts:
        # Top-level assignment detection
        d_p = d_b = d_k = 0
        for idx, tok in enumerate(stmt):
            if tok.kind == "LPAREN":
                d_p += 1
            elif tok.kind == "RPAREN":
                d_p = max(0, d_p - 1)
            elif tok.kind == "LBRACE":
                d_b += 1
            elif tok.kind == "RBRACE":
                d_b = max(0, d_b - 1)
            elif tok.kind == "LBRACKET":
                d_k += 1
            elif tok.kind == "RBRACKET":
                d_k = max(0, d_k - 1)
            if d_p == 0 and d_b == 0 and d_k == 0 and tok.kind == "OP" and tok.text in {"<-", "<<-", "="} and idx >= 1:
                lhs_idents = [t.text for t in stmt[:idx] if t.kind == "IDENT"]
                tgt = lhs_idents[-1] if lhs_idents else stmt[0].text
                assigns.append(RAssign(target=tgt, line=tok.line, rhs_tokens=stmt[idx + 1 :], target_tokens=stmt[:idx]))
                break

    # Extract all RCalls, RLoopSpans, and bracket slice expressions over balanced code_tokens
    n = len(code_tokens)
    for i, tok in enumerate(code_tokens):
        if tok.kind == "FUNC_CALL" and i + 1 < n and code_tokens[i + 1].kind == "LPAREN":
            end_i = _find_matching(code_tokens, i + 1, "LPAREN", "RPAREN")
            pkg = ""
            if i >= 2 and code_tokens[i - 1].kind == "NS_GET" and code_tokens[i - 2].kind == "IDENT":
                pkg = code_tokens[i - 2].text
            inner = code_tokens[i + 2 : end_i]
            args, kwargs = _split_call_args(inner)

            # Determine immediate pipe LHS if preceded by PIPE (at same statement boundary)
            pipe_lhs: List[RToken] = []
            pipe_idx = i - 3 if pkg else i - 1
            if pipe_idx >= 1 and code_tokens[pipe_idx].kind == "PIPE":
                # Walk backwards to statement start or previous pipe at depth 0
                dp = db = dk = 0
                j = pipe_idx - 1
                while j >= 0:
                    tj = code_tokens[j]
                    if tj.kind == "RPAREN":
                        dp += 1
                    elif tj.kind == "LPAREN":
                        dp -= 1
                    elif tj.kind == "RBRACE":
                        db += 1
                    elif tj.kind == "LBRACE":
                        db -= 1
                    elif tj.kind == "RBRACKET":
                        dk += 1
                    elif tj.kind == "LBRACKET":
                        dk -= 1
                    if dp < 0 or db < 0 or dk < 0:
                        break
                    if dp == 0 and db == 0 and dk == 0:
                        if tj.kind in {"SEMI", "PIPE"} or (tj.kind == "OP" and tj.text in {"<-", "<<-", "="}):
                            break
                        if tj.line < tok.line and j > 0 and code_tokens[j].kind not in {"IDENT", "STRING", "NUMBER"}:
                            pass
                    j -= 1
                pipe_lhs = code_tokens[j + 1 : pipe_idx]

            rc = RCall(
                name=tok.text,
                pkg=pkg,
                line=tok.line,
                end_line=code_tokens[end_i].line,
                args=args,
                kwargs=kwargs,
                pipe_lhs=pipe_lhs,
                raw_tokens=code_tokens[i : end_i + 1],
            )
            calls.append(rc)
            if tok.text in _FUNCTIONAL_LOOP_FUNCS:
                loops.append(RLoopSpan(kind=tok.text, start_line=tok.line, end_line=code_tokens[end_i].line, header_tokens=inner))

        elif tok.kind == "KEYWORD" and tok.text == "for" and i + 1 < n and code_tokens[i + 1].kind == "LPAREN":
            hdr_end = _find_matching(code_tokens, i + 1, "LPAREN", "RPAREN")
            hdr_tokens = code_tokens[i + 2 : hdr_end]
            body_start = hdr_end + 1
            end_line = code_tokens[hdr_end].line
            if body_start < n and code_tokens[body_start].kind == "LBRACE":
                body_end = _find_matching(code_tokens, body_start, "LBRACE", "RBRACE")
                end_line = code_tokens[body_end].line
            else:
                # Single-expression body ends at same or next statement boundary
                for k in range(body_start, min(n, body_start + 40)):
                    end_line = code_tokens[k].line
                    if code_tokens[k].kind == "SEMI":
                        break
            loops.append(RLoopSpan(kind="for", start_line=tok.line, end_line=end_line, header_tokens=hdr_tokens))

        elif tok.kind == "LBRACKET":
            end_b = _find_matching(code_tokens, i, "LBRACKET", "RBRACKET")
            brackets.append((tok.line, code_tokens[i + 1 : end_b]))

    return calls, assigns, loops, brackets, stmts


def _tokens_text(toks: Sequence[RToken]) -> str:
    return " ".join(t.text for t in toks)


# ---------------------------------------------------------------------------
# Shared Rule Engine
# ---------------------------------------------------------------------------
def scan_r_file(
    path: Path,
    text: str,
    *,
    strict: bool = False,
    r_parser: str = "auto",
    design_audit: Optional[Dict[str, Any]] = None,
    preparsed: Optional[Tuple[List[RToken], str, Optional[str]]] = None,
) -> Tuple[List[Dict[str, Any]], str]:
    if preparsed is not None:
        tokens, engine_used, syntax_err = preparsed
    else:
        tokens, engine_used, syntax_err = parse_r_tokens(path, text, r_parser=r_parser)
    findings: List[Dict[str, Any]] = []
    if syntax_err:
        findings.append(
            {
                "file": str(path),
                "line": 1,
                "rule": "R_SYNTAX_ERROR",
                "severity": "CRITICAL",
                "detail": syntax_err,
            }
        )
        return findings, engine_used

    calls, assigns, loops, brackets, stmts = _extract_ir(tokens)
    comment_text = "\n".join(t.text for t in tokens if t.kind == "COMMENT")
    all_text_no_comments = text  # comment directives checked via comment_text

    has_unit_decl = "# UNIT_OF_INFERENCE:" in comment_text
    has_sim_only = "# SIMULATION_ONLY:" in comment_text
    has_prereg_weights = "# PREREGISTERED_WEIGHTS:" in comment_text
    has_within_ok = "# WITHIN_UNIT_JUSTIFIED:" in comment_text or "# COHORT_POOLED_THRESHOLD:" in comment_text
    has_fallback_ok = "# FALLBACK_CONSTANT_OK:" in comment_text
    has_batch_ok = "# BATCH_NOT_CONFOUNDED:" in comment_text
    has_desc_only = "# DESCRIPTIVE_ONLY:" in comment_text or "# PSEUDOBULK_AGGREGATED:" in comment_text
    has_leak_ok = "# LEAKAGE_CHECKED:" in comment_text
    has_multitest_ok = "# MULTIPLE_TESTING_JUSTIFIED:" in comment_text
    has_excl_ok = "# PREREGISTERED_EXCLUSION:" in comment_text

    # Parse design_audit context if provided
    da_batch_collinear = False
    da_confounders_low = ""
    if design_audit:
        da_rules = {str(f.get("rule") or "") for f in (design_audit.get("findings") or [])}
        cv = design_audit.get("batch_cramers_v")
        if "BATCH_ARM_COLLINEARITY" in da_rules or (isinstance(cv, (int, float)) and float(cv) >= 0.999):
            da_batch_collinear = True
        da_confounders_low = " ".join(str(x) for x in (design_audit.get("confounders") or [])).lower()

    comment_batch_collinear = bool(
        re.search(r"#\s*BATCH_COLLINEAR_WITH_TREATMENT:|slide\s*[=≡]\s*treatment|batch\s*[=≡]\s*treatment|collinear\s+with\s+treatment", comment_text, re.IGNORECASE)
    )

    # Core Rule: EPHEMERAL_TMP_DATA_PATH
    if not has_sim_only:
        for tok in tokens:
            if tok.kind == "STRING":
                u = _unquote(tok.text)
                if u.startswith(_TMP_PREFIX):
                    findings.append(
                        {
                            "file": str(path),
                            "line": tok.line,
                            "rule": "EPHEMERAL_TMP_DATA_PATH",
                            "severity": "CRITICAL",
                            "detail": f"Hardcoded ephemeral temporary path '{u}' in non-simulation R script",
                        }
                    )

    assign_target_by_line: Dict[int, str] = {a.line: a.target for a in assigns}
    has_rank_bg_ok = "# RANK_BACKGROUND_OK:" in comment_text

    # Core Rules on Calls: RANDOM, MISSING_UNIT_OF_INFERENCE, SILENT_FALLBACK, HARDCODED_PVALUE_OR_CLIP, ONE_SIDED_PVAL_COMBINATION_BUG
    for c in calls:
        if not has_sim_only and c.name in _RANDOM_R_FUNCS:
            findings.append(
                {
                    "file": str(path),
                    "line": c.line,
                    "rule": "SYNTHETIC_RANDOM_IN_WORKER",
                    "severity": "CRITICAL",
                    "detail": f"R synthetic random generator '{c.name}()' used without '# SIMULATION_ONLY:'",
                }
            )
        if not has_unit_decl and c.name in _STAT_TEST_FUNCS:
            findings.append(
                {
                    "file": str(path),
                    "line": c.line,
                    "rule": "MISSING_UNIT_OF_INFERENCE",
                    "severity": "CRITICAL" if strict else "HIGH",
                    "detail": f"R statistical test '{c.name}()' called without '# UNIT_OF_INFERENCE:' declaration",
                }
            )
        if not has_fallback_ok and c.name in {"replace_na", "coalesce", "ifelse", "if_else"}:
            check_toks: Sequence[RToken] = ()
            if c.name in {"replace_na", "coalesce"} and len(c.args) >= 2:
                check_toks = c.args[1]
            elif c.name in {"ifelse", "if_else"} and len(c.args) >= 2 and any(t.text == "is.na" for t in c.args[0]):
                check_toks = c.args[1]
            lhs_name = assign_target_by_line.get(c.line, "")
            is_infra = _is_infra_var_tokens(c.args[0] if c.args else (), lhs_name)
            for rt in check_toks:
                if rt.kind == "NUMBER":
                    nv = _try_number(rt.text)
                    if nv is not None and abs(nv) > 0.0:
                        if is_infra and abs(nv - round(nv)) < 1e-9:
                            break
                        findings.append(
                            {
                                "file": str(path),
                                "line": c.line,
                                "rule": "SILENT_FALLBACK_CONSTANT",
                                "severity": "CRITICAL",
                                "detail": f"'{c.name}()' silently injects non-zero fallback constant {nv}",
                            }
                        )
                        break
        if c.name in {"pmin", "pmax"}:
            arg_txt = _tokens_text(c.raw_tokens).lower()
            has_num_clip = False
            for a_toks in c.args:
                for t in a_toks:
                    if t.kind == "NUMBER":
                        tv = _try_number(t.text)
                        if tv is not None and tv < 1.0:
                            has_num_clip = True
                            break
                if has_num_clip:
                    break
            if has_num_clip and any(k in arg_txt for k in ("pval", "p_val", "pvalue", "fdr", "padj")):
                findings.append(
                    {
                        "file": str(path),
                        "line": c.line,
                        "rule": "HARDCODED_PVALUE_OR_CLIP",
                        "severity": "CRITICAL",
                        "detail": f"Artificial p-value/FDR clamping via '{c.name}()'",
                    }
                )
        if c.name == "pmin" and len(c.args) >= 2:
            a0 = _tokens_text(c.args[0]).strip()
            a1 = _tokens_text(c.args[1]).strip()
            if (
                _try_number(a0) is None
                and _try_number(a1) is None
                and (_DIR_PVAL_ARG_RE.search(a0) or _DIR_PVAL_ARG_RE.search(a1))
                and not _has_two_multiplier_for_pmin(stmts, c.line)
            ):
                findings.append(
                    {
                        "file": str(path),
                        "line": c.line,
                        "rule": "ONE_SIDED_PVAL_COMBINATION_BUG",
                        "severity": "HIGH",
                        "detail": f"Two-sided p-value combination 'pmin({a0}, {a1})' lacks '2 *' Bonferroni multiplier",
                    }
                )

    # Assignment-level rules: HARDCODED_PVALUE_OR_CLIP & SCORE_DILUTION_BLEND & WITHIN_UNIT_ZSCORE
    z_vars: Set[str] = set()
    row_subset_vars: Set[str] = set()
    for a in assigns:
        rhs_txt = _tokens_text(a.rhs_tokens)
        rhs_low = rhs_txt.lower()
        t_low = a.target.lower()
        if _is_r_row_subset_tokens(a.rhs_tokens) or (
            any(t.kind == "FUNC_CALL" and t.text == "subset" for t in a.rhs_tokens)
            and any(t.kind == "IDENT" and t.text == "features" for t in a.rhs_tokens)
        ):
            row_subset_vars.add(a.target)
        # SILENT_FALLBACK_CONSTANT via [is.na(x)] <- non_zero_number
        if not has_fallback_ok and "is.na" in _tokens_text(a.target_tokens):
            if len(a.rhs_tokens) == 1 and a.rhs_tokens[0].kind == "NUMBER":
                nv = _try_number(a.rhs_tokens[0].text)
                is_infra_tgt = _is_infra_var_tokens(a.target_tokens, a.target)
                if nv is not None and abs(nv) > 0.0 and not (is_infra_tgt and abs(nv - round(nv)) < 1e-9):
                    findings.append(
                        {
                            "file": str(path),
                            "line": a.line,
                            "rule": "SILENT_FALLBACK_CONSTANT",
                            "severity": "CRITICAL",
                            "detail": f"NA-replacement assignment '[is.na(...)] <- {nv}' silently injects non-zero fallback constant",
                        }
                    )
        # HARDCODED_PVALUE_OR_CLIP
        if len(a.rhs_tokens) == 1 and a.rhs_tokens[0].kind == "NUMBER":
            nv = _try_number(a.rhs_tokens[0].text)
            if nv is not None and 0.0 <= nv < 1.0 and any(k in t_low for k in ("pval", "p_val", "pvalue", "fdr", "padj")):
                findings.append(
                    {
                        "file": str(path),
                        "line": a.line,
                        "rule": "HARDCODED_PVALUE_OR_CLIP",
                        "severity": "CRITICAL",
                        "detail": f"Hardcoded statistical significance literal assigned to '{a.target}'",
                    }
                )
        # SCORE_DILUTION_BLEND
        if not has_prereg_weights:
            weights = [float(m.group(1)) for m in re.finditer(r"\b(0\.\d+)\s*\*", rhs_txt) if 0.0 < float(m.group(1)) < 1.0]
            if len(weights) >= 2 and abs(sum(weights) - 1.0) <= 0.05 and "+" in rhs_txt and not _is_bt_luma_weights(weights):
                if len(weights) >= 3 or any(k in rhs_low for k in ("mean", "avg", "tool", "pred", "score")):
                    findings.append(
                        {
                            "file": str(path),
                            "line": a.line,
                            "rule": "SCORE_DILUTION_BLEND",
                            "severity": "CRITICAL",
                            "detail": f"Hardcoded convex weight blend {weights} without '# PREREGISTERED_WEIGHTS:'",
                        }
                    )
        # Track within-sample z-score variables: (x - mean(x)) / sd(x) or scale(x)
        has_mean_sub = ("mean" in rhs_low or "rowmeans" in rhs_low) and "-" in rhs_txt
        has_sd_div = ("sd" in rhs_low or "rowsds" in rhs_low) and "/" in rhs_txt
        if (has_mean_sub and has_sd_div) or any(t.kind == "FUNC_CALL" and t.text == "scale" for t in a.rhs_tokens):
            if not any(t.kind == "IDENT" and ("train" in t.text.lower() or "pooled" in t.text.lower()) for t in a.rhs_tokens):
                z_vars.add(a.target)

    # RANK_SCORER_SUBSET_BACKGROUND_TRAP
    if not has_rank_bg_ok:
        for c in calls:
            if c.name not in _RANK_SCORER_FUNCS:
                continue
            mr_toks = c.kwargs.get("maxRank") or c.kwargs.get("aucMaxRank") or []
            flagged_rank = False
            if len(mr_toks) == 1 and mr_toks[0].kind == "NUMBER":
                nv = _try_number(mr_toks[0].text)
                if nv is not None and 0.0 < nv <= 250.0:
                    flagged_rank = True
            elif mr_toks and any(t.kind == "FUNC_CALL" and t.text in {"nrow", "length"} for t in mr_toks):
                mr_idents = {t.text for t in mr_toks if t.kind == "IDENT"}
                if (
                    _is_r_row_subset_tokens(mr_toks)
                    or bool(mr_idents & row_subset_vars)
                    or any(k in tok.lower() for tok in mr_idents for k in ("sub", "panel", "sig", "small"))
                ):
                    flagged_rank = True
            if c.name == "AUCell_calcAUC":
                in_toks = c.kwargs.get("rankings") or c.kwargs.get("exprMat") or (c.args[1] if len(c.args) >= 2 else c.pipe_lhs)
            else:
                in_toks = c.kwargs.get("obj") or c.kwargs.get("expr") or (c.args[0] if c.args else c.pipe_lhs)
            in_idents = {t.text for t in in_toks if t.kind == "IDENT"}
            flagged_input = (
                _is_r_row_subset_tokens(in_toks)
                or bool(in_idents & row_subset_vars)
                or (
                    any(t.kind == "FUNC_CALL" and t.text == "subset" for t in in_toks)
                    and any(t.kind == "IDENT" and t.text == "features" for t in in_toks)
                )
            )
            if flagged_rank or flagged_input:
                findings.append(
                    {
                        "file": str(path),
                        "line": c.line,
                        "rule": "RANK_SCORER_SUBSET_BACKGROUND_TRAP",
                        "severity": "HIGH",
                        "detail": f"Rank scorer '{c.name}()' invoked on row-subsetted feature matrix or small maxRank bound",
                    }
                )

    # WITHIN_UNIT_ZSCORE_THRESHOLD_TAUTOLOGY across statements
    if not has_within_ok and z_vars:
        for stmt in stmts:
            for idx, tok in enumerate(stmt):
                if tok.kind == "OP" and tok.text in {">", ">=", "<", "<="} and idx >= 1 and idx + 1 < len(stmt):
                    lhs_tok = stmt[idx - 1]
                    rhs_tok = stmt[idx + 1]
                    if lhs_tok.kind == "IDENT" and lhs_tok.text in z_vars and rhs_tok.kind == "NUMBER":
                        nv = _try_number(rhs_tok.text)
                        if nv is not None and 1e-4 <= abs(nv) <= 10.0:
                            findings.append(
                                {
                                    "file": str(path),
                                    "line": tok.line,
                                    "rule": "WITHIN_UNIT_ZSCORE_THRESHOLD_TAUTOLOGY",
                                    "severity": "CRITICAL",
                                    "detail": f"Within-sample z-score '{lhs_tok.text}' compared against fixed cutoff {nv} without # COHORT_POOLED_THRESHOLD: or # WITHIN_UNIT_JUSTIFIED:",
                                }
                            )

    # WP4 Rule 1: R_CONFOUNDED_BATCH_CORRECTION
    if not has_batch_ok:
        for c in calls:
            if c.name not in _BATCH_CORRECTION_FUNCS:
                continue
            batch_toks: List[RToken] = []
            for k in ("batch", "group.by.vars", "split.by", "batch.vars", "batches"):
                if k in c.kwargs:
                    batch_toks.extend(c.kwargs[k])
            if not batch_toks and c.name in {"ComBat", "ComBat_seq", "removeBatchEffect"} and len(c.args) >= 2:
                batch_toks.extend(c.args[1])
            batch_vals = [_unquote(t.text).lower() for t in batch_toks if t.kind in {"IDENT", "STRING"}]
            arg_targets_arm = any(_TREATMENT_ARG_RE.search(v) for v in batch_vals)
            arg_hits_da_confounder = bool(da_confounders_low and any(v and v in da_confounders_low for v in batch_vals))
            if da_batch_collinear or comment_batch_collinear or arg_targets_arm or arg_hits_da_confounder:
                findings.append(
                    {
                        "file": str(path),
                        "line": c.line,
                        "rule": "R_CONFOUNDED_BATCH_CORRECTION",
                        "severity": "CRITICAL",
                        "detail": f"'{c.name}()' batch correction applied under treatment-collinear batch structure",
                    }
                )

    # WP4 Rule 2: R_CELL_LEVEL_PSEUDOREPLICATION
    unit_match = re.search(r"#\s*UNIT_OF_INFERENCE:\s*([^\n]+)", comment_text)
    declares_subject_unit = bool(unit_match and _SUBJECT_UNIT_RE.search(unit_match.group(1)))
    if declares_subject_unit and not has_desc_only:
        has_pseudobulk = any(c.name in _AGGREGATION_FUNCS for c in calls) or (
            any(c.name == "group_by" for c in calls) and any(c.name in {"summarise", "summarize"} for c in calls)
        )
        has_mixed_re = any(
            c.name in {"lmer", "glmer", "glmmTMB", "lme"} and any(t.text == "|" for t in c.raw_tokens)
            for c in calls
        )
        all_ident_strs = {t.text for t in tokens if t.kind in {"IDENT", "FUNC_CALL"}}
        has_cell_context = bool(all_ident_strs & _CELL_CONSTRUCT_TOKENS)
        if not has_pseudobulk and not has_mixed_re:
            for c in calls:
                if c.name in {"FindMarkers", "FindAllMarkers"} or (c.name in {"wilcox.test", "t.test"} and has_cell_context):
                    findings.append(
                        {
                            "file": str(path),
                            "line": c.line,
                            "rule": "R_CELL_LEVEL_PSEUDOREPLICATION",
                            "severity": "CRITICAL",
                            "detail": f"Cell/spot-level '{c.name}()' called under subject-level # UNIT_OF_INFERENCE without pseudobulk aggregation or mixed-effects random intercept",
                        }
                    )

    # WP4 Rule 3: R_PRE_SPLIT_LEAKAGE
    if not has_leak_ok:
        split_lines: List[int] = [c.line for c in calls if c.name in _SPLIT_R_FUNCS]
        split_vars: Dict[str, int] = {}
        for c in calls:
            if c.name in _SPLIT_R_FUNCS:
                # Match assignment targeting this call line
                for a in assigns:
                    if a.line == c.line or any(t.kind == "FUNC_CALL" and t.text == c.name for t in a.rhs_tokens):
                        split_vars[a.target] = min(split_vars.get(a.target, a.line), a.line)
        for a in assigns:
            if any(t.kind == "FUNC_CALL" and t.text == "sample" for t in a.rhs_tokens):
                if any(k in a.target.lower() for k in ("train", "idx", "split", "fold", "ind", "part", "keep", "sel")):
                    split_lines.append(a.line)
                    split_vars[a.target] = min(split_vars.get(a.target, a.line), a.line)

        # Track variables derived from post-split subsetting (e.g. training(sp), X[split_idx, ], etc.)
        train_obj_vars: Dict[str, int] = {}
        for a in sorted(assigns, key=lambda x: x.line):
            rhs_idents = {t.text for t in a.rhs_tokens if t.kind in {"IDENT", "FUNC_CALL"}}
            has_split_before = any(sl <= a.line for sl in split_lines)
            uses_training_fn = "training" in rhs_idents
            uses_split_var_subset = any(sv in rhs_idents and split_vars[sv] <= a.line for sv in split_vars)
            uses_bracket_after_split = has_split_before and any(t.kind == "LBRACKET" for t in a.rhs_tokens)
            uses_train_derived = any(tv in rhs_idents and train_obj_vars[tv] <= a.line for tv in train_obj_vars)
            if uses_training_fn or uses_split_var_subset or uses_bracket_after_split or uses_train_derived:
                train_obj_vars[a.target] = min(train_obj_vars.get(a.target, a.line), a.line)

        cv_call_lines: List[int] = [c.line for c in calls if c.name in _CV_R_FUNCS]
        cv_for_spans = [
            lp for lp in loops if lp.kind == "for" and any(k in _tokens_text(lp.header_tokens).lower() for k in ("fold", "split", "cv", "folds"))
        ]
        # Exclude code wrapped inside tidymodels recipe/workflow
        pipeline_ranges = [(c.line, c.end_line) for c in calls if c.name in _PIPELINE_R_FUNCS]

        for c in calls:
            if c.name not in _LEAKY_R_PREP_FUNCS:
                continue
            if any(lp.start_line <= c.line <= lp.end_line for lp in cv_for_spans):
                continue
            if any(s_l <= c.line <= e_l for s_l, e_l in pipeline_ranges):
                continue
            first_arg_toks = c.pipe_lhs if (not c.args and c.pipe_lhs) else (c.args[0] if c.args else [])
            first_arg_txt = _tokens_text(first_arg_toks).lower()
            first_arg_idents = {t.text for t in first_arg_toks if t.kind in {"IDENT", "FUNC_CALL"}}
            has_split_before = any(sl <= c.line for sl in split_lines)
            is_post_split_subset = (
                any(k in first_arg_txt for k in ("train", "_tr", "trn", "fold"))
                or "training" in first_arg_idents
                or any(sv in first_arg_idents and split_vars[sv] <= c.line for sv in split_vars)
                or any(tv in first_arg_idents and train_obj_vars[tv] <= c.line for tv in train_obj_vars)
                or (has_split_before and any(t.kind == "LBRACKET" for t in first_arg_toks))
            )
            if is_post_split_subset:
                continue
            pre_split_leak = any(sl > c.line for sl in split_lines)
            pre_cv_unsplit_leak = bool(any(cl >= c.line for cl in cv_call_lines)) and not has_split_before
            if pre_split_leak or pre_cv_unsplit_leak:
                findings.append(
                    {
                        "file": str(path),
                        "line": c.line,
                        "rule": "R_PRE_SPLIT_LEAKAGE",
                        "severity": "CRITICAL",
                        "detail": f"Preprocessing/feature-selection '{c.name}()' run on unsplit data before train/test split or outside CV pipeline",
                    }
                )

    # WP4 Rule 4: R_UNADJUSTED_MULTIPLE_TESTING
    if not has_multitest_ok:
        has_padj = any(c.name in {"p.adjust", "qvalue", "p.adjustBH", "mt.rawp2adjp"} for c in calls)
        code_low = _tokens_text([t for t in tokens if t.kind != "COMMENT"]).lower()
        has_raw_p_token = any(tok in code_low for tok in ("p.value", "p_val", "pvalue", "p.value", "pval"))
        has_adj_p_token = any(tok in code_low for tok in ("p_val_adj", "padj", "adj.p.val", "fdr", "qvalue"))
        has_export_or_thresh = any(c.name in {"write.csv", "write.table", "write_tsv", "saveRDS", "filter", "subset"} for c in calls) or any(
            t.kind == "OP" and t.text in {"<", "<="} for t in tokens
        )

        # (a) Statistical test inside multi-feature loop without p.adjust
        in_loop_stats: List[RCall] = []
        for c in calls:
            if c.name in _MULTI_TEST_STAT_FUNCS and any(lp.start_line <= c.line <= lp.end_line for lp in loops):
                in_loop_stats.append(c)
        if in_loop_stats and not has_padj and (has_raw_p_token or has_export_or_thresh):
            findings.append(
                {
                    "file": str(path),
                    "line": in_loop_stats[0].line,
                    "rule": "R_UNADJUSTED_MULTIPLE_TESTING",
                    "severity": "CRITICAL",
                    "detail": f"Loop runs '{in_loop_stats[0].name}()' across multiple features without multiple-testing correction (p.adjust/qvalue)",
                }
            )
        # (b) DE filter/subset directly on raw P.Value / p_val / pvalue without adjusted column
        for c in calls:
            if c.name in {"filter", "subset"}:
                ct = _tokens_text(c.raw_tokens).lower()
                if any(rt in ct for rt in ("p_val ", "pvalue", "p.value", "p_val<", "p_val<=")) and "<" in ct:
                    if not any(at in ct for at in ("p_val_adj", "padj", "adj.p.val", "fdr", "qvalue")):
                        findings.append(
                            {
                                "file": str(path),
                                "line": c.line,
                                "rule": "R_UNADJUSTED_MULTIPLE_TESTING",
                                "severity": "CRITICAL",
                                "detail": f"'{c.name}()' thresholds raw unadjusted p-value without FDR/BH adjustment",
                            }
                        )
        # Bracket raw p-value filtering
        for bline, btoks in brackets:
            bt = _tokens_text(btoks).lower()
            if any(rt in bt for rt in ("p_val", "pvalue", "p.value")) and "<" in bt:
                if not any(at in bt for at in ("p_val_adj", "padj", "adj.p.val", "fdr", "qvalue")):
                    findings.append(
                        {
                            "file": str(path),
                            "line": bline,
                            "rule": "R_UNADJUSTED_MULTIPLE_TESTING",
                            "severity": "CRITICAL",
                            "detail": "Bracket filter subsets results using raw unadjusted p-value without adjusted FDR/BH column",
                        }
                    )

    # WP4 Rule 5: R_UNPREREGISTERED_SAMPLE_EXCLUSION
    if not has_excl_ok:
        excl_exprs: List[Tuple[int, List[RToken]]] = []
        for c in calls:
            if c.name in {"filter", "subset"}:
                excl_exprs.append((c.line, c.raw_tokens))
        for bline, btoks in brackets:
            excl_exprs.append((bline, btoks))
        seen_excl_lines: Set[int] = set()
        for eline, etoks in excl_exprs:
            if eline in seen_excl_lines:
                continue
            # Scan token window for <id_col> != <STRING> OR !<id_col> %in% ... <STRING>
            for idx, tok in enumerate(etoks):
                if tok.kind != "IDENT" or not _SAMPLE_ID_COL_RE.search(tok.text):
                    continue
                # Case 1: col != "Sample_X"
                if idx + 2 < len(etoks) and etoks[idx + 1].kind == "OP" and etoks[idx + 1].text == "!=" and etoks[idx + 2].kind == "STRING":
                    lit = _unquote(etoks[idx + 2].text).strip()
                    if lit.lower() not in _BENIGN_EXCLUSION_TOKENS:
                        seen_excl_lines.add(eline)
                        findings.append(
                            {
                                "file": str(path),
                                "line": tok.line,
                                "rule": "R_UNPREREGISTERED_SAMPLE_EXCLUSION",
                                "severity": "CRITICAL",
                                "detail": f"Hardcoded sample exclusion `{tok.text} != {etoks[idx + 2].text}` without '# PREREGISTERED_EXCLUSION:'",
                            }
                        )
                        break
                # Case 2: !(col %in% c("S1", ...)) or !col %in% ...
                if idx + 1 < len(etoks) and etoks[idx + 1].text == "%in%":
                    has_neg = any(etoks[k].text == "!" for k in range(max(0, idx - 3), idx))
                    if has_neg:
                        lits = [_unquote(t.text).strip() for t in etoks[idx + 2 : min(len(etoks), idx + 16)] if t.kind == "STRING"]
                        non_benign = [lit for lit in lits if lit.lower() not in _BENIGN_EXCLUSION_TOKENS]
                        if non_benign:
                            seen_excl_lines.add(eline)
                            findings.append(
                                {
                                    "file": str(path),
                                    "line": tok.line,
                                    "rule": "R_UNPREREGISTERED_SAMPLE_EXCLUSION",
                                    "severity": "CRITICAL",
                                    "detail": f"Hardcoded sample exclusion `!{tok.text} %in% {non_benign}` without '# PREREGISTERED_EXCLUSION:'",
                                }
                            )
                            break

    # Suppress unused variable lint without hiding intent
    _ = all_text_no_comments

    # P9 Rule A: HARDCODED_PLOT_STAT_ARRAY in R
    if not has_sim_only and not has_prereg_weights:
        c_call_lines_flagged: Set[int] = set()
        for c in calls:
            if c.name != "c" or len(c.args) < 3:
                continue
            nums: List[float] = []
            non_int_floats = 0
            all_num = True
            for arg_toks in c.args:
                if len(arg_toks) == 1 and arg_toks[0].kind == "NUMBER":
                    nv = _try_number(arg_toks[0].text)
                    if nv is None:
                        all_num = False
                        break
                    nums.append(nv)
                    if ("." in arg_toks[0].text or "e" in arg_toks[0].text.lower()) and abs(nv - round(nv)) > 1e-12:
                        non_int_floats += 1
                elif len(arg_toks) == 2 and arg_toks[0].kind == "OP" and arg_toks[0].text == "-" and arg_toks[1].kind == "NUMBER":
                    nv = _try_number(arg_toks[1].text)
                    if nv is None:
                        all_num = False
                        break
                    nums.append(-nv)
                    if ("." in arg_toks[1].text or "e" in arg_toks[1].text.lower()) and abs(nv - round(nv)) > 1e-12:
                        non_int_floats += 1
                else:
                    all_num = False
                    break
            if not all_num or non_int_floats < 2:
                continue
            if _is_bt_luma_weights(nums) or all(round(abs(v), 6) in _STD_AXIS_FLOATS for v in nums):
                continue
            lhs_name = assign_target_by_line.get(c.line, "")
            is_stat_var = bool(lhs_name and _STAT_ARRAY_VAR_RE.match(lhs_name))
            in_plot_call = False
            for pc in calls:
                if pc.name in _R_PLOT_FUNCS and pc.line <= c.line <= pc.end_line:
                    # Exempt axis breaks/limits/probs
                    skip_kw = any(
                        kw_k in {"breaks", "limits", "probs", "xlim", "ylim"}
                        and any(t.line == c.line and t.text == "c" for t in kw_v)
                        for kw_k, kw_v in pc.kwargs.items()
                    )
                    if not skip_kw:
                        in_plot_call = True
                        break
            if (is_stat_var or in_plot_call) and c.line not in c_call_lines_flagged:
                c_call_lines_flagged.add(c.line)
                findings.append(
                    {
                        "file": str(path),
                        "line": c.line,
                        "rule": "HARDCODED_PLOT_STAT_ARRAY",
                        "severity": "CRITICAL",
                        "detail": f"Hardcoded float statistic vector c(...) ({len(nums)} values) in R script without # SIMULATION_ONLY:",
                    }
                )

    # P9 Rule B: RELAXED_PVAL_SIGNIFICANCE_COLORING in R
    has_trend_ok = (
        "# EXPLORATORY_TREND_THRESHOLD_DECLARED:" in comment_text
        or "# PREREGISTERED_FDR_THRESHOLD:" in comment_text
    )
    if not has_trend_ok:
        relaxed_lines: Set[int] = set()
        for c in calls:
            if c.name not in {"ifelse", "if_else", "case_when", "mutate", "aes"}:
                continue
            toks_c = c.raw_tokens
            c_txt = _tokens_text(toks_c).lower()
            has_sig_tok = c.name in {"ifelse", "if_else", "case_when", "aes"} or any(
                k in c_txt for k in ("sig", "ns", "color", "colour", "highlight", "label", "status")
            )
            if not has_sig_tok:
                continue
            for idx_t, tok in enumerate(toks_c):
                if tok.kind == "OP" and tok.text in {"<", "<="} and idx_t >= 1 and idx_t + 1 < len(toks_c):
                    lhs_t = toks_c[idx_t - 1]
                    rhs_t = toks_c[idx_t + 1]
                    if lhs_t.kind == "IDENT" and _PVAL_IDENT_RE.search(lhs_t.text) and rhs_t.kind == "NUMBER":
                        nv = _try_number(rhs_t.text)
                        if nv is not None and 0.05 < nv <= 0.25 and tok.line not in relaxed_lines:
                            relaxed_lines.add(tok.line)
                            findings.append(
                                {
                                    "file": str(path),
                                    "line": tok.line,
                                    "rule": "RELAXED_PVAL_SIGNIFICANCE_COLORING",
                                    "severity": "CRITICAL",
                                    "detail": f"Relaxed significance threshold '{lhs_t.text} {tok.text} {nv}' (0.05 < cutoff <= 0.25) used for coloring/labeling without # EXPLORATORY_TREND_THRESHOLD_DECLARED:",
                                }
                            )

    # P9 Rule C: SILENT_BOXPLOT_FLIER_CLIPPING in R
    has_flier_ok = (
        "# OUTLIERS_OVERLAY_INTENTIONAL:" in comment_text
        or "# FLIERS_OVERLAID_BY_SCATTER:" in comment_text
    )
    if not has_flier_ok:
        has_overlay = any(c.name in _R_SCATTER_OVERLAY_FUNCS for c in calls)
        if not has_overlay:
            for c in calls:
                clipped_box = False
                if c.name == "geom_boxplot":
                    os_toks = c.kwargs.get("outlier.shape") or []
                    oa_toks = c.kwargs.get("outlier.alpha") or []
                    osz_toks = c.kwargs.get("outlier.size") or []
                    if any(t.text in {"NA", "NA_real_", "NA_integer_", "NULL"} for t in os_toks):
                        clipped_box = True
                    elif len(oa_toks) == 1 and _try_number(oa_toks[0].text) == 0.0:
                        clipped_box = True
                    elif len(osz_toks) == 1 and _try_number(osz_toks[0].text) == 0.0:
                        clipped_box = True
                elif c.name == "boxplot":
                    ol_toks = c.kwargs.get("outline") or []
                    if any(t.text in {"FALSE", "F"} for t in ol_toks):
                        clipped_box = True
                if clipped_box:
                    findings.append(
                        {
                            "file": str(path),
                            "line": c.line,
                            "rule": "SILENT_BOXPLOT_FLIER_CLIPPING",
                            "severity": "CRITICAL",
                            "detail": f"'{c.name}()' suppresses outlier fliers without overlaid scatter/jitter points",
                        }
                    )

    # P9 Rule D: MIXED_INCOMPATIBLE_STAT_AXIS in R
    has_dual_axis_ok = (
        "# DUAL_AXIS_VERIFIED:" in comment_text
        or "# SEPARATE_FACETS_VERIFIED:" in comment_text
    )
    is_r_plot_script = any(c.name in _R_PLOT_FUNCS or c.name in {"xlab", "ylab", "labs"} for c in calls)
    has_r_facet_or_sec = any(c.name in {"facet_wrap", "facet_grid", "sec_axis"} for c in calls)
    if is_r_plot_script and not has_r_facet_or_sec and not has_dual_axis_ok:
        # Check axis/title label calls and plotted text strings
        plot_str_lines: List[Tuple[int, str]] = []
        for c in calls:
            if c.name in {"xlab", "ylab", "labs", "ggtitle", "barplot", "ggplot", "aes", "geom_col", "geom_bar", "geom_point"}:
                plot_str_lines.append((c.line, _tokens_text(c.raw_tokens)))
        # Also inspect statement-level strings/identifiers in the plotting context
        all_plot_txt = "\n".join(s for _, s in plot_str_lines)
        has_nes = bool(re.search(r"\bNES\b", all_plot_txt))
        has_tstat = bool(re.search(r"(?<![A-Za-z0-9_])(?:t[-_ .]?stat(?:istic)?|t_val(?:ue)?|t[- ]value)(?![A-Za-z0-9_])", all_plot_txt, re.IGNORECASE))
        has_lfc = bool(re.search(r"\blog2?FC\b", all_plot_txt, re.IGNORECASE))
        has_hr = bool(re.search(r"\b(?:Hazard\s*Ratio|HR)\b", all_plot_txt))
        if (has_nes and (has_tstat or has_lfc or has_hr)) or (has_hr and has_lfc):
            first_ln = plot_str_lines[0][0] if plot_str_lines else 1
            findings.append(
                {
                    "file": str(path),
                    "line": first_ln,
                    "rule": "MIXED_INCOMPATIBLE_STAT_AXIS",
                    "severity": "CRITICAL",
                    "detail": "Single non-faceted R plot mixes incompatible statistical metrics (e.g., NES with t-stat/log2FC/HR) on the same axis",
                }
            )

    # P9 Rule E: CROSS_FUNCTION_PRE_SPLIT_LEAKAGE in R
    if not has_leak_ok:
        # Summarize helper functions: helper <- function(...) { ... }
        leaky_r_helpers: Dict[str, int] = {}
        r_prep_set = _LEAKY_R_PREP_FUNCS | {"RunPCA"}
        for a in assigns:
            if a.rhs_tokens and a.rhs_tokens[0].kind == "KEYWORD" and a.rhs_tokens[0].text == "function":
                fn_start = a.line
                fn_end = a.rhs_tokens[-1].line
                has_prep_in_fn = any(c.name in r_prep_set and fn_start <= c.line <= fn_end for c in calls)
                has_split_in_fn = any(
                    c.name in (_SPLIT_R_FUNCS | _CV_R_FUNCS | _PIPELINE_R_FUNCS) and fn_start <= c.line <= fn_end
                    for c in calls
                )
                has_cv_loop_in_fn = any(
                    lp.start_line >= fn_start and lp.end_line <= fn_end
                    and any(k in _tokens_text(lp.header_tokens).lower() for k in ("fold", "split", "cv", "lopo", "loso"))
                    for lp in loops
                )
                if has_prep_in_fn and not has_split_in_fn and not has_cv_loop_in_fn:
                    leaky_r_helpers[a.target] = fn_start

        if leaky_r_helpers:
            split_lines_p9: List[int] = [c.line for c in calls if c.name in (_SPLIT_R_FUNCS | _CV_R_FUNCS)]
            for a in assigns:
                if any(t.kind == "FUNC_CALL" and t.text == "sample" for t in a.rhs_tokens):
                    if any(k in a.target.lower() for k in ("train", "idx", "split", "fold", "ind", "part", "keep", "sel")):
                        split_lines_p9.append(a.line)
            cv_spans_p9 = [
                lp for lp in loops
                if lp.kind == "for" and any(k in _tokens_text(lp.header_tokens).lower() for k in ("fold", "split", "cv", "folds", "lopo", "loso"))
            ]
            # Track variables produced by calling a leaky helper before any split
            helper_out_vars: Dict[str, Tuple[int, str]] = {}
            for a in sorted(assigns, key=lambda x: x.line):
                if any(lp.start_line <= a.line <= lp.end_line for lp in cv_spans_p9):
                    continue
                for c in calls:
                    if c.line == a.line and c.name in leaky_r_helpers:
                        arg_txt = _tokens_text(c.args[0]).lower() if c.args else ""
                        if any(k in arg_txt for k in ("train", "_tr", "trn", "fold")):
                            continue
                        if not any(sl <= a.line for sl in split_lines_p9):
                            helper_out_vars[a.target] = (a.line, c.name)

            # Check split / CV / model-eval calls consuming helper outputs or calling helper directly
            eval_or_split = _SPLIT_R_FUNCS | _CV_R_FUNCS | {"train"}
            for c in calls:
                if c.name in eval_or_split:
                    if any(lp.start_line <= c.line <= lp.end_line for lp in cv_spans_p9):
                        continue
                    c_idents = {t.text for t in c.raw_tokens if t.kind in {"IDENT", "FUNC_CALL"}}
                    for h_var, (h_line, h_fn) in helper_out_vars.items():
                        if h_var in c_idents and h_line <= c.line:
                            findings.append(
                                {
                                    "file": str(path),
                                    "line": c.line,
                                    "rule": "CROSS_FUNCTION_PRE_SPLIT_LEAKAGE",
                                    "severity": "CRITICAL",
                                    "detail": f"Variable '{h_var}' from unsplit preprocessing helper '{h_fn}()' (line {h_line}) passed into '{c.name}()' without internal CV split",
                                }
                            )
                            break
                    else:
                        for fn_nm in leaky_r_helpers:
                            if fn_nm in c_idents:
                                findings.append(
                                    {
                                        "file": str(path),
                                        "line": c.line,
                                        "rule": "CROSS_FUNCTION_PRE_SPLIT_LEAKAGE",
                                        "severity": "CRITICAL",
                                        "detail": f"Unsplit preprocessing helper '{fn_nm}()' passed directly into '{c.name}()'",
                                    }
                                )
                                break
            # Also flag helper_out_vars consumed inside a CV loop (LOPO/KFold)
            for lp in cv_spans_p9:
                for h_var, (h_line, h_fn) in helper_out_vars.items():
                    if h_line < lp.start_line:
                        # Check if h_var is referenced inside lp line range
                        if any(
                            t.kind == "IDENT" and t.text == h_var and lp.start_line <= t.line <= lp.end_line
                            for t in tokens
                        ):
                            findings.append(
                                {
                                    "file": str(path),
                                    "line": lp.start_line,
                                    "rule": "CROSS_FUNCTION_PRE_SPLIT_LEAKAGE",
                                    "severity": "CRITICAL",
                                    "detail": f"Variable '{h_var}' from unsplit preprocessing helper '{h_fn}()' (line {h_line}) enters CV loop at line {lp.start_line}",
                                }
                            )

    # P9 Rule F: IMMORTAL_TIME_SURVIVAL_BIAS in R
    has_landmark_ok = "# LANDMARK_SURVIVAL_VERIFIED:" in comment_text
    if not has_landmark_ok:
        landmark_vars: Set[str] = set()
        for a in assigns:
            rhs_l = _tokens_text(a.rhs_tokens).lower()
            if ("-" in rhs_l and any(k in rhs_l for k in ("landmark", "lm", "tx_time", "onset", "post"))) or any(
                k in a.target.lower() for k in ("landmark", "from_post", "post_landmark", "residual_time")
            ):
                landmark_vars.add(a.target)
        has_landmark_filter = any(
            c.name in {"filter", "subset"} and any(k in _tokens_text(c.raw_tokens).lower() for k in ("landmark", "lm_time"))
            for c in calls
        )
        for c in calls:
            if c.name not in {"coxph", "survfit"}:
                continue
            surv_calls = [sc for sc in calls if sc.name == "Surv" and c.line <= sc.line <= c.end_line]
            if not surv_calls:
                continue
            sc = surv_calls[0]
            # 3-arg counting-process Surv(tstart, tstop, event) is safe
            if len(sc.args) >= 3 or "time2" in sc.kwargs:
                continue
            time_arg_txt = _tokens_text(sc.args[0]) if sc.args else ""
            time_idents = {t.text for t in (sc.args[0] if sc.args else []) if t.kind == "IDENT"}
            if (
                re.search(r"landmark|from_post|post_landmark|after_|residual_time|-", time_arg_txt, re.IGNORECASE)
                or bool(time_idents & landmark_vars)
                or (has_landmark_filter and any(k in time_arg_txt.lower() for k in ("lm", "post")))
            ):
                continue
            # Inspect formula RHS (after ~) for post-baseline / immortal-time predictors
            tilde_idx = next((idx for idx, t in enumerate(c.raw_tokens) if t.text == "~"), -1)
            rhs_toks = c.raw_tokens[tilde_idx + 1 :] if tilde_idx >= 0 else c.raw_tokens
            bad_preds = [
                t.text for t in rhs_toks
                if t.kind == "IDENT" and _POST_BASELINE_PRED_RE.match(t.text)
            ]
            if bad_preds:
                findings.append(
                    {
                        "file": str(path),
                        "line": c.line,
                        "rule": "IMMORTAL_TIME_SURVIVAL_BIAS",
                        "severity": "CRITICAL",
                        "detail": (
                            f"'{c.name}()' models post-baseline predictor(s) {sorted(set(bad_preds))} against single Day-0 "
                            "duration Surv(time, status) without (tstart, tstop), landmark subtraction, or # LANDMARK_SURVIVAL_VERIFIED:"
                        ),
                    }
                )

    # P10 Zero-Tolerance Anti-Cosplay & Deep Statistical Logic Rules (R)
    code_only_lines: List[Tuple[int, str]] = []
    for ln_idx, raw_ln in enumerate(text.splitlines(), start=1):
        stripped_ln = raw_ln.lstrip()
        if not stripped_ln.startswith("#"):
            code_only_lines.append((ln_idx, raw_ln))
    code_joined = "\n".join(ln for _, ln in code_only_lines)

    # P10-R1: SILENT_EXCEPTION_SWALLOW
    if "# EXPECTED_FALLBACK_LOGGED:" not in comment_text:
        for c in calls:
            if c.name == "tryCatch":
                err_toks = c.kwargs.get("error") or []
                err_txt = _tokens_text(err_toks)
                if err_toks and re.search(
                    r"function\s*\([^)]*\)\s*(?:NULL|NA|NA_real_|NA_character_|invisible\s*\(\s*NULL\s*\)|\{\s*(?:NULL|NA)?\s*\})\s*$",
                    err_txt,
                ):
                    findings.append(
                        {
                            "file": str(path),
                            "line": c.line,
                            "rule": "SILENT_EXCEPTION_SWALLOW",
                            "severity": "CRITICAL",
                            "detail": "tryCatch() silently swallows errors returning NULL/NA/empty block without logging or # EXPECTED_FALLBACK_LOGGED:",
                        }
                    )

    # P10-R2: DEAD_METHOD_OR_WEIGHT_COSPLAY
    _r_specialist_pkg_syms: Dict[str, Set[str]] = {
        "rogue": {"rogue", "se_fun", "entropy", "ent_res", "matr.filter", "rogue_plot", "calculate_rogue"},
        "scgate": {"scgate", "gating_model", "get_scgatedb", "plot_ucell_scores"},
        "crumblr": {"crumblr", "dream", "treetest", "crumblr_fit"},
        "cell2location": {"cell2location"},
        "rctd": {"create.rctd", "run.rctd", "spatialrna", "reference", "rctd"},
        "spacexr": {"create.rctd", "run.rctd", "spatialrna", "reference"},
        "harmony": {"runharmony", "harmonymatrix", "harmony"},
        "harmonypy": {"run_harmony", "harmonypy"},
        "scvi": {"scvi"},
        "tangram": {"tangram"},
        "singler": {"singler", "trainsingler", "classifysingler"},
        "decoupler": {"run_ulm", "run_mlm", "run_wmean", "decouple", "get_collectri", "get_progeny"},
        "pyscenic": {"pyscenic"},
        "commot": {"commot"},
        "infercnv": {"createinfercnvobject", "run", "infercnv"},
        "infercnvpy": {"infercnvpy"},
        "copykat": {"copykat"},
        "scevan": {"pipelinecna", "multisamplecomparisonclonalcn", "scevan"},
        "cellcharter": {"cellcharter"},
        "banksy": {"runbanksy", "computebanksy", "runbanksypca", "banksy"},
        "spotsweeper": {"localoutliers", "findartifacts", "spotsweeper"},
        "dreamlet": {"processassays", "dreamlet", "aggregatetopseudobulk"},
        "variancepartition": {"dream", "fitextractvarpartmodel", "voomwithdreamweights"},
    }
    non_lib_call_names = {c.name.lower() for c in calls if c.name not in {"library", "require", "requireNamespace"}}
    non_lib_pkgs = {c.pkg.lower() for c in calls if c.pkg}
    for c in calls:
        if c.name in {"library", "require", "requireNamespace"} and c.args:
            pkg_raw = _unquote(_tokens_text(c.args[0]).strip())
            pkg_low = pkg_raw.lower()
            if pkg_low in _r_specialist_pkg_syms:
                expected_syms = _r_specialist_pkg_syms[pkg_low]
                used = (
                    pkg_low in non_lib_pkgs
                    or bool(non_lib_call_names & expected_syms)
                    or any(pkg_low in cn for cn in non_lib_call_names)
                )
                if not used:
                    findings.append(
                        {
                            "file": str(path),
                            "line": c.line,
                            "rule": "DEAD_METHOD_OR_WEIGHT_COSPLAY",
                            "severity": "CRITICAL",
                            "detail": f"Specialist package '{pkg_raw}' loaded via {c.name}() but never referenced downstream",
                        }
                    )

    _r_weight_var_re = re.compile(
        r"^(?:w_mat|weights_mat|precision_weights|crumblr_weights|inv_var_weights|sample_weights|obs_weights|weight_matrix)$",
        re.IGNORECASE,
    )
    for a in assigns:
        if _r_weight_var_re.match(a.target):
            used_after = any(
                t.kind == "IDENT" and t.text == a.target and t.line > a.line
                for t in tokens
            ) or any(
                t.kind == "IDENT" and t.text == a.target
                for a2 in assigns
                if a2.line != a.line
                for t in a2.rhs_tokens
            )
            if not used_after:
                findings.append(
                    {
                        "file": str(path),
                        "line": a.line,
                        "rule": "DEAD_METHOD_OR_WEIGHT_COSPLAY",
                        "severity": "CRITICAL",
                        "detail": f"Weight matrix '{a.target}' assigned at line {a.line} is never referenced downstream",
                    }
                )

    # P10-R3: SILENT_UNCORRECTED_FALLBACK
    if "# UNCORRECTED_FALLBACK_DISCLOSED:" not in comment_text:
        _corr_red_re = re.compile(r"\b(?:harmony|x_harmony|scvi|x_scvi|integrated|mnn|liger|scanorama|cca)\b", re.IGNORECASE)
        _raw_pca_re = re.compile(r"['\"](?:pca|x_pca|uncorrected_pca|raw_pca)['\"]|\bRunPCA\b", re.IGNORECASE)
        for c in calls:
            if c.name in {"ifelse", "if_else", "tryCatch"}:
                c_txt = _tokens_text(c.raw_tokens)
                if _corr_red_re.search(c_txt) and _raw_pca_re.search(c_txt):
                    findings.append(
                        {
                            "file": str(path),
                            "line": c.line,
                            "rule": "SILENT_UNCORRECTED_FALLBACK",
                            "severity": "CRITICAL",
                            "detail": f"'{c.name}()' silently falls back from batch-corrected reduction to uncorrected PCA without # UNCORRECTED_FALLBACK_DISCLOSED:",
                        }
                    )
                elif re.search(r"paired\s*=\s*(?:TRUE|T)\b", c_txt) and re.search(r"paired\s*=\s*(?:FALSE|F)\b", c_txt):
                    findings.append(
                        {
                            "file": str(path),
                            "line": c.line,
                            "rule": "SILENT_UNCORRECTED_FALLBACK",
                            "severity": "CRITICAL",
                            "detail": f"'{c.name}()' silently falls back from paired=TRUE to paired=FALSE without # UNCORRECTED_FALLBACK_DISCLOSED:",
                        }
                    )
        # Multi-line if/else reduction or paired fallback
        for m_fb in re.finditer(
            r"\bif\s*\([^\n]*?(?:harmony|scvi|integrated|mnn|liger)[^\n]*?\)\s*\{?[^{}]*?\belse\b[^{}]*?(?:['\"](?:pca|x_pca)['\"]|RunPCA)",
            code_joined,
            re.IGNORECASE | re.DOTALL,
        ):
            fb_line = code_joined[: m_fb.start()].count("\n") + 1
            findings.append(
                {
                    "file": str(path),
                    "line": fb_line,
                    "rule": "SILENT_UNCORRECTED_FALLBACK",
                    "severity": "CRITICAL",
                    "detail": "Conditional branch silently falls back from batch-corrected embedding to uncorrected PCA without # UNCORRECTED_FALLBACK_DISCLOSED:",
                }
            )
        for m_pf in re.finditer(
            r"paired\s*=\s*(?:TRUE|T)\b[^{}]{0,240}\belse\b[^{}]{0,240}paired\s*=\s*(?:FALSE|F)\b",
            code_joined,
            re.DOTALL,
        ):
            pf_line = code_joined[: m_pf.start()].count("\n") + 1
            findings.append(
                {
                    "file": str(path),
                    "line": pf_line,
                    "rule": "SILENT_UNCORRECTED_FALLBACK",
                    "severity": "CRITICAL",
                    "detail": "Paired statistical test silently degrades to unpaired (paired=FALSE) in else branch without # UNCORRECTED_FALLBACK_DISCLOSED:",
                }
            )

    # P10-R4 & P11: FUZZY_ENTITY_REGEX_MATCH (bio symbols + clinical antonyms)
    if "# EXACT_ENTITY_MATCH_VERIFIED:" not in comment_text and "# REGEX_ANCHORED_OK:" not in comment_text:
        _bio_target_re = re.compile(
            r"(?:gene|cytokine|feature|marker|pathway|signature|ligand|receptor|symbol|rownames|colnames|var_names|panel|protein|analyte|cell_?type|lineage)",
            re.IGNORECASE,
        )
        _bio_symbol_pat_re = re.compile(
            r"^(?:M?CSF\d*|GMCSF|IL\d+[A-Z]?|IFNG?|TNFA?|TGFB\d*|CD\d+[A-Z]?|PDL?1|CTLA4|TIM3|LAG3|TIGIT|VEGF[A-D]?|EGF|FGF\d*|CCL\d+|CXCL\d+|CXCR\d+|CCR\d+|MYC|TP53|KRAS|EGFR|HER2|PTEN|FOXP3|SPP1|TREM2|GPNMB|ACTA2|COL1A1|ALB|AFP|EPCAM|HLA|MHC|FCGR\d*)(?:\|(?:M?CSF\d*|GMCSF|IL\d+[A-Z]?|IFNG?|TNFA?|TGFB\d*|CD\d+[A-Z]?|PDL?1|CTLA4|TIM3|LAG3|TIGIT|VEGF[A-D]?|EGF|FGF\d*|CCL\d+|CXCL\d+|CXCR\d+|CCR\d+|MYC|TP53|KRAS|EGFR|HER2|PTEN|FOXP3|SPP1|TREM2|GPNMB|ACTA2|COL1A1|ALB|AFP|EPCAM|HLA|MHC|FCGR\d*))*$"
        )
        _p11_clinical_antonym_re = re.compile(
            r"(?:^|[|\s])(?:Tumor|Normal|Pre|Post|Responder|Non[-_ ]?Responder|Treated|Untreated|"
            r"Control|Case|Malignant|Benign|Primary|Metastatic|Positive|Negative)(?:$|[|\s-])",
            re.IGNORECASE,
        )
        _p11_simple_clin_pat_re = re.compile(r"^[A-Za-z0-9_|\s.-]{2,64}$")
        _p11_neg_prefix_excl_re = re.compile(
            r"(?:~|!|\bnot\b)[^\n;]{0,90}(?:non[-_ ]?|un[-_ ]?|in[-_ ]?)",
            re.IGNORECASE,
        )
        raw_lines_r = text.splitlines()
        for c in calls:
            if c.name not in {"grep", "grepl", "str_detect", "regexpr"}:
                continue
            fixed_toks = c.kwargs.get("fixed") or []
            if any(t.text in {"TRUE", "T"} for t in fixed_toks):
                continue
            pat_toks = c.kwargs.get("pattern") or (c.args[1] if c.name == "str_detect" and len(c.args) >= 2 else (c.args[0] if c.args else []))
            tgt_toks = c.kwargs.get("x") or c.kwargs.get("string") or (c.args[0] if c.name == "str_detect" and c.args else (c.args[1] if len(c.args) >= 2 else c.pipe_lhs))
            if len(pat_toks) != 1 or pat_toks[0].kind != "STRING":
                continue
            pat_str = _unquote(pat_toks[0].text)
            if not pat_str or any(anc in pat_str for anc in ("^", "$", "\\b", "\\<", "\\>", "(?<!", "(?!")):
                continue
            tgt_txt = _tokens_text(tgt_toks)
            is_bio_sym = bool(_bio_symbol_pat_re.match(pat_str))
            is_short_bio_target = bool(_bio_target_re.search(tgt_txt)) and bool(re.fullmatch(r"[A-Za-z0-9_|.-]{2,40}", pat_str))
            is_clinical_antonym = False
            if _p11_simple_clin_pat_re.match(pat_str) and _p11_clinical_antonym_re.search(pat_str):
                line_win = "\n".join(raw_lines_r[max(0, c.line - 1) : min(len(raw_lines_r), c.end_line + 1)])
                if not _p11_neg_prefix_excl_re.search(line_win):
                    is_clinical_antonym = True
            if is_bio_sym or is_short_bio_target or is_clinical_antonym:
                detail_msg = (
                    f"Unanchored clinical antonym regex {c.name}('{pat_str}', ...) risks antonym collisions (e.g. Non-Tumor / Non-Responder / Untreated); anchor with ^/$ or \\b, explicitly exclude Non-/Un-/In-, or use exact %in%/=="
                    if is_clinical_antonym and not (is_bio_sym or is_short_bio_target)
                    else f"Unanchored substring regex {c.name}('{pat_str}', ...) risks false biological entity collisions (e.g. GMCSF); anchor with ^/$ or \\b, or use exact %in%/=="
                )
                findings.append(
                    {
                        "file": str(path),
                        "line": c.line,
                        "rule": "FUZZY_ENTITY_REGEX_MATCH",
                        "severity": "CRITICAL",
                        "detail": detail_msg,
                    }
                )

    # v3.2.0: REGEX_BOUNDARY_TIMEPOINT_LEAK (HIGH) & UNPARSED_EXCEL_COMMENTS_CLINICAL_DATA_LOSS (CRITICAL)
    import forensics_ext

    findings.extend(forensics_ext.scan_regex_boundary_timepoint_leak(path, text))
    findings.extend(forensics_ext.scan_code_unparsed_excel_intake(path, text))
    findings.extend(forensics_ext.scan_code_p05_p95_mapped_to_ci95(path, text))

    # v3.3.0: COMPETING_RISK_IPCW_ASYMMETRY, UNBOUNDED_DISCRETE_CIF, UNCENTERED_OOF_COX_LP, UNCENSORED_SURVIVAL_MEDIAN
    if "# CR_IPCW_VERIFIED:" not in comment_text:
        has_cr_ipcw_r = bool(re.search(r"(?i)\b(?:compute_ipcw_weights_cr|ipcw_weights_cr|aalen_johansen)\b", code_joined))
        if has_cr_ipcw_r:
            for idx_l, (ln_no, raw_ln) in enumerate(code_only_lines):
                if re.search(r"\bcompute_ipcw_weights\s*\(", raw_ln) and not re.search(r"\bcompute_ipcw_weights_cr\b", raw_ln):
                    ctx_r = "\n".join(s for _, s in code_only_lines[max(0, idx_l - 12) : min(len(code_only_lines), idx_l + 6)])
                    if re.search(r"(?i)(?:cause_?specific|competing|cr_status|calc_ipcw_auc|ipcw_auc|cif|non_?cancer)", ctx_r):
                        findings.append(
                            {
                                "file": str(path),
                                "line": ln_no,
                                "rule": "COMPETING_RISK_IPCW_ASYMMETRY",
                                "severity": "CRITICAL",
                                "detail": (
                                    f"Line {ln_no} calls non-competing-risk compute_ipcw_weights() inside a "
                                    "CauseSpecific/competing-risk or IPCW-AUC branch despite competing-risk IPCW being defined."
                                ),
                            }
                        )
                        break

    if "# BOUNDED_CIF_VERIFIED:" not in comment_text:
        for idx_l, (ln_no, raw_ln) in enumerate(code_only_lines):
            if re.search(
                r"(?i)\bcif[a-z0-9_.]*\s*<-\s*cif[a-z0-9_.]*\s*\+\s*[^;\n#]*\*\s*(?:dh|dH|bh|haz|h0)[a-z0-9_.]*\b",
                raw_ln,
            ):
                win_r = "\n".join(s for _, s in code_only_lines[max(0, idx_l - 4) : min(len(code_only_lines), idx_l + 12)])
                has_exp_r = bool(re.search(r"(?:1(?:\.0)?\s*-\s*exp\s*\(|expm1\s*\()", win_r))
                has_cap_r = bool(re.search(r"(?i)(?:stopifnot\s*\([^)]*cif[^)]*<=\s*1|max\s*\([^)]*cif[^)]*\)\s*<=\s*1)", win_r))
                if not has_exp_r and not has_cap_r:
                    findings.append(
                        {
                            "file": str(path),
                            "line": ln_no,
                            "rule": "UNBOUNDED_DISCRETE_CIF",
                            "severity": "CRITICAL",
                            "detail": (
                                f"Line {ln_no} computes discrete CIF via 'cif <- cif + S * dh' without bounded "
                                "exponential transition (1 - exp(-dh_tot)) or max(cif) <= 1.0 assertion."
                            ),
                        }
                    )
                    break

    if "# OOF_COX_CENTERING_VERIFIED:" not in comment_text:
        if re.search(r"\b(?:coxph|coxphf)\s*\(", code_joined):
            for idx_l, (ln_no, raw_ln) in enumerate(code_only_lines):
                m_lp = re.search(r"\b(X_te[a-zA-Z0-9_.]*)\s*%\*%\s*(?:[A-Za-z0-9_$.]+\$)?coef", raw_ln)
                if not m_lp:
                    continue
                x_var = m_lp.group(1)
                # Inspect preceding 18 code lines in the same loop/function for centering of x_var or training-fold mean subtraction
                pre_r = "\n".join(s for _, s in code_only_lines[max(0, idx_l - 18) : idx_l + 1])
                in_oof_ctx = bool(
                    re.search(r"(?i)(?:\bfor\s*\(|\blapply\s*\(|\boof\b|\bloocv\b|\boob\b|\bboot\b|\bfold\b|\bte\b|model\.matrix)", pre_r)
                )
                if not in_oof_ctx:
                    continue
                has_center_r = bool(
                    re.search(
                        rf"(?i)(?:colMeans\s*\(|sweep\s*\(\s*{re.escape(x_var)}|scale\s*\(\s*{re.escape(x_var)}|"
                        rf"\bmu_tr\b|\bmean_tr\b|\bcenter_tr\b|{re.escape(x_var)}\s*<-\s*sweep\s*\(|"
                        rf"predict\s*\(\s*fit\b)",
                        pre_r,
                    )
                )
                # Also verify x_var itself wasn't just created by sweep(..., mu_tr, "-")
                if re.search(rf"{re.escape(x_var)}\s*<-\s*sweep\s*\(", pre_r):
                    has_center_r = True
                if not has_center_r:
                    findings.append(
                        {
                            "file": str(path),
                            "line": ln_no,
                            "rule": "UNCENTERED_OOF_COX_LP",
                            "severity": "CRITICAL",
                            "detail": (
                                f"Line {ln_no} computes out-of-fold/OOB Cox linear predictor '{x_var} %*% coef' "
                                "without subtracting training-fold covariate means (colMeans(X_tr) / sweep)."
                            ),
                        }
                    )

    if "# UNCENSORED_MEDIAN_FOLLOWUP_ONLY:" not in comment_text:
        has_surv_t_r = bool(
            re.search(r"(?i)\b(?:os_mo|efs_mo|pfs_mo|rfs_mo|dfs_mo|os_months?|efs_months?|pfs_months?)\b", code_joined)
        )
        has_surv_e_r = bool(
            re.search(r"(?i)\b(?:os_ev|efs_ev|pfs_ev|cscf_ev|nonc_ev|event|status|censor|death)\b", code_joined)
        )
        if has_surv_t_r and has_surv_e_r:
            all_raw_lines = text.splitlines()
            for ln_no, raw_ln in code_only_lines:
                orig_ln = all_raw_lines[ln_no - 1] if 1 <= ln_no <= len(all_raw_lines) else raw_ln
                if re.search(r"(?i)(?:follow_?up|fu_mo|fu_time|km_median|survfit|UNCENSORED_MEDIAN_FOLLOWUP_ONLY)", orig_ln):
                    continue
                if re.search(
                    r"(?i)(?:(?:stats::)?median\s*\([^)]*(?:os_mo|efs_mo|pfs_mo|rfs_mo|dfs_mo|os_months?|efs_months?|pfs_months?)|"
                    r"(?:med_os|med_efs|med_pfs|median_os|median_efs|median_pfs)\s*(?:<-|=)\s*(?:stats::)?median\s*\()",
                    raw_ln,
                ):
                    findings.append(
                        {
                            "file": str(path),
                            "line": ln_no,
                            "rule": "UNCENSORED_SURVIVAL_MEDIAN",
                            "severity": "CRITICAL",
                            "detail": (
                                f"Line {ln_no} computes uncensored stats::median() directly on survival time "
                                "instead of censoring-aware Kaplan-Meier median survival via survival::survfit()."
                            ),
                        }
                    )
                    break

    if "# EQUIVALENT_PREDICTOR_BH_VERIFIED:" not in comment_text:
        if re.search(r"p\.adjust\s*\([^)]*method\s*=\s*['\"](?:BH|fdr)['\"]", code_joined, re.IGNORECASE):
            has_unit_sd_pair = bool(
                re.search(r"['\"]([A-Za-z0-9_]+)_UnitSD['\"]", code_joined)
                and any(
                    re.search(rf"['\"]{re.escape(m.group(1))}['\"]", code_joined)
                    for m in re.finditer(r"['\"]([A-Za-z0-9_]+)_UnitSD['\"]", code_joined)
                )
            )
            excludes_dup_pool = bool(
                re.search(r"(?i)(?:In_BH_Pool|!=\s*['\"][A-Za-z0-9_]+['\"]|!duplicated|exclude.*alias|alias.*exclude)", code_joined)
            )
            if has_unit_sd_pair and not excludes_dup_pool:
                for ln_no, raw_ln in code_only_lines:
                    if "p.adjust" in raw_ln:
                        findings.append(
                            {
                                "file": str(path),
                                "line": ln_no,
                                "rule": "DUPLICATE_EQUIVALENT_PREDICTOR_IN_BH",
                                "severity": "CRITICAL",
                                "detail": (
                                    f"Line {ln_no} applies BH p.adjust() over both a raw predictor and its "
                                    "linearly equivalent *_UnitSD alias without excluding the duplicate from the BH pool."
                                ),
                            }
                        )
                        break

    # v3.2.0: META_K_LE3_WALD_WITHOUT_KNHA (CRITICAL) for R metafor/meta calls
    if "# META_K_GT3_VERIFIED:" not in comment_text:
        _meta_r_funcs = {"rma", "rma.uni", "rma.mv", "metagen", "metacor", "metabin", "metacont", "metaprop"}
        _knha_rx = re.compile(r"(?i)(?:test\s*=\s*['\"](?:knha|adhoc)['\"]|hakn\s*=\s*TRUE|method\.random\.ci\s*=\s*['\"]HK['\"])")
        for c in calls:
            if c.name not in _meta_r_funcs:
                continue
            call_txt = _tokens_text(c.raw_tokens)
            if _knha_rx.search(call_txt):
                continue
            # Check small K<=3 context in script or literal 2-3 element vector
            small_k_hint = bool(
                re.search(r"(?i)\b(?:k|n_studies|n_cohorts)\s*(?:<=?\s*[23]\b|==\s*[23]\b|=\s*[23]\b)", code_joined)
                or re.search(r"\bc\s*\(\s*[^,()]+,\s*[^,()]+(?:,\s*[^,()]+)?\s*\)", call_txt)
            )
            if small_k_hint or strict:
                findings.append(
                    {
                        "file": str(path),
                        "line": c.line,
                        "rule": "META_K_LE3_WALD_WITHOUT_KNHA",
                        "severity": "CRITICAL",
                        "detail": (
                            f"R meta-analysis call {c.name}() lacks Knapp-Hartung adjustment "
                            "(test='knha' / hakn=TRUE); Wald z-inference is anti-conservative for K <= 3 "
                            "(add test='knha' or # META_K_GT3_VERIFIED: if K > 3)."
                        ),
                    }
                )

    # v3.2.1: FRAGMENTED_SMALL_FAMILY_BH_FDR (CRITICAL) in R scripts (incl. multiline data.table multi-key slicing)
    if "# FAMILY_WISE_FDR_SCOPE_VERIFIED:" not in comment_text and "# STRATIFIED_BH_FDR_JUSTIFIED:" not in comment_text:
        has_global_padj = bool(re.search(r"(?i)(?:global_?fdr|bh_fdr_global|fdr_global|padj_global)", code_joined))
        for idx_l, (ln_no, raw_ln) in enumerate(code_only_lines):
            if "p.adjust" not in raw_ln:
                continue
            win_stmt = " ".join(s for _, s in code_only_lines[idx_l : min(len(code_only_lines), idx_l + 6)])
            if re.search(r"p\.adjust\s*\([^)]*method\s*=\s*['\"](?:BH|fdr)['\"]", win_stmt, re.IGNORECASE):
                m_by = re.search(r"\bby\s*=\s*\.\s*\(([^)]+)\)", win_stmt)
                is_fine_slice = False
                if m_by:
                    by_cols = [x.strip() for x in m_by.group(1).split(",") if x.strip()]
                    if len(by_cols) >= 3 or any(re.search(r"(?i)(?:stratum|subgroup|cluster|bin|subfamily|lineage)", bc) for bc in by_cols):
                        is_fine_slice = True
                is_grouped_pipe = bool(re.search(r"group_by\s*\([^)]*\)\s*(?:%>%|\|>)\s*[^\n]*p\.adjust", code_joined))
                if (m_by and (not has_global_padj or is_fine_slice)) or (is_grouped_pipe and not has_global_padj):
                    findings.append(
                        {
                            "file": str(path),
                            "line": ln_no,
                            "rule": "FRAGMENTED_SMALL_FAMILY_BH_FDR",
                            "severity": "CRITICAL",
                            "detail": (
                                f"Grouped p.adjust(..., method='BH') at line {ln_no} slices multiple testing "
                                f"into fine subgroups ({m_by.group(1).strip() if m_by else 'group_by'}); "
                                "use layer-wide family BH-FDR or annotate # STRATIFIED_BH_FDR_JUSTIFIED:."
                            ),
                        }
                    )
                    break

    # v3.2.1: FORGED_GLOBAL_FDR_ALIAS (CRITICAL) & RAW_P_COPIED_INTO_BH_FDR (CRITICAL) in R
    for ln_no, raw_ln in code_only_lines:
        if re.search(r"(?i)(?:BH_FDR_Global|FDR_Global|Global_FDR)\s*(?::=|<-|=)\s*(?:[A-Za-z0-9_$.]+\$)?(?:BH_FDR|FDR|padj|p_adj|q_value)\b(?!\s*,)", raw_ln) and "p.adjust" not in raw_ln:
            findings.append(
                {
                    "file": str(path),
                    "line": ln_no,
                    "rule": "FORGED_GLOBAL_FDR_ALIAS",
                    "severity": "CRITICAL",
                    "detail": f"Line {ln_no} aliases local BH_FDR directly into global FDR column without recomputing p.adjust() globally.",
                }
            )
            break
    for ln_no, raw_ln in code_only_lines:
        if re.search(r"(?i)\b(?:BH_FDR|FDR|q_value|padj)\s*(?::=|<-|=)\s*(?:as\.numeric\s*\()?\s*(?:[A-Za-z0-9_$.]+\$)?(?:P_Value|P_Raw|P_Firth|p_val|raw_p|p_3m[a-z0-9_]*)\b", raw_ln) and "p.adjust" not in raw_ln:
            findings.append(
                {
                    "file": str(path),
                    "line": ln_no,
                    "rule": "RAW_P_COPIED_INTO_BH_FDR",
                    "severity": "CRITICAL",
                    "detail": f"Line {ln_no} copies raw unadjusted p-value directly into BH_FDR/FDR column without p.adjust().",
                }
            )
            break

    # v3.2.1: SILENT_PENALIZED_TO_MLE_FALLBACK (CRITICAL)
    if "# PENALIZED_FALLBACK_JUSTIFIED:" not in comment_text:
        has_firth_primary = bool(re.search(r"\bcoxphf\b", code_joined))
        if has_firth_primary:
            for ln_no, raw_ln in code_only_lines:
                if re.search(r"\b(?:survival::)?coxph\s*\(", raw_ln):
                    # Check surrounding context (preceding 15 lines) for LOPO/subgroup/bootstrap helper
                    ctx_start = max(0, ln_no - 16)
                    ctx_txt = "\n".join(text.splitlines()[ctx_start:ln_no])
                    if re.search(r"(?i)(?:sapply|lapply|lopo|p_sub|sd_sub|dd\s*<-\s*d\[-|boot|tryCatch|error\s*=\s*function|function\s*\(\s*(?:k|e|sd_sub|sub))", ctx_txt):
                        findings.append(
                            {
                                "file": str(path),
                                "line": ln_no,
                                "rule": "SILENT_PENALIZED_TO_MLE_FALLBACK",
                                "severity": "CRITICAL",
                                "detail": (
                                    f"Line {ln_no} silently falls back from penalized coxphf() to unpenalized survival::coxph() "
                                    "inside a LOPO/subgroup sensitivity loop (add coxphf() or # PENALIZED_FALLBACK_JUSTIFIED:)."
                                ),
                            }
                        )
                        break

    # v3.2.1: SILENT_COMPOSITE_VALUE_TRUNCATION (CRITICAL)
    if "# COMPOSITE_PRIMARY_LESION_VERIFIED:" not in comment_text:
        raw_all_lines = text.splitlines()
        for ln_no, raw_ln in code_only_lines:
            if re.search(r"strsplit\s*\([^)]*['\"][/+]['\"]\s*\)", raw_ln):
                win_lines = "\n".join(raw_all_lines[max(0, ln_no - 1): min(len(raw_all_lines), ln_no + 5)])
                if re.search(r"\[\s*1\s*\]", win_lines) and not re.search(r"\bsum\s*\(", win_lines):
                    findings.append(
                        {
                            "file": str(path),
                            "line": ln_no,
                            "rule": "SILENT_COMPOSITE_VALUE_TRUNCATION",
                            "severity": "CRITICAL",
                            "detail": (
                                f"Line {ln_no} splits a '/' or '+' composite clinical measurement and silently takes "
                                "only the first component [1] instead of summing or rejecting."
                            ),
                        }
                    )
                    break

    # v3.2.1: ASYMMETRIC_LANDMARK_EXCLUSION (CRITICAL) in R
    if "# SYMMETRIC_LANDMARK_EXCLUSION_VERIFIED:" not in comment_text:
        for ln_no, raw_ln in code_only_lines:
            if re.search(
                r"(?i)(?:is_pre_[a-z0-9_]*pd\b|Excluded_PD_le_|(?:==\s*['\"]PD['\"]|event\s*==\s*1)[^\n;]{0,100}(?:<=|<)\s*[^\n;]*(?:pb2|landmark))",
                raw_ln,
            ):
                findings.append(
                    {
                        "file": str(path),
                        "line": ln_no,
                        "rule": "ASYMMETRIC_LANDMARK_EXCLUSION",
                        "severity": "CRITICAL",
                        "detail": (
                            f"Line {ln_no} excludes pre-landmark subjects selectively on PD/event status "
                            "(asymmetric left-truncation bias; add # SYMMETRIC_LANDMARK_EXCLUSION_VERIFIED: if symmetric)."
                        ),
                    }
                )
                break

    # v3.3.1: FINEGRAY_MISSING_CLUSTER_ID (CRITICAL)
    if "# FINEGRAY_CLUSTER_VERIFIED:" not in comment_text:
        has_finegray_call = any(c.name == "finegray" for c in calls) or bool(re.search(r"\bfinegray\s*\(", code_joined))
        fg_data_vars: Set[str] = set()
        for a in assigns:
            if re.search(r"\bfinegray\s*\(", _tokens_text(a.rhs_tokens)):
                fg_data_vars.add(a.target)
        claims_robust_se = bool(re.search(r"(?:\bRobust_SE\b|\brobust_se\b)", code_joined))
        for c in calls:
            if c.name != "coxph":
                continue
            call_txt = _tokens_text(c.raw_tokens)
            has_cluster = (
                ("cluster" in c.kwargs)
                or ("id" in c.kwargs)
                or bool(re.search(r"\bcluster\s*\(", call_txt))
            )
            data_txt = _tokens_text(c.kwargs.get("data", []))
            uses_fgwt = bool(re.search(r"\bweights?\s*=\s*[^\s,)]*fgwt\b", call_txt, re.IGNORECASE))
            uses_fg_cols = bool(re.search(r"\b(?:fgstart|fgstop|fgstat|fgwt)\b", call_txt))
            uses_fg_var = any(re.search(rf"\b{re.escape(v)}\b", data_txt) for v in fg_data_vars) if fg_data_vars else False
            is_fg_cox = uses_fgwt or (has_finegray_call and (uses_fg_cols or uses_fg_var or "weights" in c.kwargs or "weight" in c.kwargs))
            if is_fg_cox and not has_cluster:
                robust_note = (
                    " (and reports Robust_SE without patient-level clustering)"
                    if claims_robust_se
                    else ""
                )
                findings.append(
                    {
                        "file": str(path),
                        "line": c.line,
                        "rule": "FINEGRAY_MISSING_CLUSTER_ID",
                        "severity": "CRITICAL",
                        "detail": (
                            f"Line {c.line} fits Fine-Gray coxph(..., weights=fgwt) without cluster=<id> or id=<id> "
                            f"patient-level robust variance clustering{robust_note}; split Fine-Gray intervals "
                            "require subject clustering (pass cluster=<patient_id> or id=<patient_id>)."
                        ),
                    }
                )
            elif not is_fg_cox and not has_cluster and claims_robust_se:
                has_robust_flag = bool(re.search(r"\brobust\s*=\s*(?:TRUE|T)\b", call_txt))
                if not has_robust_flag:
                    findings.append(
                        {
                            "file": str(path),
                            "line": c.line,
                            "rule": "FINEGRAY_MISSING_CLUSTER_ID",
                            "severity": "CRITICAL",
                            "detail": (
                                f"Line {c.line} outputs Robust_SE from coxph() without cluster=/id= clustering "
                                "or robust=TRUE variance estimation."
                            ),
                        }
                    )

    # P10-R5: INVALID_STOUFFER_ON_FISHER_Z
    if "# PRECISION_WEIGHTED_META_VERIFIED:" not in comment_text:
        has_fisher_z = bool(re.search(r"\b(?:atanh|fisherz|fisher_z)\b", code_joined, re.IGNORECASE))
        has_precision_wt = bool(
            re.search(
                r"(?:(?:\bn(?:_[a-z0-9_]+|s)?|\)|\]|\bsize|\bcount)\s*-\s*3(?:\.0)?\b|\bse_z\b|\bvar_z\b|\btau2\b|\brma\s*\(|\bmetacor\s*\(|\bivw\b)",
                code_joined,
                re.IGNORECASE,
            )
        )
        if has_fisher_z and not has_precision_wt:
            for ln_no, raw_ln in code_only_lines:
                if re.search(
                    r"sum\s*\((?:[^()]|\([^()]*\))*(?:atanh|fisherz|fisher_z|\bfz\b|\bz_vals?\b|\bz\b)(?:[^()]|\([^()]*\))*\)\s*/\s*sqrt\s*\(",
                    raw_ln,
                    re.IGNORECASE,
                ) or re.search(
                    r"mean\s*\((?:[^()]|\([^()]*\))*(?:atanh|fisherz|fisher_z|\bfz\b)(?:[^()]|\([^()]*\))*\)\s*\*\s*sqrt\s*\(",
                    raw_ln,
                    re.IGNORECASE,
                ):
                    findings.append(
                        {
                            "file": str(path),
                            "line": ln_no,
                            "rule": "INVALID_STOUFFER_ON_FISHER_Z",
                            "severity": "CRITICAL",
                            "detail": "Unweighted Stouffer combination of Fisher-z values (sum/sqrt(K)) ignores sample-size variance 1/(n-3)",
                        }
                    )
                    break

    # P10-R6: COMMENT_VS_CODE_UNIT_MISMATCH
    if declares_subject_unit and not has_desc_only and "# DESCRIPTIVE_CELL_LEVEL_ONLY:" not in comment_text:
        has_pb_r = any(c.name in _AGGREGATION_FUNCS for c in calls) or (
            any(c.name == "group_by" for c in calls) and any(c.name in {"summarise", "summarize"} for c in calls)
        )
        has_me_r = any(
            c.name in {"lmer", "glmer", "glmmTMB", "lme"} and any(t.text == "|" for t in c.raw_tokens)
            for c in calls
        )
        all_id_r = {t.text for t in tokens if t.kind in {"IDENT", "FUNC_CALL"}}
        has_cell_r = bool(all_id_r & _CELL_CONSTRUCT_TOKENS) or bool(
            re.search(r"\b(?:cells_df|spots_df|bins_df|cell_scores|spot_scores)\b|@meta\.data", code_joined)
        )
        if not has_pb_r and not has_me_r and has_cell_r:
            for a in assigns:
                if a.target.lower() in {"dof", "df", "df_resid", "deg_freedom"}:
                    rt = _tokens_text(a.rhs_tokens)
                    if re.search(r"(?:nrow|length|ncol)\s*\([^)]*(?:meta\.data|coldata|cells|spots|bins|seu|sce|expr)[^)]*\)\s*-\s*\d+", rt, re.IGNORECASE):
                        findings.append(
                            {
                                "file": str(path),
                                "line": a.line,
                                "rule": "COMMENT_VS_CODE_UNIT_MISMATCH",
                                "severity": "CRITICAL",
                                "detail": f"Declares subject-level # UNIT_OF_INFERENCE yet computes degrees of freedom '{a.target}' on cell/spot-level rows",
                            }
                        )
            for c in calls:
                if c.name in {"cor.test", "lm", "wilcox.test", "t.test"}:
                    ct = _tokens_text(c.raw_tokens)
                    if re.search(r"(?:meta\.data|coldata|cells_df|spots_df|bins_df|SingleCellExperiment|GetAssayData|FetchData)", ct, re.IGNORECASE):
                        findings.append(
                            {
                                "file": str(path),
                                "line": c.line,
                                "rule": "COMMENT_VS_CODE_UNIT_MISMATCH",
                                "severity": "CRITICAL",
                                "detail": f"Declares subject-level # UNIT_OF_INFERENCE yet runs '{c.name}()' directly on cell/spot/bin-level data without pseudobulk aggregation",
                            }
                        )

    # P10-R7: CONTRAST_DESIGN_MATRIX_ALIAS
    if "# CONTRAST_LINEAR_COMBO_VERIFIED:" not in comment_text:
        has_marg_r = any(c.name in {"emmeans", "contrast", "glht", "makeContrasts", "contrasts.fit", "avg_comparisons"} for c in calls)
        if not has_marg_r:
            has_complex_formula = bool(
                re.search(
                    r"~[^\n]*(?:is_?post|post\b|treatment|treated|\barm\b)[^\n]*(?:post_?log_?days|post_?days|post_?time|time_?post|days_?post|post_?r\b|post_?nr\b|post_?responder|:\s*[A-Za-z]|\*\s*[A-Za-z])",
                    code_joined,
                    re.IGNORECASE,
                )
            )
            has_overall_label = bool(
                re.search(r"(?:paired_post_vs_pre|overall_post_vs_pre|overall_effect|marginal_effect|post_vs_pre)", code_joined, re.IGNORECASE)
            )
            if has_complex_formula and has_overall_label:
                flagged_contrast_r = False
                for c in calls:
                    if c.name in {"results", "topTable", "coef", "summary", "lfcShrink"}:
                        ct = _tokens_text(c.raw_tokens)
                        if re.search(r"(?:coef|name)\s*=\s*['\"](?:is_?post|post|treatment|treated)['\"]", ct, re.IGNORECASE):
                            findings.append(
                                {
                                    "file": str(path),
                                    "line": c.line,
                                    "rule": "CONTRAST_DESIGN_MATRIX_ALIAS",
                                    "severity": "CRITICAL",
                                    "detail": f"Extracts single main-effect term in '{c.name}()' from an interaction/time-offset design matrix as an overall paired contrast without emmeans/makeContrasts",
                                }
                            )
                            flagged_contrast_r = True
                            break
                if not flagged_contrast_r and any(c.name in {"results", "topTable", "coef", "summary", "lfcShrink"} for c in calls):
                    m_br = re.search(r"\[{1,2}\s*['\"](?:is_?post|post|treatment|treated)['\"]\s*\]{1,2}", code_joined, re.IGNORECASE)
                    if m_br:
                        br_line = code_joined[: m_br.start()].count("\n") + 1
                        findings.append(
                            {
                                "file": str(path),
                                "line": br_line,
                                "rule": "CONTRAST_DESIGN_MATRIX_ALIAS",
                                "severity": "CRITICAL",
                                "detail": "Bracket-extracts single main-effect term from an interaction/time-offset design matrix as an overall paired contrast without emmeans/makeContrasts",
                            }
                        )

    # P10-R8: GENE_LEVEL_ULM_PSEUDOREPLICATION
    if "# PATIENT_LEVEL_ACTIVITY_TESTED:" not in comment_text:
        for c in calls:
            if c.name in {"run_ulm", "run_mlm", "run_wmean", "decouple"}:
                ct = _tokens_text(c.raw_tokens)
                if re.search(r"\b(?:logfc|log2fc|lfc|t_stat|tstat|wald|contrast|deg_df|de_res|de_df|diff_expr|toptable|stat_vec)\b", ct, re.IGNORECASE):
                    if re.search(r"\b(?:p_value|p_val|pval|padj|fdr|score)\b", code_joined, re.IGNORECASE):
                        findings.append(
                            {
                                "file": str(path),
                                "line": c.line,
                                "rule": "GENE_LEVEL_ULM_PSEUDOREPLICATION",
                                "severity": "CRITICAL",
                                "detail": f"'{c.name}()' runs on DE contrast vector; its gene-level p-values are pseudoreplicated without patient-level pseudobulk activity tests",
                            }
                        )

    # P10-R9: DOUBLE_CENSORED_ZERO_DELTA_OLS
    if "# DOUBLE_ZERO_CENSORING_HANDLED:" not in comment_text:
        has_zero_guard_r = bool(
            re.search(r"(?:==\s*0|>\s*0|!=\s*0|\bnonzero\b|\bnon_zero\b|\btobit\b|\bcensored\b|\bhurdle\b|\bzero_inflated\b|\bboth_zero\b|\bdouble_zero\b)", code_joined, re.IGNORECASE)
        )
        has_abund_ctx_r = bool(
            re.search(r"(?:count|abund|expr|freq|clonotype|fraction|proportion|prop_|_prop|umi|reads|cpm|tpm|density|tcr|bcr)", code_joined, re.IGNORECASE)
        )
        if not has_zero_guard_r and has_abund_ctx_r:
            delta_vars_r: Set[str] = set()
            for a in assigns:
                rt = _tokens_text(a.rhs_tokens)
                if "-" in rt and (
                    re.search(r"(?:post|on_?tx|t1|followup)", rt, re.IGNORECASE)
                    and re.search(r"(?:pre|baseline|t0)", rt, re.IGNORECASE)
                ):
                    delta_vars_r.add(a.target)
            if delta_vars_r:
                for c in calls:
                    if c.name in {"lm", "glm", "cor.test"}:
                        c_ids = {t.text for t in c.raw_tokens if t.kind == "IDENT"}
                        if c_ids & delta_vars_r:
                            findings.append(
                                {
                                    "file": str(path),
                                    "line": c.line,
                                    "rule": "DOUBLE_CENSORED_ZERO_DELTA_OLS",
                                    "severity": "CRITICAL",
                                    "detail": f"Paired delta {sorted(c_ids & delta_vars_r)} fed into '{c.name}()' without filtering/modeling double-left-censored (0 - 0 = 0) ties",
                                }
                            )

    # P10-R10: POST_HOC_SAP_SUBGROUP_RESCUE
    if "# EXPLORATORY_SUBGROUP_ONLY_NO_UPGRADE:" not in comment_text:
        _r_rescue_id_re = re.compile(
            r"^(?:any_ind_att|any_subgroup_sig|subgroup_rescue|rescue_confirmed|any_cohort_sig|any_stratum_sig|rescue_flag)$",
            re.IGNORECASE,
        )
        flagged_r_rescue = False
        for tok in tokens:
            if tok.kind == "IDENT" and _r_rescue_id_re.match(tok.text):
                findings.append(
                    {
                        "file": str(path),
                        "line": tok.line,
                        "rule": "POST_HOC_SAP_SUBGROUP_RESCUE",
                        "severity": "CRITICAL",
                        "detail": f"Post-hoc subgroup rescue flag '{tok.text}' detected; subgroup significance cannot override a refuted primary SAP verdict",
                    }
                )
                flagged_r_rescue = True
                break
        if not flagged_r_rescue:
            str_vals_r = {_unquote(t.text).strip().upper() for t in tokens if t.kind == "STRING"}
            if (str_vals_r & {"REFUTED", "OPPOSITE", "FAILED"}) and (str_vals_r & {"CONFIRMED", "SUPPORTED", "PASS", "VALIDATED"}):
                if re.search(
                    r"\b(?:subgroup|indication|stratum|any_cohort|rescue)\b[^\n]{0,140}['\"](?:CONFIRMED|SUPPORTED|PASS|VALIDATED)['\"]",
                    code_joined,
                    re.IGNORECASE | re.DOTALL,
                ):
                    findings.append(
                        {
                            "file": str(path),
                            "line": 1,
                            "rule": "POST_HOC_SAP_SUBGROUP_RESCUE",
                            "severity": "CRITICAL",
                            "detail": "Code upgrades a primary REFUTED/OPPOSITE/FAILED verdict to CONFIRMED/SUPPORTED/PASS via subgroup rescue logic",
                        }
                    )

    return findings, engine_used
