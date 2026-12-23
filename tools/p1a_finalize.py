"""Assemble the final P1-A verdict only from complete observed evidence."""

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports/p1a"
NAMES = ["none", "users", "rbac", "menus", "configuration", "dictionaries", "audit", "all"]
PROFILES = ["lite", "standard"]


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def xml_counts(path):
    tree = ET.parse(path).getroot()
    suites = list(tree.iter("testsuite"))
    values = {
        key: sum(int(s.attrib.get(key, 0)) for s in suites)
        for key in ["tests", "failures", "errors", "skipped"]
    }
    values["status"] = (
        "PASS"
        if values["tests"] and not any(values[k] for k in ["failures", "errors", "skipped"])
        else "FAIL"
    )
    return values


def summarize(d):
    phases = d["phases"]
    metrics = d["per_app_load"][0]["metrics"]
    def latency(name, percent):
        return metrics.get(name, {}).get(percent)
    return {
        "status": d["status"],
        "complete_runtime": d["complete_runtime"],
        "idle_before_bytes": phases["idle_before"]["max_memory_bytes"],
        "idle_bytes": max(phases[n]["max_memory_bytes"] for n in ["idle_before", "idle_after"]),
        "load_sampled_bytes": phases["load"]["max_memory_bytes"],
        "kernel_lifetime_peak_bytes": d["kernel_memory_peak"],
        "idle_cpu_one_core_percent": max(
            phases[n]["cpu_percent_one_core"] for n in ["idle_before", "idle_after"]
        ),
        "load_cpu_one_core_percent": phases["load"]["cpu_percent_one_core"],
        "read_p95_ms": latency("read_latency", "p(95)"),
        "read_p99_ms": latency("read_latency", "p(99)"),
        "write_p95_ms": latency("write_latency", "p(95)"),
        "write_p99_ms": latency("write_latency", "p(99)"),
        "error_rate": metrics["http_req_failed"]["value"],
        "dropped_iterations": metrics.get("dropped_iterations", {}).get("count", 0),
        "phase_seconds": {n: p["duration_seconds"] for n, p in phases.items()},
        "swap_bytes": max(p["max_swap_bytes"] for p in phases.values()),
        "oom_kills": sum(p["oom_kill_delta"] for p in phases.values()),
        "k6_exit_codes": d["k6_exit_codes"],
    }


required = [f"l1-{n}-{p}.json" for n in NAMES for p in PROFILES] + [
    f"l2-all-{p}.json" for p in PROFILES
]
missing = [name for name in required if not (REPORT / name).is_file()]
if missing:
    raise SystemExit("UNVERIFIED: missing complete reports: " + ", ".join(missing))
raw = {name: read(REPORT / name) for name in required}
summary = {name: summarize(d) for name, d in raw.items()}
failures = []
wheel_paths = [
    *list((ROOT / "dist/p1a").glob("*.whl")),
    *list((ROOT / "examples/system-admin/dist/python").glob("*.whl")),
]
wheels = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in wheel_paths}
for name, d in raw.items():
    value = summary[name]
    profile = d["profile"]
    if value["status"] != "PASS" or not value["complete_runtime"]:
        failures.append(name + ": harness verdict")
    if value["idle_bytes"] > (150 if profile == "lite" else 350) * 1_000_000:
        failures.append(name + ": idle budget")
    if (
        max(value["load_sampled_bytes"], value["kernel_lifetime_peak_bytes"])
        > (250 if profile == "lite" else 500) * 1_000_000
    ):
        failures.append(name + ": peak budget")
    for package, digest in d["runtime_provenance"]["wheels"].items():
        if wheels.get(package) != digest:
            failures.append(name + ": wheel provenance " + package)
    if (
        value["error_rate"] >= 0.001
        or value["dropped_iterations"]
        or value["swap_bytes"]
        or value["oom_kills"]
        or any(value["k6_exit_codes"])
    ):
        failures.append(name + ": workload/runtime failures")
    if name.startswith("l2-") and (
        value["phase_seconds"]["load"] < 1800
        or min(value["phase_seconds"]["idle_before"], value["phase_seconds"]["idle_after"]) < 600
    ):
        failures.append(name + ": incomplete L2 duration")
functional = {
    "local": xml_counts(REPORT / "local-regression.xml"),
    "linux_official_modules": xml_counts(REPORT / "linux-functional/tests.xml"),
    "linux_core_compatibility": xml_counts(REPORT / "linux-core-compatibility/tests.xml"),
}
local_log = (REPORT / "local-regression.log").read_text(encoding="utf-8", errors="replace")
deselected = re.search(r"(\d+) deselected", local_log)
functional["local"]["postgresql_deselected"] = int(deselected.group(1)) if deselected else 0
functional["local"]["note"] = (
    "Windows does not certify Linux budgets; PostgreSQL executes separately on Ubuntu."
)
for profile in PROFILES:
    d = read(REPORT / f"browser-{profile}.json")
    s = d["stats"]
    functional["browser_" + profile] = {
        "status": "PASS"
        if s["expected"] > 0 and not (s["skipped"] or s["unexpected"] or s["flaky"] or d["errors"])
        else "FAIL",
        "passed": s["expected"],
        "skipped": s["skipped"],
        "unexpected": s["unexpected"],
    }
    restarted = read(REPORT / f"browser-restart-{profile}.json")
    stats = restarted["stats"]
    functional["browser_after_reboot_" + profile] = {
        "status": "PASS" if stats["expected"] > 0 and not (
            stats["skipped"] or stats["unexpected"] or stats["flaky"] or restarted["errors"]
        ) else "FAIL",
        "passed": stats["expected"],
        "skipped": stats["skipped"],
        "unexpected": stats["unexpected"],
    }
for name, value in functional.items():
    if value["status"] != "PASS":
        failures.append("functional " + name)
cli = read(REPORT / "cli-smoke.json")
if cli["status"] != "PASS" or len(cli["variants"]) != 8:
    failures.append("CLI lifecycle/build smoke")
baseline = read(REPORT / "frozen-baseline.json")["files"]
changed = [
    n
    for n, digest in baseline.items()
    if not (ROOT / n).is_file() or hashlib.sha256((ROOT / n).read_bytes()).hexdigest() != digest
]
integrity = {
    "status": "PASS" if not changed else "FAIL",
    "files_checked": len(baseline),
    "changes": changed,
}
(REPORT / "baseline-integrity.json").write_text(
    json.dumps(integrity, indent=2) + "\n", encoding="utf-8"
)
if changed:
    failures.append("protected baseline integrity")
build = read(REPORT / "build-checks.json")
if build.get("status") != "PASS":
    failures.append("source/build checks")
artifact_checks = {}
for name in [
    "wheel-source-integrity.json",
    "runtime-archive-integrity.json",
    "deployed-runtime-integrity.json",
    "dependency-delta.json",
]:
    evidence = read(REPORT / name)
    artifact_checks[name] = evidence["status"]
    if evidence["status"] != "PASS":
        failures.append("artifact check " + name)
deployed = read(REPORT / "deployed-runtime-integrity.json")
runtime_manifest_path = ROOT / "examples/system-admin/dist/runtime-manifest.json"
if deployed["manifest_sha256"] != hashlib.sha256(runtime_manifest_path.read_bytes()).hexdigest():
    failures.append("deployed runtime manifest drift")
live = read(REPORT / "delivery-live-check.json")
expected_access = {f"{port}{path}" for port in [55200, 56200] for path in ["/", "/health/ready"]}
if (
    live["status"] != "PASS"
    or live["manifest_sha256"] != hashlib.sha256(runtime_manifest_path.read_bytes()).hexdigest()
    or live["installed_wheels"] != "MATCHED"
    or set(live["access"]) != expected_access
    or any(code != 200 for code in live["access"].values())
    or len(live["services"]) != 5
    or any(state != "active" for state in live["services"].values())
):
    failures.append("live deployment after reboot")
source_delivery = read(REPORT / "source-delivery.json")
for name, digest in source_delivery["files"].items():
    path = ROOT / name
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        failures.append("source delivery drift " + name)
source_archive = ROOT / source_delivery["archive"]
if hashlib.sha256(source_archive.read_bytes()).hexdigest() != source_delivery["sha256"]:
    failures.append("source archive drift")
manifest = read(ROOT / "examples/system-admin/dist/runtime-manifest.json")
for item in manifest["files"]:
    path = ROOT / "examples/system-admin" / item["path"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
        failures.append("runtime file drift " + item["path"])
front = manifest["frontend_gzip_bytes"]
if front[".js"] > 120 * 1024 or front[".css"] > 25 * 1024:
    failures.append("frontend budget")
modules = {}
for profile in PROFILES:
    base = summary[f"l1-none-{profile}.json"]
    modules[profile] = {}
    for name in NAMES:
        value = summary[f"l1-{name}-{profile}.json"]
        modules[profile][name] = {
            **value,
            "delta_idle_before_bytes": value["idle_before_bytes"] - base["idle_before_bytes"],
            "delta_idle_bytes": value["idle_bytes"] - base["idle_bytes"],
            "delta_load_sampled_bytes": value["load_sampled_bytes"] - base["load_sampled_bytes"],
            "delta_load_cpu_percentage_points": value["load_cpu_one_core_percent"]
            - base["load_cpu_one_core_percent"],
        }
p0c = read(ROOT / "reports/p0c/FINAL_VERDICT.json")["linux_l1"]["results"]
verdict = {
    "task_id": "CMSTACK-CORE-P1-A-OFFICIAL-BUSINESS-MODULES",
    "generated_utc": datetime.now(timezone.utc).isoformat(),
    "FINAL_VERDICT": "P1_A_FUNCTIONAL_L1_L2_PASS" if not failures else "P1_A_FAIL",
    "failures": failures,
    "core_version": "0.2.1",
    "official_module_version": "0.1.0",
    "functional": functional,
    "cli_smoke": {"status": cli["status"], "build_variants": len(cli["variants"])},
    "full_runtime_l1": modules,
    "full_runtime_l2": {p: summary[f"l2-all-{p}.json"] for p in PROFILES},
    "frontend_gzip_bytes": front,
    "wheel_sha256": wheels,
    "baseline_integrity": integrity,
    "artifact_checks": artifact_checks,
    "live_deployment": live,
    "p0c_comparison": {
        "historical": p0c,
        "limitation": "P0-C inventory/reference workloads differ from P1-A; these values are context, not a like-for-like optimization claim.",
    },
    "ubuntu_access": {
        p: read(REPORT / f"preview-{p}.json")["instances"][0]["url"] for p in PROFILES
    },
    "limitations": [
        "Single-run L1 and targeted L2; no 70-run matrix or new L3 certification. Historical R3 LINUX_GATES_FAIL remains unchanged.",
        "k6 runs on the same host outside application cgroups; concurrent tests use separate CPU sets. Not whole-VM minimum hardware certification.",
        "All installed migrations remain in auth-only and single-module tests. Per-module deltas describe enabled code plus workload; load mixes differ and cache/CPU noise can produce negative deltas.",
        "Preview uses self-signed TLS and transient systemd units; it is a lab deployment, not a public production rollout.",
        "No third-party runtime dependency or resident service added; production dependency inventory is not a vulnerability or legal clearance.",
    ],
    "deliverables": {
        "source": "dist/p1a/cmstack-core-p1a-source.tar.gz",
        "wheels": "dist/p1a",
        "system_admin_source": "examples/system-admin",
        "runtime": "examples/system-admin/dist/application.tar.gz",
        "modules_documentation": "docs/P1-A-OFFICIAL-MODULES.md",
        "catalog": "packages/modules/catalog.json",
        "performance": "reports/p1a/PERFORMANCE.md",
    },
}
(REPORT / "FINAL_VERDICT.json").write_text(
    json.dumps(verdict, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
)
(REPORT / "resource-comparison.json").write_text(
    json.dumps({"modules": modules, "p0c": p0c, "l2": verdict["full_runtime_l2"]}, indent=2) + "\n",
    encoding="utf-8",
)
l1_passed = all(value["status"] == "PASS" for profile in modules.values() for value in profile.values())
(REPORT / "l1-comparison.json").write_text(
    json.dumps(
        {"status": "L1_PASS" if l1_passed else "L1_FAIL", "modules": modules}, indent=2
    ) + "\n",
    encoding="utf-8",
)


def number(value):
    return "—" if value is None else f"{value:.2f}"


lines = [
    "# P1-A 功能与完整资源验收",
    "",
    f"最终判定：`{verdict['FINAL_VERDICT']}`。Core 0.2.1；六个可选模块 0.1.0。完整数据见 FINAL_VERDICT.json 和 resource-comparison.json。",
    "",
    "## 完整运行时与模块增量",
    "",
    "MB=1,000,000 字节。空闲采用负载前后最大值；负载峰值为 250ms 采样，内核生命周期峰值另列并单独检查。统计 Nginx、单 API、全部 PostgreSQL 子进程、共享内存、文件页缓存和内核内存；不扣除缓存或共享基础设施。",
    "",
    "所有模块已安装且保留迁移/schema；none 仅启用 auth。单模块与 none 的差值包含已启用模块及其负载影响；不是未安装包的纯成本，也不是负载行为完全相同的因果比较。负值保留原始测量，不截断为零。",
]
for profile in PROFILES:
    lines += [
        "",
        f"### {profile.title()} L1",
        "",
        "| 模块 | 空闲 MB | Δ空闲 MB | 负载峰值 MB | Δ负载 MB | 内核峰值 MB | 负载 CPU % | ΔCPU 百分点 | 读 p95 ms | 写 p95 ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, value in modules[profile].items():
        v = value
        lines.append(
            f"| {name} | {v['idle_bytes'] / 1e6:.2f} | {v['delta_idle_bytes'] / 1e6:+.2f} | {v['load_sampled_bytes'] / 1e6:.2f} | {v['delta_load_sampled_bytes'] / 1e6:+.2f} | {v['kernel_lifetime_peak_bytes'] / 1e6:.2f} | {v['load_cpu_one_core_percent']:.2f} | {v['delta_load_cpu_percentage_points']:+.2f} | {number(v['read_p95_ms'])} | {number(v['write_p95_ms'])} |"
        )
lines += [
    "",
    "## 全模块针对性 L2",
    "",
    "| 模式 | 空闲 MB | 负载峰值 MB | 内核峰值 MB | 负载 CPU % | 读 p95 / p99 ms | 写 p95 / p99 ms | 错误率 | 丢弃迭代 |",
    "| --- | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: |",
]
for p, v in verdict["full_runtime_l2"].items():
    lines.append(
        f"| {p} | {v['idle_bytes'] / 1e6:.2f} | {v['load_sampled_bytes'] / 1e6:.2f} | {v['kernel_lifetime_peak_bytes'] / 1e6:.2f} | {v['load_cpu_one_core_percent']:.2f} | {number(v['read_p95_ms'])} / {number(v['read_p99_ms'])} | {number(v['write_p95_ms'])} / {number(v['write_p99_ms'])} | {v['error_rate']} | {v['dropped_iterations']} |"
    )
lines += [
    "",
    "Lite 空闲/负载预算 150/250 MB；Standard 350/500 MB。CPU 以一个核心为 100%，Standard 包含数据库所以可以超过 100%。L1：settle 5s、idle 30s、load 60s、settle 5s、idle 30s；L2：settle 120s、idle 600s、load 1800s、settle 120s、idle 600s。负载采样包含额外收尾时间。",
    "",
    "每实例 100 用户；字典启用时有 10,000 个预置项。Lite/Standard 开放到达 100/200 RPS，非空模块约 80% 读、20% 写；auth-only 全为 session 读取。RBAC 启用时使用非 bootstrap operator，经角色授权；全模块写字典并在同事务写审计。每模块单独负载使用其真实 API。",
    "",
    "同机 k6 位于应用 cgroup 外；L2 两档 CPU 集 2–9、10–17，L1 两档 18–25、26–33，API 固定各集合首个 CPU。仍共享宿主机。隔离 envelope 是 2 核/2,000,000,000 字节，不能作为整机最低配置认证。",
    "",
    "## P0-C 历史对比",
    "",
    "| 历史/当前 | 模式 | 空闲 MB | 负载峰值 MB |",
    "| --- | --- | ---: | ---: |",
]
for p in PROFILES:
    for key, label in [("independent_" + p, "P0-C 独立库存"), ("reference_" + p, "P0-C 参考应用")]:
        v = p0c[key]
        lines.append(
            f"| {label} | {p} | {v['idle_bytes'] / 1e6:.2f} | {v['load_sampled_bytes'] / 1e6:.2f} |"
        )
    for name, label in [("none", "P1-A auth-only"), ("all", "P1-A 全模块")]:
        v = modules[p][name]
        lines.append(
            f"| {label} | {p} | {v['idle_bytes'] / 1e6:.2f} | {v['load_sampled_bytes'] / 1e6:.2f} |"
        )
lines += [
    "",
    "P0-C 与 P1-A 的字段、数据量和读写端点不同。以上比较提供容量背景，不声称同业务性能改善。201 个历史/设计文件保持哈希不变；不覆盖 P0-C/R3 结论。",
    "",
    "## 前端与依赖",
    "",
    f"System Admin 保守合计所有 JS gzip {front['.js']} 字节、CSS {front['.css']} 字节，低于首屏预算 120/25 KiB。全部 JS 合计包含懒加载页面，不将首屏与总包混淆。Python gzip 默认 level 9、mtime=0。",
    "",
    "| 启用模块（CLI 新建验证应用） | 全部 JS gzip 字节 | 相对 auth-only 增量 | CSS gzip 字节 |",
    "| --- | ---: | ---: | ---: |",
]
base_js = cli["variants"]["none"]["frontend_gzip_bytes"][".js"]
for name, v in cli["variants"].items():
    sizes = v["frontend_gzip_bytes"]
    lines.append(f"| {name} | {sizes['.js']} | {sizes['.js'] - base_js:+d} | {sizes['.css']} |")
lines += [
    "",
    "没有新增第三方生产依赖或常驻进程。官方模块仅依赖 Core，复用既有 ORM、迁移、校验和密码哈希；完整清单/许可证文本见 runtime-dependencies.json、RUNTIME_THIRD_PARTY_NOTICES.txt。Node、pytest、Playwright 和 k6 只用于构建/测试。",
    "",
    "## 发现与修复",
    "",
    "真实浏览器发现 Nginx 静态扩展名规则截获带点号的配置 API；使用 ^~ /api/ 和 ^~ /health/ 保留真实后端响应。重名用户编辑在 ORM 自动 flush 前触发异常的问题已调整为事务内 409，失败不能误禁用账号或撤销会话。",
    "",
    "字典 Standard 首次 L1 出现约 196% CPU、读 p95 约 4.18s、约 29.3% 错误。EXPLAIN 确认 21 条分页需扫描/排序约 10,000 条。新增独立 p1a_dictionaries_002 索引迁移，保留旧 revision；恢复和带数据升级均测试。修复后全量重新测量。失败报告位于 pre-index-fix，不作为 PASS 证据；中断的早期 L2 从未计为完成。",
    "",
    "后续 Standard L2 平均 CPU 140.51%，超过既有 140% 门槛。RBAC 改为复用参数化 SQLAlchemy 查询表达式，每次请求仍查询实时权限。Ubuntu 两组各 2,000 次查询中，Python CPU 从约 1.03s 降到约 0.52s；此微基准只用于定位，完整 L1/L2 重新测量后作为验收证据。改动前完整报告保存在 pre-rbac-query-fix。",
    "",
    "额外 Standard 短预检 CPU 123.03%，出现 4 个丢弃迭代，判定 FAIL 并保留在 rbac-query-preflight-standard.json。最终验收使用本报告列出的正式 L1/L2 完整运行结果；该预检失败仍属于本阶段历史证据。",
    "",
    "## 功能与复现",
    "",
    f"本地 {functional['local']['tests']} 项通过，{functional['local']['postgresql_deselected']} 项 PostgreSQL deselected，未计为 PASS。Ubuntu 官方模块 {functional['linux_official_modules']['tests']} 项、既有轻量认证兼容 {functional['linux_core_compatibility']['tests']} 项通过，零跳过。两档真实 HTTPS 浏览器覆盖六模块、即时撤权、用户禁用/重置/撤销、权限隔离、菜单、类型/default/敏感保护、字典启停、审计分页/保留、移动端、axe 和键盘注销。",
    "",
    "CLI 创建/安装/自定义模板/冲突拒绝、八种启停组合的契约/SDK/typecheck/build 通过。源码与 wheel 内容逐项匹配；独立运行环境没有 reference 分发包。",
    "",
    "Ubuntu 于 2026-12-12 18:22（UTC+8）在正式回归结束后重启，临时服务随重启消失。随后使用原数据目录恢复两档服务，未重新初始化数据库或执行迁移。首页及 readiness 均返回 200，39 个部署文件与交付哈希一致。两档六模块真实浏览器流程再次通过，详见 browser-restart-*.json、preview-restart.json 和 delivery-live-check.json。当前仍是自签名 TLS、临时 systemd 服务的实验室预览，未设置开机自启。",
    "",
    "```sh",
    "sudo --preserve-env=PATH taskset -c 18-25 .venv/bin/python -m tools.bench.system_admin --application system-independent --profile lite --modules all --base-port 53000 --output reports/p1a/repeat-l1-lite.json",
    "sudo --preserve-env=PATH taskset -c 2-9 .venv/bin/python -m tools.bench.system_admin --application system-independent --profile lite --modules all --level l2 --base-port 51000 --output reports/p1a/repeat-l2-lite.json",
    '# Standard uses --profile standard and separate free ports/CPU sets. --modules "" means auth-only.',
    "```",
    "",
    "只在 coomeng@192.168.1.30 执行。PATH 指向该测试目录的 venv、独立 sysroot 原生工具与 k6。完整原始 JSONL/k6 统计位于 raw/；setup_data、凭据、数据库和私钥不打入公开证据。",
    "",
    "本阶段不执行 70 轮矩阵，不声称完成新的 L3 发布认证。历史 R3 的 LINUX_GATES_FAIL 保留。",
]
(REPORT / "PERFORMANCE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print(
    json.dumps(
        {"FINAL_VERDICT": verdict["FINAL_VERDICT"], "failures": failures}, ensure_ascii=False
    )
)
