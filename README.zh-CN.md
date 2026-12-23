# CMStack 0.2.3 Developer Preview 1

CMStack 是一个轻量、模块化的 Python 与 Vue 全栈开发框架。本次 Developer Preview 包含 Core 0.2.3、CMVue 0.2.10、SDK 0.1.0、十个可选官方模块、P1-C Agent Toolkit，以及用于开发期编辑的 CMStudio。

> CMStack 0.2.3 Developer Preview 1 面向本地开发者评估。当前验证以 Windows 本地开发为主。Linux 全应用资源认证、公网部署验证和全面生产认证不属于本次发行范围。

## 定位与能力

- **Core** 提供应用装配、配置、持久化集成、迁移、CLI 命令和模块契约。
- **CMVue** 提供 Vue 组件库、主题 Token、布局、密度选项和数据表格基础组件。
- **SDK** 为生成的 API 契约提供类型化客户端访问。
- **官方模块** 提供可选能力，由应用按需安装并显式启用。
- **Agent Toolkit** 支持本地上下文搜索、模块生成、设计检查、受保护编辑、质量检查、本地 MCP 和可重复的效率试验。
- **CMStudio** 是开发工作台，用于查看和编辑 Vue 单文件组件。它不属于普通业务应用的生产运行时。

框架、参考应用、生成的 API 契约、设计输入和可选模块各自拥有清晰的边界。详见[架构说明](docs/ARCHITECTURE.md)。

## Lite 与 Standard

Lite 是使用 SQLite 的本地配置。Standard 可使用 PostgreSQL，并需要单独管理数据库服务。两个配置都通过 Alembic 显式执行数据库迁移。生产迁移前应先备份数据并验证恢复路径。

资源目标和以往的基准报告不等同于本发行的认证结果。本预览版不声明 Linux 全应用资源认证或公网部署验证已经完成。

## 安装和创建应用

从 [GitHub Release](https://github.com/CouMon/CMStack/releases/tag/v0.2.3-preview.1) 或 [Gitee Release](https://gitee.com/CouMon/CMStack/releases/tag/v0.2.3-preview.1) 下载发行文件。使用随附的 `SHA256SUMS` 校验源码包、安装包和发行备注后再使用。安装包包含 Core 与官方模块 wheel，以及 CMVue 和 SDK 的 npm 归档。创建隔离的 Python 3.11+ 环境，安装 Core wheel，再使用 `cmstack create` 创建应用骨架。完整的 Windows PowerShell 步骤，包括显式迁移、管理员创建、官方模块安装、前端构建、CMStudio 和健康检查，见[快速开始](docs/QUICKSTART.md)。

前端开发和构建使用 Node.js 与 pnpm。构建后的应用由 Python 应用提供静态前端资源，生产运行不需要 Node.js 进程。

## CMStudio 与示例

CMStudio 用于开发工作，并会从普通生产构建中剥离。[CMStudio 指南](docs/CMSTUDIO.md)介绍画布与组件树、源码定位、Props 编辑、SFC AST 写回、受保护的 Diff 审阅、HMR、快照、版本比较和回滚。

可运行示例位于 [`examples/`](examples/)，包括发票工作台、系统管理、自动化工作台和仓库应用。每个示例都有独立的设置说明和应用配置。

## 发行版本和限制

- 产品版本：**CMStack 0.2.3 Developer Preview 1**
- Git 标签：**`v0.2.3-preview.1`**
- Core 0.2.3、CMVue 0.2.10、SDK 0.1.0、官方模块 0.1.0
- 当前为 Developer Preview，不代表 Stable、Production Ready 或 Enterprise Ready。
- Linux 全应用资源认证、公网部署验证和全面生产认证不属于本次范围。

包内容、校验和与升级说明见[发行说明](docs/RELEASE.md)、[发行备注](RELEASE_NOTES.md)和[变更记录](CHANGELOG.md)。

## 代码仓库

公开仓库为 [GitHub](https://github.com/CouMon/CMStack) 和 [Gitee](https://gitee.com/CouMon/CMStack)，两边使用相同的清理后源码提交和 `v0.2.3-preview.1` 标签。公开源码树共 745 个文件，发行卫生审查排除了三份内部设计提案 CSS 文件。与 RC7 验收源码包对比后，框架和应用实现文件在换行规范化后没有内容变化。此次发行另行更新了文档链接和发布卫生检查工具。对应的 [GitHub Release](https://github.com/CouMon/CMStack/releases/tag/v0.2.3-preview.1) 和 [Gitee Release](https://gitee.com/CouMon/CMStack/releases/tag/v0.2.3-preview.1) 提供源码包、安装包、校验文件和发行备注。

## 许可证

CMStack 自有代码使用 MIT 许可证。第三方组件遵循各自许可证与声明。详见[`LICENSE`](LICENSE)、[依赖与许可证说明](docs/DEPENDENCIES.md)和随包提供的[第三方声明](packages/cmstack/src/cmstack/templates/THIRD_PARTY_NOTICES.txt)。
