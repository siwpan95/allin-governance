#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""训练 TextCNN（CPU 可跑，分钟级）。

## 用法

```bash
# 需要 torch：pip install 'allin-governance[ml]'
allin-governance ml train --docs <文档枢纽> --out model.pt
```

## 诚实的设计约束

1. **语料只有 ~359 条** → 训练集约 250 条、验证集约 60 条。
   5 类基线 20%，**准确率 45–65% 是正常预期**，70%+ 要怀疑泄漏。
2. 所以本脚本**默认不做早停**（没那么多数据可早停），固定 8 epoch + 报 val 曲线。
3. **每次训练都打印基线**（多数类占比）—— 准确率不高于基线就是没学到东西。
4. 训练完**必须**报混淆矩阵中「最大的一格」，让人看见它到底把什么当成了什么。

## 为什么不 import torch 在模块顶层

同 `textcnn.py`：没装 torch 时本模块仍可被 import（CLI 能给出友好提示），
而不是抛一个看不懂的 ImportError。
"""
from __future__ import annotations

import datetime as _dt
import json
import pathlib
import random
import subprocess
from collections import Counter

from .dataset import load_memory, load_weak_supervised, split, stats
from .fallback import LABELS
from .textcnn import TORCH_AVAILABLE, build_vocab, encode


def train(docs_root: str, out_path: str, epochs: int = 8, max_len: int = 96,
          embed_dim: int = 64, n_filters: int = 64, lr: float = 1e-3,
          batch_size: int = 16, seed: int = 42, quiet: bool = False,
          include_weak: bool = False) -> dict:
    """训练并保存权重。返回指标 dict。

    Args:
        include_weak: 是否并上「规则弱监督」语料（2026-12-01 加）。
            不并时只用 `记录/记忆` 的 266 条（fact 类仅 20 条，训不动）；
            并上后实测 5,404 条、4 类、最少类 601 条。默认 False 保持旧行为。
    """
    if not TORCH_AVAILABLE:
        return {"ok": False, "error": "torch 未安装：pip install 'allin-governance[ml]'"}

    import torch
    import torch.nn.functional as F

    from .textcnn import TextCNN, tokenize

    # 写入方自己建目录：默认输出已改到 `<docs>/.ml/`，新机上该目录还不存在，
    # 「写入方假设读者已经把目录建好」是最常见的一种脆（2026-12-01 统一口径时补）。
    try:
        pathlib.Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:  # noqa: BLE001  建不了就直说，别训练完才发现存不下
        return {"ok": False, "error": f"无法创建输出目录 {pathlib.Path(out_path).parent}：{exc}"}

    def say(*a):
        if not quiet:
            print(*a)

    samples = load_memory(docs_root)
    if include_weak:
        weak = load_weak_supervised(docs_root)
        say(f"== 弱监督语料（规则打标）：{len(weak)} 条 → 并入后共 {len(samples) + len(weak)} 条")
        samples = samples + weak
    if not samples:
        return {"ok": False, "error": f"在 {docs_root} 下没抽到记忆条目（检查 记录/记忆/*.md）"}

    # 月账条目没有 tag（label=其他），**不参与训练**，避免把噪声当信号
    trainable = [s for s in samples if s.date]
    train_s, val_s = split(trainable)
    say(f"== 语料：抽到 {len(samples)} 条（可训 {len(trainable)}）→ "
        f"train {len(train_s)} / val {len(val_s)}")
    say(f"   训练集分布 {stats(train_s)}")
    say(f"   验证集分布 {stats(val_s)}")

    if len(train_s) < 50:
        return {"ok": False, "error": f"可训样本只有 {len(train_s)} 条，少于 50 不建议训练"}

    labels = [l for l in LABELS if any(s.label == l for s in train_s)]
    lab2idx = {l: i for i, l in enumerate(labels)}
    say(f"   类别（{len(labels)}）：{labels}")

    base = Counter(s.label for s in val_s).most_common(1)
    baseline = base[0][1] / max(1, len(val_s))
    say(f"   **基线（多数类占比）= {baseline:.3f}** —— 准确率不高于它就是没学到东西")

    vocab = build_vocab([s.text for s in train_s], max_size=20000, min_count=2)
    say(f"   词表 {len(vocab)}（tokenizer: 字+双字，零依赖）")

    def to_tensor(items):
        xs = torch.tensor([encode(s.text, vocab, max_len) for s in items])
        ys = torch.tensor([lab2idx[s.label] for s in items])
        return xs, ys

    xtr, ytr = to_tensor(train_s)
    xva, yva = to_tensor(val_s)

    torch.manual_seed(seed)
    model = TextCNN(len(vocab) + 1, len(labels), embed_dim=embed_dim,
                    n_filters=n_filters, kernels=(2, 3, 4), dropout=0.3)
    opt = torch.optim.Adam(model.parameters(), lr=lr)
    n_param = sum(p.numel() for p in model.parameters())
    say(f"   模型参数量 {n_param:,}")

    curve = []
    for ep in range(1, epochs + 1):
        model.train()
        idx = list(range(len(train_s)))
        random.Random(seed + ep).shuffle(idx)
        total = 0.0
        for i in range(0, len(idx), batch_size):
            b = idx[i:i + batch_size]
            opt.zero_grad()
            # 加权交叉熵（2026-12-01）：样本权重来自标签可信度。
            # 等价于 APO 的「不对称」——高不确定样本的梯度被压低，不主导训练。
            ce = F.cross_entropy(model(xtr[b]), ytr[b], reduction="none")
            w = torch.tensor([train_s[j].weight for j in b], dtype=ce.dtype)
            loss = (ce * w).mean()
            loss.backward()
            opt.step()
            total += float(loss) * len(b)
        tr_loss = total / max(1, len(train_s))

        model.eval()
        with torch.no_grad():
            pred = model(xva).argmax(dim=1)
        acc = float((pred == yva).float().mean()) if len(val_s) else 0.0
        curve.append({"epoch": ep, "train_loss": round(tr_loss, 4), "val_acc": round(acc, 4)})
        say(f"   epoch {ep:2d}  loss={tr_loss:.4f}  val_acc={acc:.3f}")

    # 混淆矩阵（只打印非零项里最大的几格）
    conf: Counter = Counter()
    model.eval()
    with torch.no_grad():
        pred = model(xva).argmax(dim=1).tolist()
    for p, s in zip(pred, val_s):
        conf[(s.label, labels[p])] += 1
    conf_rows = [{"true": k[0], "pred": k[1], "n": v}
                 for k, v in sorted(conf.items(), key=lambda x: -x[1]) if k[0] != k[1]]
    if conf_rows:
        say("   混淆（真 → 判）：" + " / ".join(
            f"{r['true']}→{r['pred']} {r['n']}" for r in conf_rows[:5]))
    else:
        say("   混淆：无（全部判对 —— 样本这么少的情况下要警惕泄漏）")

    blob = {"state_dict": model.state_dict(), "vocab": vocab, "labels": labels,
            "max_len": max_len,
            "meta": {"samples": len(train_s), "val": len(val_s), "baseline": round(baseline, 4),
                     "final_val_acc": curve[-1]["val_acc"], "curve": curve,
                     "corpus": "docs/记录/记忆 + 各机月账（月账无 tag 不入训）"}}
    torch.save(blob, out_path)

    # ---- 可复现元数据（2026-12-01 加）----
    # 权重不进 git（可重训的派生物），但「它从哪来」必须能查：
    # 语料在哪个 commit、规则在哪个 commit、超参、指标。
    # 依据是 ML 模型版本管理的通行做法「代码与文件分离 + 元数据完整」
    # （DVC/Git LFS 服务的是 GB 级权重；本模型 5.6MB，引入它们是过度设计）。
    try:
        from .stamps import stamps as _stamps

        _docs_root = pathlib.Path(docs_root).resolve()
        # 指纹截在「改了就得重训」的路径上，不截在仓 HEAD 上（见 stamps.py 的实测理由）
        _st = _stamps(_docs_root)
        _meta = {
            "trained_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "docs_root": str(_docs_root),
            "docs_commit": _st["docs_commit"],
            "rules_commit": _st["rules_commit"],
            "probe": _st["probe"],
            "labels": list(labels),
            "hyperparams": {"epochs": epochs, "max_len": max_len, "embed_dim": embed_dim,
                            "n_filters": n_filters, "lr": lr, "batch_size": batch_size,
                            "seed": seed, "include_weak": include_weak},
            "corpus": {"train": len(train_s), "val": len(val_s)},
            "metrics": {"val_acc": round(float(curve[-1]["val_acc"]), 4), "baseline": round(float(baseline), 4)},
        }
        pathlib.Path(str(out_path) + ".meta.json").write_text(
            json.dumps(_meta, ensure_ascii=False, indent=2), encoding="utf-8")
        say(f"== 元数据 {out_path}.meta.json（docs={(_meta['docs_commit'] or 'n/a')[:8]} "
            f"/ rules={(_meta['rules_commit'] or 'n/a')[:8]}）")
    except Exception as _exc:  # noqa: BLE001  元数据失败不该让训练成果作废
        say(f"== [warn] 元数据写入失败（{_exc}），权重仍可用")

    # ---- content-addressed 版本 + manifest（2026-12-01，R1-A）----
    # 调研的硬警告：**不要覆盖 latest 路径** —— 缓存了旧文件的服务会静默用陈旧权重，
    # 且新版本坏了没法回退。正解是 content-addressed 命名（带来源 commit），历史永不覆盖。
    # manifest（.ml/current.json）承担 gateway 的角色：调用方读它拿"当前激活哪个权重"，
    # 而不是硬编码文件名。
    # 最终落盘路径：重命名后要说改后的名字。
    # 以前固定打印 `out_path`，于是日志说「已存 textcnn.pt」，盘上却只有
    # `textcnn-<docs8>-<rules8>.pt` ——**报告与实际不一致**，与 router 的 `@ None` 同一个毛病。
    _final = pathlib.Path(out_path)
    try:
        _manifest = pathlib.Path(out_path).parent / "current.json"
        _was = {}
        if _manifest.is_file():
            try:
                _was = json.loads(_manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                _was = {}
        # 版本化文件名：textcnn-<docs8>-<rules8>.pt（同一对 commit 重训会覆盖同名，
        # 但那是"同一输入的确定性重跑"，不是"latest 被悄悄替换"）
        _tag = f"{(_meta['docs_commit'] or 'nodocs')[:8]}-{(_meta['rules_commit'] or 'norules')[:8]}"
        _versioned = pathlib.Path(out_path).parent / f"textcnn-{_tag}.pt"
        if pathlib.Path(out_path) != _versioned and pathlib.Path(out_path).is_file():
            pathlib.Path(out_path).replace(_versioned)
            say(f"== 权重按 content-addressed 命名：{_versioned.name}")
        if _versioned.is_file():
            _final = _versioned
        if _versioned != pathlib.Path(str(_versioned) + "") and not _versioned.is_file():
            # out_path 已是版本化名（调用方自己给对了）就不动
            pass
        _cur = {
            "active": _versioned.name if _versioned.is_file() else pathlib.Path(out_path).name,
            "docs_commit": _meta["docs_commit"],
            "rules_commit": _meta["rules_commit"],
            "labels": list(labels),
            "metrics": _meta["metrics"],
            "trained_at": _meta["trained_at"],
            "previous": _was.get("active") if _was.get("active") else None,
        }
        _manifest.write_text(json.dumps(_cur, ensure_ascii=False, indent=2), encoding="utf-8")
        say(f"== manifest 已更新：{_manifest}（active={_cur['active']}）")
    except Exception as _exc:  # noqa: BLE001
        say(f"== [warn] manifest 写入失败（{_exc}）")
    say(f"\n== 已存 {_final}（val_acc={curve[-1]['val_acc']:.3f}，基线 {baseline:.3f}）")

    return {"ok": True, "path": str(_final), "labels": labels,
            "train": len(train_s), "val": len(val_s), "baseline": round(baseline, 4),
            "val_acc": curve[-1]["val_acc"], "curve": curve, "confusions": conf_rows[:8],
            "params": n_param, "vocab": len(vocab)}


def evaluate(model_path: str, docs_root: str, quiet: bool = False,
             include_weak: bool = False) -> dict:
    """用已训权重在**全部可训样本**上跑一遍，报「模型 vs 规则」的一致率。

    一致率不是准确率 —— 它回答的是「底座和降级分歧多大」，
    分歧处正是判据该补的地方。
    """
    if not TORCH_AVAILABLE:
        return {"ok": False, "error": "torch 未安装"}
    import torch

    from .fallback import RuleClassifier
    from .textcnn import TextCNNClassifier

    # 2026-12-01：与 train 同口径支持弱监督语料；否则 eval 永远只测 266 条，
    # 而模型是在 5,913 条上训的 —— 两者不是同一个分布，评估结论会误导。
    all_samples = load_memory(docs_root)
    if include_weak:
        all_samples += load_weak_supervised(docs_root)
    samples = [s for s in all_samples if s.date]
    clf = TextCNNClassifier(model_path)
    if not clf.available():
        return {"ok": False, "error": f"权重不可用：{model_path}"}
    texts = [s.text for s in samples]
    preds = clf.predict(texts)
    rules = RuleClassifier().predict(texts)
    agree = sum(1 for a, b in zip(preds, rules) if a.label == b.label)
    acc_model = sum(1 for p, s in zip(preds, samples) if p.label == s.label)
    acc_rule = sum(1 for p, s in zip(rules, samples) if p.label == s.label)
    n = max(1, len(samples))
    result = {"ok": True, "n": len(samples),
              "model_acc": round(acc_model / n, 4), "rule_acc": round(acc_rule / n, 4),
              "agreement": round(agree / n, 4)}
    if not quiet:
        print(f"== 评估（{len(samples)} 条）")
        print(f"   TextCNN 准确率 {result['model_acc']:.3f}")
        print(f"   规则降级准确率 {result['rule_acc']:.3f}")
        print(f"   两者一致率   {result['agreement']:.3f}（分歧 {len(samples) - agree} 条）")
        print("   → 分歧处是判据该补的地方，不是模型该背的锅")
    return result
