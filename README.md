# 路面检测协作台

检测员协同记录路面裂缝、坑槽和车辙检测数据，分段评定路况等级并核对养护建议。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   ├── app/store.py          内存数据仓库与示例数据
│   └── scripts/demo_rut_grade.py  车辙复测—评级联动演示
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 路段划分 | `segment` | 路段 | 路段编号、起点桩号、终点桩号 |
| 裂缝记录 | `crack` | 裂缝 | 裂缝编号、裂缝类型、裂缝长度 |
| 坑槽标记 | `pothole` | 坑槽 | 坑槽编号、坑槽面积、坑槽深度 |
| 车辙测量 | `rut` | 车辙读数 | 车辙编号、车道、测线、车辙深度、读数来源、验收值 |
| 测线依据 | `rutbasis` | 测线依据 | 依据编号、车道、测线、评级轮次、采用读数、超限判定 |
| 评级待审 | `gradepending` | 评级凭据 | 凭据编号、车道、测线、评级轮次、采用读数、拟定扣分 |
| 复核记录 | `rutreview` | 复核 | 复核编号、车道、测线、触发方式、关联读数、关联评级 |
| 路况评级 | `grade` | 路况评级 | 评级编号、车道、评级轮次、采用测线、总扣分、评定等级 |
| 养护方案 | `repair` | 养护方案 | 方案编号、病害类型、处置措施 |
| 纹理检测 | `texture` | 纹理 | 纹理编号、构造深度、摩擦系数 |
| 弯沉检测 | `deflection` | 弯沉 | 弯沉编号、弯沉数值、加载轴重 |
| 芯样采集 | `core` | 芯样 | 芯样编号、采集位置、芯样直径 |
| 标线评估 | `marking` | 标线 | 标线编号、标线类型、逆反射值 |
| 排水设施 | `drainage` | 排水设施 | 设施编号、设施类型、堵塞程度 |
| 材料取样 | `material` | 材料取样 | 取样编号、材料类型、取样日期 |
| 接缝检查 | `joint` | 接缝 | 接缝编号、接缝类型、嵌缝料状态 |
| 日常巡查 | `patrol` | 巡查 | 巡查编号、巡查路线、巡查日期 |
| 抗滑检测 | `skid` | 抗滑检测 | 检测编号、摆式摩擦值、检测速度 |
| 平整度测量 | `roughness` | 平整度 | 测量编号、IRI值、测量长度 |
| 桥面检测 | `bridge` | 桥面 | 桥面编号、桥面铺装、伸缩缝状态 |
| 气候记录 | `climate` | 气候 | 记录日期、气温读数、降水量值 |
| 完工验收 | `accept` | 完工验收 | 验收编号、养护方案、验收日期 |
| 费用台账 | `budget` | 费用台账 | 台账编号、费用类别、发生金额 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 车辙复测评定口径

车辙测量与路况评级按以下口径联动（实现见 `backend/app/services/rut.py`、`grade.py`）：

- 读数按「待校验 → 已校验 → 校验已撤回 / 已作废」流转，只有已校验读数具备有效测量资格。
- 同一车道同一测线同一轮评级，并发确认只允许一笔测线依据；依据确认后采用结论自动同步到评级待审清单。
- 评级员按有效测线凭据一次请求完成评级确认（拟签）：同一测线每次分级最多贡献一次扣分，
  扣分 = 超限毫米数（采用深度 − 验收值），未超限为 0；拟签即保存回执，写清各测线采用的读数与扣分。
- 拟签后补交的读数不改写已签回执，另存补交回执并写清实际采用的读数；与已签结论不一致时另开复核，
  复核结案前该读数不得作为测线依据。
- 读数被认定作废后，历史签字记录保留原值可回查（只加复核标记并另开复核）；
  新一轮评级只按仍合格的读数办理。校验撤回仅限未被签字采用的读数。

演示脚本：`cd backend && .venv/bin/python scripts/demo_rut_grade.py`，
测试：`cd backend && .venv/bin/python -m pytest tests/ -q`。
