"""本地统计工具。也可用 python -m backend.analysis_tools 独立启动 stdio MCP 服务。"""
import csv
import io
import math
import statistics
from mcp.server.fastmcp import FastMCP

tools = FastMCP("NexusAI Analytics")


def parse_csv(raw: str):
    if len(raw) > 100000:
        raise ValueError("CSV 不能超过 10 万字符")
    try:
        rows = [r for r in csv.reader(io.StringIO(raw.lstrip("\ufeff")), strict=True) if r]
    except csv.Error as exc:
        raise ValueError("CSV 引号格式有误") from exc
    if not 3 <= len(rows) <= 1001 or any(len(row) != 2 for row in rows):
        raise ValueError("请提供两列 CSV，包含表头和 2 至 1000 行数据")
    if any(not cell.strip() or len(cell) > 80 for row in rows for cell in row):
        raise ValueError("每个单元格须有内容且不超过 80 个字符")
    try:
        values = [float(row[1]) for row in rows[1:]]
    except ValueError as exc:
        raise ValueError("第二列应为纯数字，单位请写在表头") from exc
    if not all(math.isfinite(v) and abs(v) <= 1e12 for v in values):
        raise ValueError("数值须为绝对值不超过 10¹² 的有限数")
    return rows[0][1].strip(), [r[0].strip() for r in rows[1:]], values


@tools.tool()
def summarize_series(csv_text: str) -> dict:
    """按输入顺序统计两列 CSV 的均值、极值及首尾变化。"""
    metric, labels, values = parse_csv(csv_text)
    return dict(metric=metric, count=len(values), mean=statistics.fmean(values),
                low=min(values), high=max(values), peak=labels[values.index(max(values))],
                first=values[0], last=values[-1], delta=values[-1]-values[0])


@tools.tool()
def analyze_changes(csv_text: str) -> dict:
    """在输入顺序中取绝对变化最大的一对相邻记录。并列时取最早的一对。"""
    _, labels, values = parse_csv(csv_text)
    end = max(range(1, len(values)), key=lambda i: abs(values[i] - values[i - 1]))
    first, last = values[end - 1], values[end]
    delta = last - first
    return dict(start=labels[end - 1], end=labels[end], first=first, last=last,
                delta=delta, absolute=abs(delta))


@tools.tool()
def check_limit(csv_text: str, limit: float) -> dict:
    """检查严格大于上限的观测值，返回次数和前五个对应标签。"""
    _, labels, values = parse_csv(csv_text)
    matches = [label for label, value in zip(labels, values) if value > limit]
    return dict(limit=limit, count=len(matches), labels=matches[:5])


if __name__ == "__main__":
    tools.run(transport="stdio")
