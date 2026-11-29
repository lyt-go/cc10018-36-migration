# 海洋环境监测数据分析系统

海洋学家、监测工程师和数据分析师共同管理海洋监测站点，记录水质与生物多样性数据，分析生态环境变化趋势后按监测周期编制评估报告。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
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
│   └── app/store.py          内存数据仓库与示例数据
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
| 站点登记 | `station_register` | 监测站点 | 站点编号、站点名称、所属海域 |
| 水质监测 | `water_quality` | 水质数据 | 监测站点、水温读数、盐度读数 |
| 浮游生物调查 | `plankton_survey` | 浮游生物记录 | 调查站点、网具型号、采样深度 |
| 底栖生物调查 | `benthos_survey` | 底栖生物记录 | 调查站点、底质类型、采样工具 |
| 沉积物分析 | `sediment_analysis` | 沉积物样品 | 采样站点、采样深度、粒度组成 |
| 营养盐监测 | `nutrient_monitor` | 营养盐数据 | 监测站点、硝酸盐浓度、磷酸盐浓度 |
| 赤潮预警 | `red_tide_alert` | 赤潮记录 | 区划编号、发生海域、归属状态、优势藻种、藻密度 |
| 海气观测 | `meteorological_obs` | 气象数据 | 观测站点、风速读数、风向数据 |
| 海流测量 | `current_measure` | 海流数据 | 测量站点、流速数据、流向数据 |
| 生物多样性评估 | `biodiversity_index` | 评估记录 | 评估区域、Shannon指数、Simpson指数 |
| 污染源排查 | `pollution_source` | 排查记录 | 排查区域、污染类型、疑似来源 |
| 栖息地制图 | `habitat_map` | 栖息地图层 | 图层名称、覆盖海域、底质类型 |
| 设备部署 | `equipment_deploy` | 设备记录 | 设备编号、设备类型、部署站点 |
| 数据校准 | `data_calibration` | 校准记录 | 仪器编号、校准项目、标准值 |
| 调查航次 | `research_voyage` | 航次档案 | 航次编号、调查海域、起止日期 |
| 模型模拟 | `model_simulation` | 模拟记录 | 模拟主题、模型类型、输入参数 |
| 评价报告 | `assessment_report` | 报告档案 | 报告标题、监测周期、评价海域 |
| 协作单位 | `cooperation_unit` | 协作档案 | 单位名称、协作内容、协作周期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`，用于承载各模块业务逻辑。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 赤潮预警区划归属

存量赤潮记录的「发生海域」是任意文本，启动时由 `app/domains/zones.py` 一次性迁移：

- 可唯一命中的旧文本写入**区划编号**并标记`已确认`，原文本保留在`原发生海域`字段，旧显示名称仍可读。
- 重复简称（如「黄海湾」同时命中黄海北部/南部）或未知文本不猜测区划，`区划编号`留空并标记`待确认`，按原文本回查，经 `POST /api/red-tide/{id}/attribution` 人工归属核对后才能办理。
- 迁移按记录幂等（以`归属状态`字段为守卫），重复初始化不新增记录，也不会把活动状态覆盖成待上报。
- 新增事件必须给出注册表里的明确管辖区划编号（或唯一可解析的海域文本）。
- 动作接口可带 `station_code`：值班站点所属区划与事件实际区划不一致时跨区域拦截；`确认消散`幂等并落唯一`消散凭证`（含实际办理区划），响应丢失重提只取回前一次结果。

专属接口（在动态资源路由之前注册）：

| 接口 | 用途 |
| --- | --- |
| `GET /api/warning-zones` | 预警区划注册表（编号、别名、关联值班站点） |
| `GET /api/warning-zones/{code}` | 区划详情：关联站点、活动事件数、待确认数、历史文本 |
| `GET /api/warning-zones/by-station/{station}` | 站点值班可处理范围与待核对事件 |
| `POST /api/red-tide/migrate` | 重新执行存量迁移（幂等） |
| `POST /api/red-tide/{id}/attribution` | 歧义事件人工归属核对 |

跨模块分析（`/api/pipeline/*`）优先按区划编号关联赤潮事件：已知值班区划的站点只取本区划事件与候选待确认事件，不再凭重复简称串到另一海域的同名事件；无区划关联的站点仍回退旧文本匹配。
