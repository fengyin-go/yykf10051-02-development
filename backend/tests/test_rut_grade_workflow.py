# 车辙复测—路况评级联动口径测试
#
# 场景主线（与需求一致）：
# 东行 A 测线两笔校验合格读数 8/14mm（验收值 10mm），并发确认仅一笔成为测线依据；
# B 测线 12mm 在提交前撤回校验；独立测线 C 补录 12mm；同一请求一次评级确认（拟签）；
# 拟签后补交 A 的第三个读数，回执写清实际采用与是否另开复核；
# 8mm 被认定作废后历史签字记录保留原值，新一轮评级只按仍合格的读数办理。
import threading

import pytest

from app.services import SERVICES
from app.store import store

rut = SERVICES["rut"]
grade = SERVICES["grade"]

LANE = "东行"
LIMIT = 10


def make_reading(no, line, depth, source, lane=LANE):
    entry, missing = rut.create_entry({
        "车辙编号": no, "车道": lane, "测线": line, "车辙深度": depth,
        "读数来源": source, "验收值": LIMIT, "测量日期": "2026-12-05",
        "负责人": "检测员", "附注": "",
    })
    assert entry is not None, missing
    return entry


def validate(reading_id):
    entry, msg = rut.run_action(reading_id, "校验合格")
    assert entry is not None, msg
    return entry


def confirm_basis(reading_id, **params):
    return rut.run_action(reading_id, "确认测线依据", params=params)


def confirm_grade(no, round_no, lines, lane=LANE):
    return grade.create_entry({
        "评级编号": no, "车道": lane, "评级轮次": round_no,
        "采用测线": lines, "评定日期": "2026-12-05", "负责人": "评级员", "附注": "",
    })


def waiting_pending(lane=LANE):
    return [row for row in store.rows("gradepending")
            if row["车道"] == lane and row["status"] == "待审"]


class TestRutReviewGrading:
    def test_full_workflow(self):
        # 1) 东行 A 测线：8mm（正式复测车）、14mm（现场仪器）均校验合格，验收值 10mm
        a8 = make_reading("RUT-A08", "A", 8, "正式复测车")
        a14 = make_reading("RUT-A14", "A", 14, "现场仪器")
        validate(a8["id"])
        validate(a14["id"])

        # 2) 并发确认只允许一笔成为当次测线依据
        entry, msg = confirm_basis(a8["id"], 评级轮次=1, 采用理由="正式复测车读数优先于现场接续仪器")
        assert entry is not None, msg
        entry, msg = confirm_basis(a14["id"], 评级轮次=1)
        assert entry is None and "仅允许一笔" in msg

        # 3) B 测线 12mm 校验合格并确认依据，采用结论同步评级待审清单
        b12 = make_reading("RUT-B12", "B", 12, "现场仪器")
        validate(b12["id"])
        entry, msg = confirm_basis(b12["id"], 评级轮次=1)
        assert entry is not None, msg
        assert {row["测线"] for row in waiting_pending()} == {"A", "B"}

        # 4) 提交前撤回 B 的校验：依据与待审凭据同步失效
        entry, msg = rut.run_action(b12["id"], "撤回校验")
        assert entry is not None and entry["status"] == "校验已撤回"
        assert all(row["测线"] != "B" for row in waiting_pending())

        # 5) 独立测线 C 补录 12mm：B 的撤回不影响 C
        c12 = make_reading("RUT-C12", "C", 12, "现场仪器")
        validate(c12["id"])
        entry, msg = confirm_basis(c12["id"], 评级轮次=1)
        assert entry is not None, msg
        assert {row["测线"] for row in waiting_pending()} == {"A", "C"}

        # 撤回的 B 不能当作有效测量进入评级
        entry, missing = confirm_grade("GRAD-X", 1, ["A", "B", "C"])
        assert entry is None and any("B" in item for item in missing)

        # 同一测线重复提交、同轮次重复评级都被拒绝
        entry, missing = confirm_grade("GRAD-X", 1, ["A", "A"])
        assert entry is None and any("最多贡献一次" in item for item in missing)

        # 6) 同一请求一次评级确认（A、C），A 的两笔读数仍具资格
        g1, missing = confirm_grade("GRAD-E1", 1, ["A", "C"])
        assert g1 is not None, missing
        assert g1["status"] == "拟签"
        receipt = g1["回执"]
        lines = {item["测线"]: item for item in receipt["测线凭据"]}
        assert set(lines) == {"A", "C"}  # 汇总不漏 C，也不含撤回的 B
        # 凭据解释 A 本轮为何未超限：采用 8mm，且只贡献一条有效测线
        assert lines["A"]["采用深度"] == 8
        assert lines["A"]["超限判定"] == "未超限"
        assert lines["A"]["扣分"] == 0
        assert "RUT-A14" in lines["A"]["其余合格读数"]
        assert lines["C"]["扣分"] == 2
        assert receipt["总扣分"] == 2
        assert rut.get_entry(a8["id"])["status"] == "已校验"
        assert rut.get_entry(a14["id"])["status"] == "已校验"
        # 同轮次不允许二次拟签
        entry, missing = confirm_grade("GRAD-E1B", 1, ["A"])
        assert entry is None and any("已存在" in item for item in missing)

        # 7) 拟签后补交 A 的第三个读数 16mm：回执写清实际采用，结论不一致另开复核
        a16 = make_reading("RUT-A16", "A", 16, "现场仪器")
        entry, msg = rut.run_action(a16["id"], "校验合格")
        assert entry is not None, msg
        ack = entry["补交回执"][-1]
        assert ack["实际采用读数"] == "RUT-A08"
        assert ack["是否另开复核"] is True
        case = next(row for row in store.rows("rutreview")
                    if row["关联读数"] == "RUT-A16")
        assert case["触发方式"] == "补交读数" and case["status"] == "待复核"
        # 复核未结案的读数不得作为测线依据
        entry, msg = confirm_basis(a16["id"], 评级轮次=2)
        assert entry is None and "复核" in msg
        # 已签字采用的读数不能撤回校验，只能认定作废
        entry, msg = rut.run_action(a8["id"], "撤回校验")
        assert entry is None and "认定作废" in msg

        # 8) 认定作废 8mm：历史签字记录保留原值，另开复核
        entry, msg = rut.run_action(a8["id"], "认定作废", params={"作废原因": "复核认定读数失真"})
        assert entry is not None and entry["status"] == "已作废"
        g1_after = grade.get_entry(g1["id"])
        assert g1_after["回执"]["测线凭据"][0]["采用深度"] == 8  # 过去评分用过的原值仍可查
        assert g1_after["回执"]["总扣分"] == 2
        assert "作废" in g1_after["复核标记"]
        assert any(row["触发方式"] == "依据作废" for row in store.rows("rutreview"))

        # 9) 新一轮评级只按仍合格的读数办理：A 取 14mm，C 取 12mm
        entry, msg = confirm_basis(a8["id"], 评级轮次=2)
        assert entry is None  # 已作废无资格
        entry, msg = confirm_basis(b12["id"], 评级轮次=2)
        assert entry is None  # 已撤回无资格
        entry, msg = confirm_basis(a14["id"], 评级轮次=2)
        assert entry is not None, msg
        entry, msg = confirm_basis(c12["id"], 评级轮次=2)
        assert entry is not None, msg
        g2, missing = confirm_grade("GRAD-E2", 2, ["A", "C"])
        assert g2 is not None, missing
        lines2 = {item["测线"]: item for item in g2["回执"]["测线凭据"]}
        assert lines2["A"]["采用深度"] == 14 and lines2["A"]["扣分"] == 4
        assert lines2["C"]["扣分"] == 2
        assert g2["回执"]["总扣分"] == 6
        # 历史签字记录依然可回查
        assert grade.get_entry(g1["id"])["回执"]["总扣分"] == 2

    def test_concurrent_basis_allows_only_one(self):
        a8 = make_reading("RUT-A08", "A", 8, "正式复测车")
        a14 = make_reading("RUT-A14", "A", 14, "现场仪器")
        validate(a8["id"])
        validate(a14["id"])
        barrier = threading.Barrier(2)
        outcome = {}

        def attempt(key, reading_id):
            barrier.wait()
            entry, msg = confirm_basis(reading_id, 评级轮次=1)
            outcome[key] = entry is not None

        threads = [
            threading.Thread(target=attempt, args=("8mm", a8["id"])),
            threading.Thread(target=attempt, args=("14mm", a14["id"])),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert sorted(outcome.values()) == [False, True]
        bases = [row for row in store.rows("rutbasis")
                 if row["车道"] == LANE and row["测线"] == "A" and row["status"] == "有效"]
        assert len(bases) == 1

    def test_basis_requires_validated_reading(self):
        a8 = make_reading("RUT-A08", "A", 8, "正式复测车")
        entry, msg = confirm_basis(a8["id"], 评级轮次=1)
        assert entry is None and "有效测量资格" in msg

    def test_late_reading_same_conclusion_opens_no_review(self):
        a8 = make_reading("RUT-A08", "A", 8, "正式复测车")
        validate(a8["id"])
        confirm_basis(a8["id"], 评级轮次=1)
        g1, _ = confirm_grade("GRAD-E1", 1, ["A"])
        assert g1 is not None
        a9 = make_reading("RUT-A09", "A", 9, "现场仪器")
        entry, msg = rut.run_action(a9["id"], "校验合格")
        ack = entry["补交回执"][-1]
        assert ack["实际采用读数"] == "RUT-A08"
        assert ack["是否另开复核"] is False
        assert not [row for row in store.rows("rutreview")
                    if row["关联读数"] == "RUT-A09"]

    def test_default_round_infers_next_round(self):
        a8 = make_reading("RUT-A08", "A", 8, "正式复测车")
        a14 = make_reading("RUT-A14", "A", 14, "现场仪器")
        validate(a8["id"])
        validate(a14["id"])
        entry, _ = confirm_basis(a8["id"])  # 默认第 1 轮
        assert entry is not None
        entry, msg = confirm_basis(a14["id"])  # 同线已有依据 → 默认进入第 2 轮
        assert entry is not None, msg
        rounds = {row["采用读数"]: row["评级轮次"] for row in store.rows("rutbasis")}
        assert rounds == {"RUT-A08": 1, "RUT-A14": 2}

    def test_independent_lines_survive_each_other(self):
        b12 = make_reading("RUT-B12", "B", 12, "现场仪器")
        c12 = make_reading("RUT-C12", "C", 12, "现场仪器")
        validate(b12["id"])
        validate(c12["id"])
        confirm_basis(b12["id"], 评级轮次=1)
        confirm_basis(c12["id"], 评级轮次=1)
        entry, _ = rut.run_action(b12["id"], "撤回校验")
        assert entry is not None
        # B 撤回后 C 的待审凭据仍在
        pending = waiting_pending()
        assert [row["测线"] for row in pending] == ["C"]
        g1, missing = confirm_grade("GRAD-E1", 1, ["C"])
        assert g1 is not None, missing
        assert g1["回执"]["总扣分"] == 2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
