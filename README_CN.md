# 格物 · Gewu（中文指南）

**面向可验证自主科研的零依赖实证内核（`L0–L3` 科学取证 + 签名证据包）**

`格物 (gewu)`（由 `ANCHOR-Research-OS` 演化定名）采用纯 **Python 3.9+ 标准库 + 模块化 `SKILL.md`** 实现，零第三方运行依赖，作为**「格物 · 丹青 · 文枢」**三器科研套件的上游实证底座：

1. **格物 (`gewu`)**：专攻**科学是不是真的**（`L0–L3` 物理门禁、推断单元锁定、假设锦标赛、盲评证伪竞技场、10 条 AST/表格/裁决法医审计与隐私扫描），向下游输出只读可验证的真相账本与签名证据包。
2. **丹青 (`danqing`，含原间架 `jianjia`)**：专攻**图表好不好看且不失真**（多面板排版、无损矢量配色、出版级三线表与跨模态验真证书）。
3. **文枢 (`wenshu`)**：专攻**文章怎么讲好故事**（体裁路由、正文撰写、去 AI 腔审计、引用格式与 `.docx` 编译），严格只读消费 `gewu` 导出的账本与证据包。

---

## 核心能力与门禁体系

1. **`L0` 文献核验与反重复记忆**：`cite-check` 只读模式检索本地 Zotero 数据库并核验 Crossref DOI/撤稿标记；`RESEARCH_WIKI.md` 持久记录失败假设。
2. **`L1` 假设锦标赛与自动化设计探针（`probe-design`）**：算力投入前自动扫描原始 `metadata` 与 `probe/FASTA` 清单，拦截 `Batch ≡ Treatment` 共线性、`n ≤ 2` 伪重复、配对泄露与跨物种探针错配，机器生成 `DESIGN_AUDIT.json` 锁死推断作用域。
3. **`L2` 双轨隔离与盲评竞技场**：Track A 主线 `freeze`（SHA-256 冻结）+ `shadow-diff`（`< 5%` 漂移阈值）；Track B 探索 `exploratory/` 下 `sandbox-step` 支持非 Git 环境 SHA-256 快照字节级回滚并将每次 `KEEP/REVERTED` 试错计入 `research_world.sqlite`（`exploratory_trials` 透传至证据包）；盲评引入哈希链防篡改 `ARENA_LEDGER.jsonl`、单次开启锁（one-shot `blind-unseal`）、`verify-arena-ledger` 与前瞻 `lock-assay`。
4. **`L3` Python + R 双语 AST 法医审查与三权分立**：严禁自我审稿（`author != reviewer`）；`audit-code` 集成 `Rscript getParseData()` 原生语法树与纯 Python 平衡词法双引擎（拦截混杂批次 `Harmony/ComBat`、单细胞伪重复、R/Python 预切分泄露、多特征循环漏 `p.adjust` 与未预注册剔除样本）、`audit-endpoint-drift`、`audit-transcript` 与外部留出盲测 `run-calibration`。
5. **签名证据包与回审门禁（`export-evidence-pack` & `verify-evidence-binding`）**：从主表重算并校验 9 列 `CLAIMS_LEDGER.tsv`、锁死 `allowed_claim_scope` 与强制阴性发现（`mandatory_disclosure`），导出签名 `evidence_bundle.json` 喂给 **丹青** / **文枢**，并在成稿后核查零篡改、零越界与 `audit-privacy` 零泄露（正文写作与模板排版已完全交由文枢 `wenshu` 负责）。

---

## 快速验证

```bash
# 运行核心单元测试（含 ANCHOR 兼容垫片校验）
python3 -m unittest discover -s tests -v

# 初始化新课题治理脚手架
python3 scripts/gewu_cli.py init \
  --project-dir /path/to/project \
  --project-name "MyStudy" \
  --domain compbio \
  --unit-of-inference "subject (N=12)"

# 法医代码审查与隐私扫描
python3 scripts/gewu_cli.py audit-code --target-dir /path/to/project --strict
python3 scripts/gewu_cli.py audit-privacy --target-dir .
```
