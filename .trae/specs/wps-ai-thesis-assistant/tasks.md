# Tasks

- [x] Task 1: 初始化项目骨架与构建链路
  - [x] SubTask 1.1: 创建 monorepo 结构（desktop-shell / wps-bridge / ai-gateway / template-engine / config）
  - [x] SubTask 1.2: 搭建 Electron 桌面外壳最小可运行框架
  - [x] SubTask 1.3: 配置开发、打包脚本与跨端构建基础（Windows 优先）

- [x] Task 2: 实现分屏工作台 UI
  - [x] SubTask 2.1: 实现左侧 AI 对话面板（消息列表、输入框、模型切换条、附件上传）
  - [x] SubTask 2.2: 实现右侧 WPS 工作区容器（窗口嵌入或并排托管）
  - [x] SubTask 2.3: 实现可拖拽分隔条与比例持久化

- [x] Task 3: 实现 WPS 自动化桥接层（wps-bridge）
  - [x] SubTask 3.1: 封装 WPS COM（KWPS.Application）文档操作 API
  - [x] SubTask 3.2: 实现 WPS 窗口截图能力（pywinauto/pyautogui）
  - [x] SubTask 3.3: 实现段落定位、内容插入、格式修改、题注生成
  - [x] SubTask 3.4: 暴露统一 RPC 接口供桌面外壳调用

- [x] Task 4: 实现多模型 AI 网关（ai-gateway）
  - [x] SubTask 4.1: 抽象模型 Provider 接口（chat / vision / stream）
  - [x] SubTask 4.2: 实现 DeepSeek Provider（默认，OpenAI 兼容）
  - [x] SubTask 4.3: 实现中转站 Provider（自定义 BaseURL/Key/模型名）
  - [x] SubTask 4.4: 实现会话管理、上下文裁剪、热切换模型
  - [x] SubTask 4.5: 实现视觉能力探测与 UI 自适应降级

- [x] Task 5: 实现模板识别与格式复制引擎（template-engine）
  - [x] SubTask 5.1: 定义结构化格式规则 schema（字体/字号/行距/缩进/标题层级/页眉页脚）
  - [x] SubTask 5.2: 实现图片格式识别（视觉模型 Prompt 工程 → 结构化规则）
  - [x] SubTask 5.3: 实现 .docx/.wps 样例文档格式解析（样式表 + 段落直接格式）
  - [x] SubTask 5.4: 实现规则合并与冲突消解策略
  - [x] SubTask 5.5: 实现按模板应用格式到选区（含预览确认）
  - [x] SubTask 5.6: 实现按模板生成新论文骨架文档

- [ ] Task 6: 实现截图插入论文工作流
  - [ ] SubTask 6.1: 对话面板支持图片上传与截图触发
  - [ ] SubTask 6.2: 用户在 WPS 中点选目标段落并与截图关联
  - [ ] SubTask 6.3: 调用 wps-bridge 插入图片并套用题注样式

- [ ] Task 7: 实现配置中心与模板库
  - [ ] SubTask 7.1: 模型凭据/中转站配置 CRUD（含视觉开关）
  - [ ] SubTask 7.2: 模板库 CRUD（命名/分类/默认/导入导出 JSON）
  - [ ] SubTask 7.3: 快捷指令管理与持久化

- [ ] Task 8: 端到端集成与验证
  - [ ] SubTask 8.1: 打通"对话→截图→定位→插入→套用模板"主链路
  - [ ] SubTask 8.2: 编写冒烟测试覆盖核心场景
  - [ ] SubTask 8.3: 用辽宁大学本科论文模板做端到端验证
  - [ ] SubTask 8.4: 文档化部署与使用说明（仅限项目内 README，不外溢）

# Task Dependencies
- Task 3 依赖 Task 1（项目骨架）
- Task 4 依赖 Task 1
- Task 5 依赖 Task 4（视觉模型可用性）与 Task 3（应用格式落盘）
- Task 6 依赖 Task 2、Task 3、Task 4
- Task 7 依赖 Task 1、Task 4、Task 5
- Task 8 依赖 Task 2 ~ Task 7 全部完成
