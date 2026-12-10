# 删除证据 · cd18bb3（evidence/tnt-flow.jsonl）

- 提交：`cd18bb365fd42fbbf3e23271bbbe491641d04d7d`
- 提交信息首行：`fix(governance): g01 清零（0 blocking）+ g05 清零（0 blocking）`
- 删除路径：`evidence/tnt-flow.jsonl`（整文件，删除时 23 行）
- 同提交内其它改动：`.gitignore`（+5，补 `.env` / `*.pem` / `*.key`）、`tools/tnt_gates_ledger.py`（脱敏正则修正）、未删除任何 `src/` 或 `kernel/` 代码
- 结论：**无损**。被删的是运行时台账的上一轮快照（且那 23 行把本机绝对路径原样入账），生成器在同一提交内被修好，**紧接的 b32c434 用同一工具逐项重生成**，此后每轮全跑追加。
- 待办：本表需并入 `cd18bb3` 的提交信息才能被 `g08-deletion-evidence` 机械识别（门禁只读 `git log -1 --format=%B`，不读工作树）。落地方式见文末。

## 功能面 × 接任者

| 功能面 | 接任者 | 证据 |
| --- | --- | --- |
| 门禁全跑入账台账（`evidence/tnt-flow.jsonl`，每行一条 `tnt-recheck` 事件：subject / ok / digest / why / ts） | `tools/tnt_gates_ledger.py` 重生成，`b32c434` 已产出同形文件（23 行，23 个 subject 与删除前**逐项相同**） | 核实 1、核实 2 |
| 台账每行的 sha256 摘要与 ok/why 结论 | 同一工具按当次门禁输出现算（`hashlib.sha256`，行内 `digest` 字段），任何人复跑 `npm run check:governance` 即可重算 | 核实 3 |
| 台账口径：不得把本机绝对路径入账（该 23 行正是未脱敏的旧轮次） | `cd18bb3` 内修好的脱敏正则（`tools/tnt_gates_ledger.py`）+ `b32c434` 简化为 `[A-Za-z]:\S*`；此后各轮以 `<path>` 占位 | 核实 4 |

> 该文件是**生成物**，不是手工数据：它只记录"最近一轮全跑"的入账结果，历史轮次不承担归档职责（真要追溯是 `git log -p` 的事）。删掉旧快照不产生任何无法重建的信息。

## 核实（均可复跑）

### 核实 1 · 删除前是整文件 23 行

```bash
git show cd18bb3^:evidence/tnt-flow.jsonl | wc -l      # 23
git show cd18bb3:evidence/tnt-flow.jsonl               # fatal: path ... exists on disk, but not in 'cd18bb3'
git show cd18bb3 --stat -- evidence/tnt-flow.jsonl     # 1 file changed, 23 deletions(-)
```

### 核实 2 · 下一提交逐项重生成（同一批 23 个事件主体）

```bash
git show cd18bb3^:evidence/tnt-flow.jsonl | python -c "import sys,json;print(','.join(json.loads(l)['subject'] for l in sys.stdin))"
git show b32c434:evidence/tnt-flow.jsonl  | python -c "import sys,json;print(','.join(json.loads(l)['subject'] for l in sys.stdin))"
```

两次输出完全相同（23 项）：

```
g00_meta,g01_paths,g03_credentials,g04_push_evidence,g05_hygiene,g06_numbering,g07_doc_freshness,
g08_deletion_evidence,g09_python_hygiene,g10_failloud_probe,g11_undef_names,g12_integrity,
g13_docs_only,g14_preset,g15_docs_contract,g16_skill_preset_parity,g17_registry,g18_exceptions,
g19_docs_refs,g20_facts,g21_doc_audit,g22_review_evidence,g23_skill_routing
```

### 核实 3 · 之后单调追加，无一行是手工补的

```bash
for c in b32c434 427ff46 51a7bf0 eb7c65b e6ed9e1 3955422 3ff2305 8dd8193; do
  printf "%s=" "$c"; git show $c:evidence/tnt-flow.jsonl | wc -l
done
```

实测：`23 → 46 → 69 → 115 → 161 → 184 → 207 → 230`（每次全跑一行/门禁，只增不改）。

### 核实 4 · 旧轮次确实在泄漏本机路径，重生成后已脱敏

```bash
git show cd18bb3^:evidence/tnt-flow.jsonl | grep -oE '[A-Za-z]:\\[^" ]*' | head   # 命中 2 处盘符路径
git show cd18bb3^:evidence/tnt-flow.jsonl | grep -c '<path>'                      # 0
git show b32c434:evidence/tnt-flow.jsonl  | grep -c '<path>'                      # 19
```

即：被删的 23 行里有未脱敏的本机绝对路径，`b32c434` 起的重生成结果以 `<path>` 占位。**这次删除是"止损"，不是能力退役。**

## 落地方式（把证据放回它被机械读取的位置）

门禁判的是提交信息，不是本文件。把下表并入 `cd18bb3` 的 message 末尾即可（表头须含「功能面」「接任者」，且 ≥2 行表格）：

```
功能面 × 接任者（删除证据，原件 evidence/deletions/cd18bb3.md）：
| 功能面 | 接任者 |
| --- | --- |
| 门禁全跑入账台账 evidence/tnt-flow.jsonl（23 行 tnt-recheck 事件） | tools/tnt_gates_ledger.py 重生成（b32c434 已产出 23 行，subject 序列逐项相同） |
| 行内 sha256 摘要与 ok/why 结论 | 同一工具按当次门禁输出现算，复跑 check:governance 可重算 |
| 台账口径（本机绝对路径不得入账） | cd18bb3 修好的脱敏正则 + b32c434 的 [A-Za-z]:\S*，此后以 <path> 占位 |
```
