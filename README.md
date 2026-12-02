# 婚庆策划执行平台

策划师、新人、供应商三方协作完成婚礼方案的提案设计、预算审核、流程编排和现场执行调度，确保每个环节按时落地。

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

### 测试

```bash
cd backend
.venv/bin/python -m unittest discover -s tests -v
```

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 婚礼方案 | `proposal` | 方案书 | 婚礼主题、场地类型、宾客规模 |
| 场地面审 | `venue` | 场地记录 | 场地名称、可用档期、容纳人数 |
| 供应商报价 | `vendor_quote` | 报价单 | 供应商名称、服务品类、单价明细 |
| 流程彩排 | `runway` | 彩排记录 | 彩排日期、参与人员、环节时长 |
| 费用管控 | `cost_control` | 支出记录 | 费用项目、预算额度、实际支出 |
| 宾客名册 | `guest_list` | 宾客信息 | 宾客姓名、关系分类、席位安排 |
| 仪式流程 | `ceremony_flow` | 流程环节 | 环节名称、预定时间、负责人选 |
| 餐饮桌次 | `catering` | 宴席方案 | 菜单套餐、桌数安排、忌口清单 |
| 布置工程 | `decoration` | 布置方案 | 设计效果、材料清单、搭建日期 |
| 礼服试穿 | `dress_fitting` | 试穿记录 | 礼服款式、尺码修改、试穿日期 |
| 妆发造型 | `makeup` | 造型方案 | 化妆师、发型设计、试妆日期 |
| 摄影录像 | `photo_video` | 拍摄计划 | 摄影师、拍摄清单、取景地点 |
| 演出节目 | `entertainment` | 节目单 | 节目类型、表演时长、演员名单 |
| 婚车调度 | `transport` | 车辆安排 | 车辆型号、司机安排、接送路线 |
| 应急预案 | `emergency` | 应急方案 | 风险场景、备选方案、联系人 |
| 排期统筹 | `rehearsal_schedule` | 时间节点 | 任务名称、开始时间、截止时间 |
| 合同管理 | `contract` | 服务合同 | 签约方、服务内容、合同金额 |
| 善后收尾 | `post_wedding` | 收尾记录 | 归还事项、结算金额、完成日期 |

## 雨天彩排接续

室外彩排遇雨切换到备用内厅时，应急预案页和流程彩排页都会出现「雨天彩排接续单」面板。
它把一次切换落成一张可复核的现场单据：

```text
POST /api/continuation                     上报切换（同一 switch_key 只建一张单）
POST /api/continuation/progress            切换前“本段走完”，先留原地记录
GET  /api/continuation?active=true         进行中的接续单
GET  /api/continuation/{id}                接续单详情（环节、派发、上报记录）
GET  /api/continuation/{id}/checkup        核对：内厅下一段、原场地能否签完、能否关闭
POST /api/continuation/{id}/actions        现场动作，见下表
```

| 动作 | 操作人 | 规则 |
| --- | --- | --- |
| 重复上报 | — | 并入已有接续单，只追加记录，不重复派发内厅到位任务 |
| 本段走完 | 原领场人 | 按原场地、当时已到位人员留档；切换后才回传的标记冲突复核，内厅不再重复该段 |
| 从头来 / 跳过 | 现场导演 | 剩余环节按原顺序逐段安排，已完成的段不能重排 |
| 指派内厅领场 | 现场导演 | 每个剩余环节只有一名内厅领场人 |
| 接续完成 | 该段内厅领场 | 只有被指派的领场人能确认完成 |
| 签字 | 原场地收尾人 | 只签原场地完成的段，可逐段或一次签完 |
| 关闭待办 | 现场导演 / 预案联系人 | 所有环节处理完且原场地签完后，关闭应急页上的本轮待办 |

接续过程会以「雨天接续」版本写回流程彩排模块（`RUNW-CONT-<接续单号>`），
同一张单只维护这一条记录。接续单数据存在 `rain_continuation` 和
`rain_continuation_progress` 两个内部工作区，不计入运营概览的业务模块数。


## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
