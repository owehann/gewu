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
        parts = raw_ln.split("\t", 3)
        if len(parts) < 4:
            continue
        line1 = int(parts[0])
        col1 = int(parts[1])
        rtok = parts[2]
        txt = parts[3].replace(r"\t", "\t").replace(r"\n", "\n").replace(r"\\", "\\")
        if rtok == "LBB":
            tokens.append(RToken(line=line1, col=col1, kind="LBRACKET", text="["))
            tokens.append(RToken(line=line1, col=col1 + 1, kind="LBRACKET", text="["))
        else:
            kind, norm_txt = _map_rscript_token(rtok, txt)
            tokens.append(RToken(line=line1, col=col1, kind=kind, text=norm_txt))
    return tokens, None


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
            except Exception:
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
        except Exception:
            pass
    if _HAS_TREE_SITTER_R:
        try:
            toks, err = _tokenize_treesitter(text)
            return toks, "tree-sitter", err
        except Exception:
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
) -> Tuple[List[Dict[str, Any]], str]:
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

    # Core Rules on Calls: RANDOM, MISSING_UNIT_OF_INFERENCE, SILENT_FALLBACK, HARDCODED_PVALUE_OR_CLIP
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
            for rt in check_toks:
                if rt.kind == "NUMBER":
                    nv = _try_number(rt.text)
                    if nv is not None and abs(nv) > 0.0:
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
            if any(k in arg_txt for k in ("pval", "p_val", "pvalue", "fdr", "padj")):
                findings.append(
                    {
                        "file": str(path),
                        "line": c.line,
                        "rule": "HARDCODED_PVALUE_OR_CLIP",
                        "severity": "CRITICAL",
                        "detail": f"Artificial p-value/FDR clamping via '{c.name}()'",
                    }
                )

    # Assignment-level rules: HARDCODED_PVALUE_OR_CLIP & SCORE_DILUTION_BLEND & WITHIN_UNIT_ZSCORE
    z_vars: Set[str] = set()
    for a in assigns:
        rhs_txt = _tokens_text(a.rhs_tokens)
        rhs_low = rhs_txt.lower()
        t_low = a.target.lower()
        # SILENT_FALLBACK_CONSTANT via [is.na(x)] <- non_zero_number
        if not has_fallback_ok and "is.na" in _tokens_text(a.target_tokens):
            if len(a.rhs_tokens) == 1 and a.rhs_tokens[0].kind == "NUMBER":
                nv = _try_number(a.rhs_tokens[0].text)
                if nv is not None and abs(nv) > 0.0:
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
            if len(weights) >= 2 and abs(sum(weights) - 1.0) <= 0.05 and "+" in rhs_txt:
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
    return findings, engine_used
