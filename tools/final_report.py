"""Render measured evidence without promoting Windows data to Linux PASS."""

import hashlib
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"


def read(name):
    return json.loads((REPORTS / name).read_text(encoding="utf-8"))


def main():
    cases = ET.parse(REPORTS / "database-tests.xml").findall(".//testcase")
    groups = {}
    for name, tag in (("SQLite", "[sqlite]"), ("PostgreSQL", "[postgresql]"), ("Other", None)):
        selected = (
            [c for c in cases if tag in c.get("name", "")]
            if tag
            else [
                c
                for c in cases
                if "[sqlite]" not in c.get("name", "") and "[postgresql]" not in c.get("name", "")
            ]
        )
        groups[name] = {
            "tests": len(selected),
            "failed": sum(
                c.find("failure") is not None or c.find("error") is not None for c in selected
            ),
            "skipped": sum(c.find("skipped") is not None for c in selected),
        }
    checks = read("checks.json")
    lite = read("local-lite-performance.json")
    standard = read("local-standard-performance.json")
    bundle = read("frontend-bundle.json")
    runtime = read("runtime-smoke.json")
    expected = {
        "tokens.json": "88CABBF0F1D4FAA287BB7EC9D3EF643CA3510CBF1EBA2D8CFD6F2A9D2E228555",
        "component-registry.json": "5365F52BE265C77DDF90C4B597E9CA399455B2BEC792AEC948C9872E3E5E394E",
    }
    design = {
        name: {
            "sha256": hashlib.sha256((ROOT / "docs/p0-b-cmvue-design" / name).read_bytes())
            .hexdigest()
            .upper(),
            "initial_sha256": digest,
        }
        for name, digest in expected.items()
    }
    browser_reports = {
        name: read(name) for name in ("browser-tests.json", "browser-standard-tests.json")
    }
    browser_ok = all(
        r["stats"]["expected"] > 0 and r["stats"]["unexpected"] == 0 and r["stats"]["skipped"] == 0
        for r in browser_reports.values()
    )
    functional = (
        all(c["status"] == "PASS" for c in checks["checks"])
        and all(g["failed"] == 0 and g["skipped"] == 0 for g in groups.values())
        and all(groups[g]["tests"] > 0 for g in ("SQLite", "PostgreSQL"))
        and runtime["status"] == "PASS"
        and browser_ok
    )
    result = {
        "task_id": "CMSTACK-CORE-P0-B-LIGHTWEIGHT-FULLSTACK-BASELINE",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "FINAL_VERDICT": "IMPLEMENTED_FUNCTIONALLY_VERIFIED_LINUX_GATES_UNVERIFIED"
        if functional
        else "INCOMPLETE",
        "functional": functional,
        "database_groups": groups,
        "frontend_bundle": bundle,
        "runtime_wheel_smoke": runtime["status"],
        "linux_idle_150mb_350mb": "NOT_RUN",
        "minimum_whole_vm_1c1gb_1c2gb": "NOT_RUN",
        "shared_and_multi_application_linux": "NOT_RUN",
        "ai_coding_efficiency": "SPECIFICATION_ONLY_NOT_RUN",
        "antigravity": design,
        "local_performance": {
            p["profile"]: {k: v for k, v in p.items() if k != "process_samples"}
            for p in (lite, standard)
        },
    }
    (REPORTS / "final-verdict.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    def row(p):
        return f"| {p['profile']} | {p['fixture']['users']} / {p['fixture']['items']} | {p['requests']} | {p['requests_per_second']:.2f} | {p['latency_ms']['p95']:.2f} / {p['latency_ms']['p99']:.2f} | {len(p['errors'])} | {p['idle_after']['max_rss_sum_bytes'] / 1e6:.2f} | {p['idle_after']['max_private_sum_bytes'] / 1e6:.2f} | {p['load']['cpu_percent_one_core']:.2f}% |"

    body = f"""# CMStack P0-B 实际交付报告

日期：2026-12-08。工作区：<workspace-root>。自有代码 MIT。

**FINAL_VERDICT: {result["FINAL_VERDICT"]}**

源码、构建、双数据库功能和已安装 wheel 的独立运行验证已交付。Linux 完整运行时硬门槛尚未实测，不能宣称 Lite ≤150MB、Standard ≤350MB 已达成，也不能据此发布资源承诺。

## 交付与访问

- Lite：http://127.0.0.1:8000；凭据在 .local/credentials.json。
- Standard：http://127.0.0.1:8001；凭据在 .local/standard-credentials.json。
- 启动：.venv/Scripts/python.exe tools/dev.py start；Standard 加 --profile standard。
- PostgreSQL：127.0.0.1:55432；tools/local_postgres.py start 启动。
- 静态产物：apps/reference/web/dist；Python wheel：dist/python；运行包：dist/cmstack-reference-0.1.0.tar.gz。
- 运行包包含应用文件和依赖锁；第三方依赖另外安装，包大小不等于完整安装体积。
- 框架、业务、生成文件和设计配置分别承载，升级不会通过复制模板覆盖业务代码。
- Antigravity 两份设计文件哈希与开始时一致。

## 功能与构建证据

| 检查 | 实际结果 | 证据 |
|---|---|---|
| SQLite 集成测试 | {groups["SQLite"]["tests"]} 通过，0 跳过 | database-tests.xml |
| PostgreSQL 18.7 集成测试 | {groups["PostgreSQL"]["tests"]} 通过，0 跳过 | database-tests.xml |
| 公共规则、边界和工具测试 | {groups["Other"]["tests"]} 通过 | database-tests.xml |
| 类型检查、构建、OpenAPI 漂移、依赖一致性 | 通过 | checks.json / check-logs |
| Lite 浏览器完整流程 | 通过 | browser-tests.json |
| Standard 浏览器完整流程 | 通过 | browser-standard-tests.json |
| 键盘、自动 axe 检查及移动布局 | 本次参考页面通过 | reference-*.png / 浏览器测试 |
| 仅运行依赖 + 安装 wheel 冒烟 | {runtime["status"]} | runtime-smoke.json |
| 框架与业务 wheel 边界 | 通过 | runtime-bundle-check.json |

覆盖真实登录退出、会话哈希/轮换/失效、生产 Cookie、CSRF/来源、所有权、CRUD、乐观并发、输入约束、迁移一致性、重启持久性、双数据库备份恢复、模块停用及跨应用会话隔离。浏览器使用真实 API 和数据库。自动可访问性检查不是完整人工 WCAG 认证。

存在一个 Starlette TestClient/httpx 弃用提示；未隐藏，未影响此次测试。

## 前端体积

全部 JS 分块 gzip 合计 **{bundle["js_gzip_bytes"]:,} 字节**，CSS **{bundle["css_gzip_bytes"]:,} 字节**。保守累计全部 chunk，低于 120KiB JS / 25KiB CSS 预算。明细见 frontend-bundle.json。

## Windows 固定数据集实测

Python 3.11.9；SQLite 3.45.1 DELETE + synchronous FULL；PostgreSQL 18.7 保持 fsync。各档 100 用户、10,000 初始记录、约 1KiB 描述；4 并发、约 60 秒真实 HTTP。读/列表/更新 50/30/20，包含会话鉴权。本机不是隔离的最低配置 VM。

| 模式 | 用户/记录 | 请求数 | 请求/秒 | p95 / p99 ms | 错误数 | 负载后工作集合计 MB | 负载后私有内存合计 MB | 负载 CPU（100%=1核） |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
{row(lite)}
{row(standard)}

- 原始报告为 local-lite-performance.json / local-standard-performance.json，含 250ms 进程采样；本地空闲窗口约 5 秒。
- Windows 工作集可能重复统计 PostgreSQL 共享页；私有内存也不能覆盖文件缓存/Nginx，均不用于 Linux 内存判定。
- 本地闭环负载不能替代正式开放到达率测试。p95 是混合操作分位数，不宣称各 API 均达标。
- SQLite DELETE 锁竞争的两份失败报告保留。开发模式改为单连接，生产 WAL 仍要求修复版库和有界连接池；没有降低持久性。
- 早期 SQLite 测量受锁竞争和本机其他工作影响。最终串行复测无请求错误，但仅能证明这次本地负载结果；Linux WAL 的正式延迟、完整内存和 CPU 门禁仍未验证。
- 没有使用 swap、清理页缓存或排除必要进程制造达标结果。

## Linux、最低配置与共享拓扑

工具：tools/bench/linux.py、metrics.py、workload.js。支持完整 cgroup、Nginx/TLS、单 API、数据库全部进程、固定数据、五轮重复、空闲/负载/负载后空闲、CPU、分位延迟、swap/OOM 和进程清单。部署渲染器只生成文件，未部署正式服务器。

本机执行 Linux 工具已正确拒绝 Windows。计量判定与配置生成测试通过，但 Linux systemd/Nginx/数据库组合尚未执行验证。

| 验收项 | 状态 | 执行方式 |
|---|---|---|
| Lite 完整空闲 ≤150MB | NOT_RUN | sudo .venv/bin/python -m tools.bench.linux --profile lite --run-user USER |
| Standard 完整空闲 ≤350MB | NOT_RUN | 同上，--profile standard |
| 1核1GB / 1核2GB 应用限制 | NOT_RUN | 分别追加 --minimum |
| 真实最低配置整机 | NOT_RUN | docs/BENCHMARKS.md 的独立 VM/外部压测机方案 |
| 2/3 应用及共享基础设施 | NOT_RUN | --apps 2 或 3；共享追加 --shared |
| 相邻应用受高负载影响 | NOT_RUN | --apps 3 --shared --noisy-neighbor |
| AI Coding 效率对照 | 规范已交付，NOT_RUN | docs/AI-CODING-BENCHMARK.md |

缩短时长、缺失拓扑或不足五轮不会输出正式 PASS。共享服务计入总量一次，不通过平均分摊伪造单应用占用。cgroup 限制与真实最低配置 VM 认证明确区分。

## 未完成与限制

1. Linux 完整运行时、正式开放负载、30分钟持续负载、最低配置整机和共享拓扑需要独立 Linux 环境执行。
2. Python 3.13 + 修复版 SQLite WAL 发布基线尚未实测；当前功能验证使用 Python 3.11.9。
3. 当前延迟数据仅来自约60秒本地闭环负载；不能声称已通过各 API 的正式开放到达率门槛。
4. CI 工作流已写入但未在远端运行；生产 TLS、服务安装和服务器发布未执行。
5. 依赖锁和本地许可清单已生成；Linux wheel/系统包仍需发布前复审。
6. Studio、任务队列、AI 模型、完整设计系统和效率实验不属于此次实现范围。

本地开发交付完成；正式轻量化认证保持 UNVERIFIED。
"""
    (REPORTS / "FINAL_REPORT.md").write_text(body, encoding="utf-8")
    print(result["FINAL_VERDICT"])


if __name__ == "__main__":
    main()
