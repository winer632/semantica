#!/usr/bin/env python3
"""
Semantica 快速体验 Demo — 端到端跑通整条流水线，全程本地、无需任何 API Key。

场景：一家银行的「供应商风控 AI 代理」。
      它读入尽调材料 → 抽出实体与关系 → 建成知识图谱 → 跑图分析
      → 把每一次 AI 决策记成可审计的图节点 → 追因果链 / 查判例 / 过合规策略
      → 导出 RDF/JSON → 存成 Explorer 可视化用的图文件。

运行：
    .venv/bin/python demo/quick_demo.py
然后：
    .venv/bin/semantica-explorer --graph demo_out/context_graph.json
"""

from __future__ import annotations

import json
import os
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
# 关掉进度条，让 demo 输出干净（Semantica 自带的开关）
os.environ.setdefault("SEMANTICA_DISABLE_PROGRESS", "1")

OUT = Path(__file__).resolve().parent.parent / "demo_out"
OUT.mkdir(exist_ok=True)


def title(n: str, s: str) -> None:
    print(f"\n\033[1;36m{'━' * 72}\n  第 {n} 步 · {s}\n{'━' * 72}\033[0m")


def kv(k: str, v) -> None:
    print(f"  {k:<26} {v}")


# ════════════════════════════════════════════════════════════════════════════
# 准备语料：三份「尽调材料」，写成文件，模拟真实的多来源摄取
# ════════════════════════════════════════════════════════════════════════════
DOCS = {
    "vendor_profile.txt": """
Northwind Analytics is a data infrastructure company founded by Maria Chen in 2014.
Northwind Analytics is located in Singapore.
Maria Chen is the CEO of Northwind Analytics.
David Okafor works for Northwind Analytics as Chief Security Officer.
Northwind Analytics provides cloud data pipelines to Meridian Bank.
""",
    "audit_note.txt": """
Meridian Bank is a regional bank located in Frankfurt.
Meridian Bank was founded by Klaus Berger in 1998.
Helena Voss works for Meridian Bank as Head of Vendor Risk.
Northwind Analytics acquired Cobalt Systems in 2022.
Cobalt Systems is located in Tallinn.
""",
    "incident_report.txt": """
Cobalt Systems reported a data breach in March 2023.
David Okafor investigated the incident for Northwind Analytics.
Meridian Bank suspended payments to Cobalt Systems in April 2023.
""",
}

for name, text in DOCS.items():
    (OUT / name).write_text(text.strip() + "\n", encoding="utf-8")


# ════════════════════════════════════════════════════════════════════════════
# 1. 摄取 (Ingest) —— 把散落的文件读进统一的 Source 对象
# ════════════════════════════════════════════════════════════════════════════
title("1", "摄取 Ingest：把多来源原始数据读进来")

from semantica.ingest import FileIngestor

ingestor = FileIngestor()
files = [ingestor.ingest_file(OUT / name, read_content=True) for name in DOCS]
for f in files:
    kv(f.name, f"{f.file_type}  ·  {len(f.content or '')} chars")


# ════════════════════════════════════════════════════════════════════════════
# 2. 解析 (Parse) —— 抽出纯文本与元数据
# ════════════════════════════════════════════════════════════════════════════
title("2", "解析 Parse：文档 → 结构化文本")

from semantica.parse import DocumentParser

parser = DocumentParser()
parsed_texts = []
for name in DOCS:
    doc = parser.parse_document(str(OUT / name))
    # parse_document 的返回键随文件类型变化：只有 full_text 是各格式通用的
    # （"text" 仅 .txt 有）。想直接拿字符串可以用 parser.extract_text(path)。
    content = doc.get("full_text") or doc.get("text") or ""
    parsed_texts.append(content)
    kv(name, f"{len(content)} chars 已解析")

corpus = "\n".join(parsed_texts)


# ════════════════════════════════════════════════════════════════════════════
# 3. 抽取 (Extract) —— 实体 + 关系，纯本地规则/模式，不调用任何 LLM
# ════════════════════════════════════════════════════════════════════════════
title("3", "抽取 Extract：NER + 关系抽取（本地，无需 API Key）")

from semantica.semantic_extract import NERExtractor, RelationExtractor

# method="ml" 走本地 spaCy（需 `python -m spacy download en_core_web_sm`）；
# 没装模型会自动降级到 "pattern"，同样不联网、不要 key。
ner = NERExtractor(method=["ml", "pattern"])
entities = ner.extract(corpus)
kv("抽到实体数", len(entities))
for e in entities[:14]:
    print(f"    • {e.text:<26} \033[35m{e.label:<10}\033[0m conf={e.confidence:.2f}")

rel = RelationExtractor(method="pattern", confidence_threshold=0.3)
relations = rel.extract(corpus, entities=entities)
kv("抽到关系数", len(relations))
for r in relations[:12]:
    subj = r.subject.text if hasattr(r.subject, "text") else r.subject
    obj = r.object.text if hasattr(r.object, "text") else r.object
    print(f"    • {subj} --[{r.predicate}]--> {obj}   conf={r.confidence:.2f}")


# ════════════════════════════════════════════════════════════════════════════
# 4. 建图 (Knowledge Graph) —— GraphBuilder 直接吃原始文本
# ════════════════════════════════════════════════════════════════════════════
title("4", "建图 Knowledge Graph：GraphBuilder 构建知识图谱")

from semantica.kg import GraphBuilder

builder = GraphBuilder(merge_entities=True, resolve_conflicts=True)
kg = builder.build(
    corpus,
    extract=True,
    ner_method="ml",              # 本地 spaCy；没模型自动降级
    extract_relations=True,
    relation_method="pattern",
    extract_triplets=True,
    triplet_method="pattern",
)
kv("KG 实体数", len(kg.get("entities", [])))
kv("KG 关系数", len(kg.get("relationships", [])))
kv("构建元数据", json.dumps(kg.get("metadata", {}), ensure_ascii=False)[:160])

print("\n  实体（含去重合并痕迹）:")
for ent in kg.get("entities", [])[:10]:
    merged = ent.get("metadata", {}).get("provenance", {}).get("merge_count")
    tag = f"  ←合并自 {merged} 处" if merged and merged > 1 else ""
    print(f"    • {str(ent.get('name')):<24} \033[35m{str(ent.get('type')):<10}\033[0m{tag}")

print("\n  关系:")
for r in kg.get("relationships", [])[:10]:
    print(f"    • {str(r.get('source')):<22} --[\033[33m{r.get('type')}\033[0m]--> "
          f"{r.get('target')}   conf={r.get('confidence', 0):.2f}")

(OUT / "knowledge_graph.json").write_text(
    json.dumps(kg, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
)
kv("已写出", "demo_out/knowledge_graph.json")


# ════════════════════════════════════════════════════════════════════════════
# 5. 图分析 (Analytics) —— 中心度 / 社区 / 连通性
# ════════════════════════════════════════════════════════════════════════════
title("5", "图分析 Analytics：中心度 · 社区发现 · 连通性")

from semantica.kg import GraphAnalyzer

analyzer = GraphAnalyzer()

centrality = analyzer.calculate_centrality(kg, centrality_type="degree")
rankings = centrality["centrality_measures"]["degree"]["rankings"]
print("  度中心度 Top 5（谁是这张图里的枢纽）:")
for item in rankings[:5]:
    bar = "█" * max(1, round(item["score"] * 30))
    print(f"    {item['node']:<24} {item['score']:.3f}  \033[36m{bar}\033[0m")

communities = analyzer.detect_communities(kg, algorithm="louvain")
comms = communities.get("communities", []) or []
kv("社区数（louvain）", len(comms))
for i, c in enumerate(comms[:4]):
    members = c.get("nodes", c) if isinstance(c, dict) else c
    print(f"    社区 {i}: {', '.join(map(str, list(members)[:6]))}")

conn = analyzer.analyze_connectivity(kg)
kv("连通分量数", conn.get("num_components"))
kv("最大分量规模", conn.get("largest_component_size"))
kv("节点 / 边", f"{conn.get('num_nodes')} / {conn.get('num_edges')}")


# ════════════════════════════════════════════════════════════════════════════
# 6. 决策智能 (Decision Intelligence) —— 这是 Semantica 真正的差异点
# ════════════════════════════════════════════════════════════════════════════
title("6", "决策智能 Decision Intelligence：每个 AI 决策都变成可审计的图节点")

from semantica.context import ContextGraph

graph = ContextGraph(advanced_analytics=True)

# 6.1 把 KG 里的实体也放进上下文图，决策就能挂到具体实体上
for ent in kg.get("entities", [])[:40]:
    node_id = str(ent.get("id") or ent.get("name"))
    graph.add_node(
        node_id,
        str(ent.get("type", "entity")).lower(),
        content=str(ent.get("name", node_id)),
    )
for r in kg.get("relationships", [])[:60]:
    src, tgt = str(r.get("source", "")), str(r.get("target", ""))
    if graph.has_node(src) and graph.has_node(tgt):
        graph.add_edge(src, tgt, str(r.get("type", "related_to")))

kv("上下文图节点", graph.stats().get("node_count"))
kv("上下文图边", graph.stats().get("edge_count"))

# 6.2 记录一串真实的决策链：尽调 → 发现事件 → 降级 → 暂停付款
d_onboard = graph.record_decision(
    category="vendor_onboarding",
    scenario="Northwind Analytics 申请成为 Meridian Bank 的核心数据管道供应商",
    reasoning="财务稳健、有 ISO 27001 认证、CSO David Okafor 背景良好；无历史违约",
    outcome="approved_tier_1",
    confidence=0.91,
    entities=["Northwind Analytics", "Meridian Bank"],
    decision_maker="vendor_risk_agent",
    metadata={"reviewer": "Helena Voss"},
)

d_acq = graph.record_decision(
    category="risk_reassessment",
    scenario="Northwind Analytics 于 2022 年收购 Cobalt Systems，供应链范围扩大",
    reasoning="被收购方 Cobalt Systems 位于爱沙尼亚，未纳入原尽调范围，继承风险未知",
    outcome="flagged_for_review",
    confidence=0.74,
    entities=["Northwind Analytics", "Cobalt Systems"],
    decision_maker="vendor_risk_agent",
    metadata={"trigger": "M&A"},
)

d_breach = graph.record_decision(
    category="incident_response",
    scenario="Cobalt Systems 于 2023 年 3 月发生数据泄露",
    reasoning="泄露发生在已纳入供应链的实体上；影响范围含客户数据管道",
    outcome="escalate_to_tier_3",
    confidence=0.96,
    entities=["Cobalt Systems", "Northwind Analytics"],
    decision_maker="incident_agent",
    metadata={"severity": "high"},
)

d_suspend = graph.record_decision(
    category="payment_control",
    scenario="是否暂停向 Cobalt Systems 付款",
    reasoning="Tier-3 升级 + 未闭环的泄露事件，触发合同第 12 条中止条款",
    outcome="suspend_payments",
    confidence=0.88,
    entities=["Cobalt Systems", "Meridian Bank"],
    decision_maker="vendor_risk_agent",
    metadata={"clause": "12"},
)

# 6.3 把决策之间的因果关系显式连起来
graph.add_causal_relationship(d_onboard, d_acq, "INFLUENCED")
graph.add_causal_relationship(d_acq, d_breach, "INFLUENCED")
graph.add_causal_relationship(d_breach, d_suspend, "CAUSED")

print(f"\n  已记录 4 个决策，并连成因果链：")
print(f"    {d_onboard[:8]}(准入) → {d_acq[:8]}(并购复评) → "
      f"{d_breach[:8]}(泄露升级) → {d_suspend[:8]}(暂停付款)")

# 6.4 「为什么会停付款？」—— 沿因果边回溯完整祖先链
print("\n  \033[1m❯ 回溯：为什么最后决定暂停付款？（沿因果边上溯）\033[0m")
upstream = graph.get_causal_chain(d_suspend, direction="upstream", max_depth=10)
if upstream:
    for d in upstream:
        print(f"    ← [{d.category}] {d.scenario[:44]}")
        print(f"        理由: {d.reasoning[:52]}")
        print(f"        结论: \033[1m{d.outcome}\033[0m  (置信度 {d.confidence})")
else:
    print("    (无上游决策)")

print("\n  \033[1m❯ 正向：这个准入决策，往下游导致了什么？\033[0m")
for d in graph.get_causal_chain(d_onboard, direction="downstream", max_depth=10):
    print(f"    → [{d.category}] {d.scenario[:44]} ⇒ \033[1m{d.outcome}\033[0m")

# 6.5 判例检索：来了个新案子，历史上有没有先例可循？
print("\n  \033[1m❯ 判例检索：新来一个「某供应商泄露，要不要停付款」，历史上有先例吗？\033[0m")
similar = graph.find_similar_decisions(
    "Cobalt Systems 发生泄露 是否暂停付款",
    max_results=3,
    min_similarity=0.02,   # 内置是词面相似；挂上向量库后会走语义检索
)
for s in (similar or [])[:3]:
    d = s.get("decision", {})
    print(f"    • 相似度 {s.get('similarity', 0):.3f}  [{d.get('category')}] "
          f"{str(d.get('scenario'))[:40]} → \033[1m{d.get('outcome')}\033[0m")
if not similar:
    print("    (无匹配先例)")

# 6.6 影响分析：这个决策往下游影响了什么？（带打分拆解）
print("\n  \033[1m❯ 影响分析：并购复评这个决策，影响面有多大？\033[0m")
impact = graph.analyze_decision_impact(d_acq)
kv("受影响决策总数", impact.get("total_influenced"))
for item in impact.get("influence_scores", [])[:4]:
    b = item.get("score_breakdown", {})
    print(f"    • {item['score']:.3f}  [{item['category']}] {item['scenario'][:34]}")
    print(f"        拆解: 实体重叠 {b.get('entity_overlap', 0):.2f} · "
          f"同类 {b.get('category_match', 0):.2f} · 时间邻近 {b.get('temporal_proximity', 0):.2f}"
          f"  ({'直接' if item.get('is_direct') else '间接'})")

# 6.7 合规闸门：这个决策符合策略吗？
decision_payload = {
    "category": "payment_control",
    "confidence": 0.88,
    "decision_maker": "vendor_risk_agent",
    "outcome": "suspend_payments",
    "reasoning": "Tier-3 升级 + 未闭环的泄露事件，触发合同第 12 条中止条款",
}


def show_policy(label: str, result: dict) -> None:
    ok = result.get("compliant")
    flag = "\033[1;32m✔ 放行\033[0m" if ok else "\033[1;31m✘ 拦截\033[0m"
    print(f"    {label}: {flag}")
    for v in result.get("violations", []):
        print(f"        \033[31m违规: {v}\033[0m")
    for w in result.get("warnings", []):
        print(f"        \033[33m告警: {w}\033[0m")


print("\n  \033[1m❯ 合规闸门：同一个决策，过不过策略取决于策略怎么写\033[0m")
# (a) 内置默认策略：只认 approved / rejected / flagged 三种结论
show_policy("默认策略", graph.check_decision_rules(decision_payload))

# (b) 换成本机构自己的风控策略 → 同一个决策就合规了
show_policy("本机构风控策略", graph.check_decision_rules(decision_payload, rules={
    "min_confidence": 0.80,
    "required_outcomes": ["approved_tier_1", "flagged_for_review",
                          "escalate_to_tier_3", "suspend_payments"],
    "required_metadata": ["decision_maker"],
    "max_reasoning_length": 1000,
}))

# (c) 一个置信度不达标的决策 → 被拦下
show_policy("低置信度决策", graph.check_decision_rules(
    {**decision_payload, "confidence": 0.42}, rules={
        "min_confidence": 0.80,
        "required_outcomes": ["suspend_payments"],
        "required_metadata": ["decision_maker"],
        "max_reasoning_length": 1000,
    }))

# 6.8 决策总览
print("\n  \033[1m❯ 决策总览\033[0m")
summary = graph.get_decision_summary()
print(f"    {json.dumps(summary, ensure_ascii=False, indent=6, default=str)[:600]}")


# ════════════════════════════════════════════════════════════════════════════
# 7. 推理 (Reasoning) —— 确定性前向链推理，可解释，不是黑箱
# ════════════════════════════════════════════════════════════════════════════
title("7", "推理 Reasoning：确定性规则推理 + 可解释路径")

from semantica.reasoning import Reasoner

reasoner = Reasoner()

# 已知事实（写成 predicate(args) 形式）
for fact in [
    "acquired(Northwind, Cobalt)",
    "had_breach(Cobalt, 2023-03)",
    "depends_on(Meridian, Northwind)",
]:
    reasoner.add_fact(fact)

# IF-THEN 规则，变量用 ?name
for rule in [
    "IF acquired(?parent, ?child) AND had_breach(?child, ?when) "
    "THEN carries_risk_from(?parent, ?child)",
    "IF depends_on(?bank, ?vendor) AND carries_risk_from(?vendor, ?src) "
    "THEN is_exposed_to(?bank, ?src)",
]:
    reasoner.add_rule(rule)

print("  已知事实:")
for f in sorted(reasoner.facts):
    print(f"    • {f}")

inferences = reasoner.forward_chain()
print("\n  \033[1m推导出的新事实（含推理依据，不是黑箱）:\033[0m")
for inf in inferences:
    print(f"    \033[1;33m✦ {inf.conclusion}\033[0m   (置信度 {inf.confidence})")
    print(f"      ← 规则 {inf.rule_used.rule_id if inf.rule_used else '?'}"
          f" · 依据: {', '.join(inf.premises)}")


# ════════════════════════════════════════════════════════════════════════════
# 8. 溯源 (Provenance) —— 每条事实都能回答「你从哪儿知道的？」
# ════════════════════════════════════════════════════════════════════════════
title("8", "溯源 Provenance：W3C PROV-O 血缘，可提交给监管")

from semantica.provenance import ProvenanceManager

# 每次跑都从干净的审计库开始，结果可复现
audit_db = OUT / "audit.db"
audit_db.unlink(missing_ok=True)
prov = ProvenanceManager(storage_path=str(audit_db))

# entity_id 直接用抽取器给出的实体名（含空格）。export_prov() 会对 URI 做
# 百分号转义，所以 "Cobalt Systems" 这类名字可以原样传入。
prov.track_entity(
    "Northwind Analytics",
    source="demo_out/vendor_profile.txt",
    metadata={"extractor": "NERExtractor(ml)", "confidence": 0.92},
)
prov.track_entity(
    "Cobalt Systems",
    source="demo_out/audit_note.txt",
    metadata={"extractor": "NERExtractor(ml)", "confidence": 0.88},
)
prov.track_entity(
    "Cobalt Systems",
    source="demo_out/incident_report.txt",
    metadata={"extractor": "NERExtractor(ml)", "confidence": 0.95,
              "note": "同一实体的第二个来源 → 形成修订历史"},
)

print("  \033[1m❯ 「Cobalt Systems」这条事实，我们到底从哪儿知道的？\033[0m")
for src in prov.get_all_sources("Cobalt Systems"):
    print(f"    • {src.get('source')}   记录于 {str(src.get('timestamp'))[:19]}"
          f"   置信度 {src.get('confidence')}")

print("\n  \033[1m❯ 修订历史（同一实体被多个来源更新）\033[0m")
for rev in prov.revision_history("Cobalt Systems"):
    print(f"    • {json.dumps(rev, ensure_ascii=False, default=str)[:150]}")

prov_ttl = prov.export_prov(format="turtle")
(OUT / "provenance_prov-o.ttl").write_text(prov_ttl, encoding="utf-8")
kv("PROV-O 已导出", f"demo_out/provenance_prov-o.ttl ({len(prov_ttl)} chars)")
print("  预览:")
for line in prov_ttl.splitlines()[:10]:
    print(f"    {line}")


# ════════════════════════════════════════════════════════════════════════════
# 9. 导出 (Export) —— RDF / JSON，给审计和下游系统用
# ════════════════════════════════════════════════════════════════════════════
title("9", "导出 Export：RDF Turtle · JSON")

from semantica.export import RDFExporter

rdf = RDFExporter()
rdf.export_knowledge_graph(kg, OUT / "knowledge_graph.ttl", format="turtle")
rdf.export_knowledge_graph(kg, OUT / "knowledge_graph.jsonld", format="jsonld")

turtle = (OUT / "knowledge_graph.ttl").read_text(encoding="utf-8")
kv("RDF Turtle", f"demo_out/knowledge_graph.ttl ({len(turtle)} chars)")
kv("JSON-LD", "demo_out/knowledge_graph.jsonld")
print("  预览:")
for line in turtle.splitlines()[:12]:
    print(f"    {line}")


# ════════════════════════════════════════════════════════════════════════════
# 10. 存盘 —— 生成 Explorer 可视化用的图文件
# ════════════════════════════════════════════════════════════════════════════
title("10", "存盘 → 打开可视化工作台")

graph_file = OUT / "context_graph.json"
graph.save_to_file(str(graph_file))
kv("上下文图已保存", f"demo_out/context_graph.json")
kv("最终统计", json.dumps(graph.stats(), ensure_ascii=False, default=str)[:200])

print(f"""
\033[1;32m✔ Demo 跑完了。\033[0m  产物都在 demo_out/：
    knowledge_graph.json / .ttl / .jsonld   知识图谱（RDF Turtle、JSON-LD）
    provenance_prov-o.ttl                   W3C PROV-O 血缘
    context_graph.json                      上下文图（含 4 个决策节点 + 因果边）
    audit.db                                溯源审计库（SQLite）

下一步，打开浏览器版图谱工作台，用鼠标玩：

    \033[1mSEMANTICA_ALLOW_ANONYMOUS=true \\
      .venv/bin/semantica-explorer --graph demo_out/context_graph.json\033[0m

注意那个环境变量是必须的：Explorer 的 API 默认拒绝未认证请求，本地开发要么
设 SEMANTICA_ALLOW_ANONYMOUS=true，要么设 SEMANTICA_API_KEY（文档里没写这步）。

浏览器打开 http://127.0.0.1:8000
在里面可以：搜节点、拖拽图、看决策节点的因果链、看溯源、跑图分析。
""")
