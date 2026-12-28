"""仅用三份示例文档评估，不读取用户数据库。运行 python -m backend.evaluate。"""
import os

if __name__ == "__main__":
    os.environ["DATABASE_URL"] = "sqlite://"
    from backend.main import SAMPLES
    from backend.retrieval import encode, rank
    parts = [dict(doc=i, part=1, page=None, name=s["name"], body=s["content"],
                  embedding=encode([s["content"]])[0].tobytes()) for i, s in enumerate(SAMPLES)]
    cases = [("行动项", 0), ("温度告警", 1), ("上传文档", 2),
             ("谁来整理客户意见", 0), ("设备过热时会保存哪些信息", 1),
             ("支持哪些文件格式", 2), ("番茄牛肉怎么煮", None)]
    correct = 0
    for query, expected in cases:
        hits = rank(query, parts)
        result = hits[0]["doc"] if hits else None
        correct += result == expected
        print(query, "expected", expected, "found", result, hits[0]["cosine"] if hits else "-")
    print("Correct:", correct, "/", len(cases))
