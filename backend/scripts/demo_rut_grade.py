# 车辙复测—路况评级联动演示：按需求场景逐步执行并打印回执。
# 运行：.venv/bin/python scripts/demo_rut_grade.py
import os
import sys
import tempfile

os.environ["WORKBENCH_DB"] = os.path.join(
    tempfile.mkdtemp(prefix="workbench-demo-"), "demo.sqlite3")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services import SERVICES  # noqa: E402
from app.store import store  # noqa: E402

rut = SERVICES["rut"]
grade = SERVICES["grade"]


def step(title):
    print(f"\n=== {title} ===")


def show(entry, msg):
    print(f"  → {msg}")
    return entry


def reading(no, line, depth, source):
    entry, missing = rut.create_entry({
        "车辙编号": no, "车道": "东行", "测线": line, "车辙深度": depth,
        "读数来源": source, "验收值": 10, "测量日期": "2026-12-05",
        "负责人": "检测员", "附注": "",
    })
    assert entry is not None, missing
    print(f"  登记读数 {no}：东行{line}测线 {depth}mm（{source}，验收值 10mm）")
    return entry


def print_receipt(receipt):
    print(f"  回执：{receipt['评级编号']} 东行 第{receipt['评级轮次']}轮 "
          f"总扣分 {receipt['总扣分']} 评定等级 {receipt['评定等级']}")
    for line in receipt["测线凭据"]:
        print(f"    测线{line['测线']}：采用读数{line['车辙编号']}"
              f"（{line['读数来源']}，{line['采用深度']:g}mm，验收值{line['验收值']:g}mm）"
              f"→ {line['超限判定']}，扣{line['扣分']:g}分")
        print(f"        采用理由：{line['采用理由']}")
        print(f"        其余合格读数：{line['其余合格读数']}")


step("1. 东行 A 测线录入两笔读数并校验合格（8mm 正式复测车 / 14mm 现场仪器）")
a8 = reading("RUT-A08", "A", 8, "正式复测车")
a14 = reading("RUT-A14", "A", 14, "现场仪器")
show(*rut.run_action(a8["id"], "校验合格"))
show(*rut.run_action(a14["id"], "校验合格"))

step("2. 并发确认测线依据：8mm 成功，14mm 被拒（同线仅一笔）")
show(*rut.run_action(a8["id"], "确认测线依据",
                     params={"评级轮次": 1, "采用理由": "正式复测车读数优先于现场接续仪器"}))
show(*rut.run_action(a14["id"], "确认测线依据", params={"评级轮次": 1}))

step("3. B 测线 12mm 校验合格并确认依据，待审清单同步")
b12 = reading("RUT-B12", "B", 12, "现场仪器")
show(*rut.run_action(b12["id"], "校验合格"))
show(*rut.run_action(b12["id"], "确认测线依据", params={"评级轮次": 1}))
for row in store.rows("gradepending"):
    if row["status"] == "待审":
        print(f"  待审凭据 {row['凭据编号']}：测线{row['测线']} 采用{row['采用读数']} "
              f"{row['采用深度']:g}mm {row['超限判定']} 拟定扣{row['拟定扣分']:g}分")

step("4. 提交前撤回 B 的校验 → B 不再具备有效测量资格")
show(*rut.run_action(b12["id"], "撤回校验"))

step("5. 独立测线 C 补录 12mm 并确认依据")
c12 = reading("RUT-C12", "C", 12, "现场仪器")
show(*rut.run_action(c12["id"], "校验合格"))
show(*rut.run_action(c12["id"], "确认测线依据", params={"评级轮次": 1}))

step("6. 同一请求一次评级确认（A、C）→ 拟签并保存回执")
g1, missing = grade.create_entry({
    "评级编号": "GRAD-E1", "车道": "东行", "评级轮次": 1,
    "采用测线": ["A", "C"], "评定日期": "2026-12-05", "负责人": "评级员", "附注": "",
})
assert g1 is not None, missing
print_receipt(g1["回执"])

step("7. 拟签后补交 A 的第三个读数 16mm → 补交回执写清实际采用、另开复核")
a16 = reading("RUT-A16", "A", 16, "现场仪器")
entry, msg = rut.run_action(a16["id"], "校验合格")
print(f"  → {msg}")
for ack in entry["补交回执"]:
    print(f"  补交回执：{ack['说明']}")
entry, msg = rut.run_action(a16["id"], "确认测线依据", params={"评级轮次": 2})
print(f"  → 复核未结案时确认依据：{msg}")

step("8. 8mm 认定作废 → 历史签字记录保留原值，另开复核")
entry, msg = rut.run_action(a8["id"], "认定作废", params={"作废原因": "复核认定读数失真"})
print(f"  → {msg}")
g1_after = grade.get_entry(g1["id"])
print(f"  复核标记：{g1_after['复核标记']}")
print("  重新打开第1轮签字记录（原值不变）：")
print_receipt(g1_after["回执"])

step("9. 新一轮评级（第2轮）：只按仍合格的读数办理")
show(*rut.run_action(a14["id"], "确认测线依据", params={"评级轮次": 2}))
show(*rut.run_action(c12["id"], "确认测线依据", params={"评级轮次": 2}))
g2, missing = grade.create_entry({
    "评级编号": "GRAD-E2", "车道": "东行", "评级轮次": 2,
    "采用测线": ["A", "C"], "评定日期": "2026-12-06", "负责人": "评级员", "附注": "",
})
assert g2 is not None, missing
print_receipt(g2["回执"])

step("10. 复核记录汇总")
for case in store.rows("rutreview"):
    print(f"  {case['复核编号']} [{case['status']}] {case['触发方式']}：{case['复核说明']}")
