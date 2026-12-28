"""Structural checks only. A matching source number does not prove a claim."""
import re

REFERENCE = re.compile(r"\[([0-9]+)\]")


def citation_warning(text, source_count):
    numbers = REFERENCE.findall(text)
    if source_count and not numbers:
        return "回答未标注来源编号，请对照下方原文核实。"
    if not set(numbers).issubset(str(i) for i in range(1, source_count+1)):
        return "回答中有不存在的引用编号，请核对原文。"
    return ""


def fact_slots(stats, alerts):
    facts = {
        "{记录数}": f"共 {stats['count']} 条记录",
        "{均值}": f"均值为 {stats['mean']:.6g}",
        "{峰值}": f"峰值为 {stats['high']:.6g}",
        "{最低值}": f"最低值为 {stats['low']:.6g}",
        "{首尾变化}": f"首尾变化为 {stats['delta']:+.6g}",
    }
    if alerts:
        facts["{超限}"] = f"严格大于 {alerts['limit']:g} 的记录有 {alerts['count']} 条"
    return facts


def fill_summary(summary, facts, source_count):
    """Only expand server-computed facts after checking the editor's template."""
    text = summary.strip()
    warnings = []
    issue = citation_warning(text, source_count)
    if issue:
        warnings.append(issue)
    remaining = REFERENCE.sub("", text)
    if any(c.isdigit() for c in remaining):
        warnings.append("解读包含未经统计工具填入的数字。")
    if not any(slot in text for slot in facts):
        warnings.append("解读未使用本次任务的统计字段。")
    for slot, value in facts.items():
        remaining = remaining.replace(slot, "")
        text = text.replace(slot, value)
    if any(c in remaining for c in "{}[]"):
        warnings.append("解读包含未知统计字段或不规范的引用。")
    if warnings:
        return "", dict(status="warning", warnings=warnings)
    return text, dict(status="checked", warnings=[])
