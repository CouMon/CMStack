"""Render reviewable systemd/Nginx production files; never installs or deploys."""

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlparse


def streaming_routes(contract):
    """Deployment uses the generated contract, without importing runtime modules."""
    routes = {}
    for path, methods in contract.get("paths", {}).items():
        operation = methods.get("post", {})
        maximum = operation.get("x-cmstack-streaming-max-bytes")
        if maximum is not None:
            if not operation.get("x-cmstack-permission"):
                raise ValueError("Streaming upload requires permission declaration")
            routes[path] = maximum
    return routes


def nginx_config(servers, runtime: Path, certificate: Path, key: Path):
    def q(path):
        return '"' + str(path).replace("\\", "/").replace('"', '\\"') + '"'

    blocks = []
    upstreams = []
    for server in servers:
        upstream = f"cmstack_api_{server['api_port']}"
        upstreams.append(
            f"    upstream {upstream} {{ server 127.0.0.1:{server['api_port']}; keepalive 16; }}"
        )
        uploads = []
        for path, maximum in server.get("streaming_routes", {}).items():
            if (not re.fullmatch(r"/api/[A-Za-z0-9_/-]+", path)
                    or type(maximum) is not int or not 65536 <= maximum <= 1073741824):
                raise ValueError("Invalid streaming upload route")
            uploads.append(f"""
        location = {path} {{
            client_max_body_size {maximum};
            client_body_timeout 30s;
            proxy_request_buffering off;
            proxy_buffering off;
            proxy_http_version 1.1;
            proxy_set_header Connection "";
            proxy_pass http://{upstream};
            proxy_set_header Host $http_host;
            proxy_set_header X-Forwarded-For $remote_addr;
            proxy_set_header X-Forwarded-Proto https;
        }}
""")
        blocks.append(
            """
    server {
        listen %(listen)s ssl;
        server_name %(host)s;
        ssl_certificate %(cert)s;
        ssl_certificate_key %(key)s;
        ssl_protocols TLSv1.2 TLSv1.3;
        root %(root)s;
        client_max_body_size 64k;
        add_header X-Content-Type-Options nosniff always;
        add_header Referrer-Policy same-origin always;
        add_header Content-Security-Policy "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'" always;
        %(uploads)s
        location = /api/v1/auth/login {
            limit_req zone=login burst=5 nodelay;
            limit_req_status 429;
            proxy_http_version 1.1;
            proxy_set_header Connection "";
            proxy_pass http://%(upstream)s;
            proxy_set_header Host $http_host;
            proxy_set_header X-Forwarded-For $remote_addr;
            proxy_set_header X-Forwarded-Proto https;
        }
        location ^~ /api/ {
            proxy_http_version 1.1;
            proxy_set_header Connection "";
            proxy_pass http://%(upstream)s;
            proxy_set_header Host $http_host;
            proxy_set_header X-Forwarded-For $remote_addr;
            proxy_set_header X-Forwarded-Proto https;
        }
        location ^~ /health/ {
            proxy_http_version 1.1;
            proxy_set_header Connection "";
            proxy_pass http://%(upstream)s;
        }
        location = /api { return 404; }
        location = /health { return 404; }
        location ^~ /assets/ {
            try_files $uri =404;
            add_header Cache-Control "public, max-age=31536000, immutable";
        }
        location / { try_files $uri $uri/ /index.html; }
        location ~ \\.[^/]+$ { try_files $uri =404; }
    }
"""
            % {
                **server,
                "upstream": upstream,
                "cert": q(certificate),
                "key": q(key),
                "root": q(server["root"]),
                "uploads": "\n".join(uploads),
            }
        )
    return """
worker_processes 1;
pid %s;
error_log %s warn;
events { worker_connections 2048; }
http {
%s
    types { text/html html; text/css css; application/javascript js; image/svg+xml svg; application/json json; }
    default_type application/octet-stream;
    access_log %s combined gzip=1 buffer=16k flush=5s;
    client_body_temp_path %s;
    fastcgi_temp_path %s;
    proxy_temp_path %s;
    scgi_temp_path %s;
    uwsgi_temp_path %s;
    limit_req_zone $binary_remote_addr zone=login:1m rate=2r/s;
    gzip on;
    gzip_types application/javascript application/json text/css;
    server_tokens off;
%s
}
""" % (
        q(runtime / "nginx.pid"),
        q(runtime / "nginx-error.log"),
        "\n".join(upstreams),
        q(runtime / "nginx-access.log.gz"),
        q(runtime / "body"),
        q(runtime / "fastcgi"),
        q(runtime / "proxy"),
        q(runtime / "scgi"),
        q(runtime / "uwsgi"),
        "\n".join(blocks),
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--profile", choices=["lite", "standard"], required=True)
    p.add_argument("--release", type=Path, required=True)
    p.add_argument("--data", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--origin", required=True)
    p.add_argument("--certificate", type=Path, required=True)
    p.add_argument("--key", type=Path, required=True)
    p.add_argument("--app-id", default="reference")
    p.add_argument("--contract", type=Path,
                   help="Generated OpenAPI JSON for optional streaming upload routes")
    p.add_argument("--static", default="apps/reference/web/dist",
                   help="Static path relative to release, e.g. web/dist for a generated app")
    p.add_argument(
        "--api-cpu", type=int, help="Optional API CPU affinity, chosen for the target host"
    )
    args = p.parse_args()
    origin = urlparse(args.origin)
    if origin.scheme != "https" or not origin.hostname or origin.path not in ("", "/"):
        p.error("Origin must be a bare HTTPS origin")
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", args.app_id):
        p.error("Invalid app ID")
    args.output.mkdir(parents=True, exist_ok=True)
    root = args.release.resolve()
    static = (root / args.static).resolve()
    if not static.is_relative_to(root):
        p.error("Static directory must stay inside release")
    data = args.data.resolve()
    affinity = f"CPUAffinity={args.api_cpu}\n" if args.api_cpu is not None else ""
    unit = f"""[Unit]
Description=CMStack {args.app_id}
After=network.target
[Service]
User=cmstack
Group=cmstack
WorkingDirectory={root}
EnvironmentFile={data}/app.env
ExecStart={root}/.venv/bin/python -m cmstack.cli serve --port 8000 --static {static} --no-access-log
Restart=on-failure
RestartSec=2
LimitNOFILE=4096
{affinity}\
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths={data}
UMask=0077
Slice=cmstack-{args.app_id}.slice
MemoryAccounting=true
CPUAccounting=true
[Install]
WantedBy=multi-user.target
"""
    (args.output / "api.service").write_text(unit)
    (args.output / "app.slice").write_text("[Slice]\nMemoryAccounting=yes\nCPUAccounting=yes\n")
    (args.output / "nginx.service").write_text(f"""[Unit]
Description=CMStack {args.app_id} static proxy
After=network.target
[Service]
User=cmstack
Group=cmstack
ExecStart=/usr/sbin/nginx -c {data}/nginx.conf -g 'daemon off;'
ExecReload=/usr/sbin/nginx -c {data}/nginx.conf -s reload
LimitNOFILE=8192
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths={data}
Slice=cmstack-{args.app_id}.slice
Restart=on-failure
[Install]
WantedBy=multi-user.target
""")
    if args.profile == "standard":
        (args.output / "postgresql.conf.example").write_text(
            "listen_addresses='127.0.0.1'\nshared_buffers=32MB\nwork_mem=2MB\nmaintenance_work_mem=32MB\nautovacuum_work_mem=16MB\nmax_connections=20\nfsync=on\nsynchronous_commit=on\nfull_page_writes=on\n"
        )
        (args.output / "postgresql.service.d-override.conf").write_text(
            f"[Service]\nSlice=cmstack-{args.app_id}.slice\nMemoryAccounting=yes\nCPUAccounting=yes\n"
        )
    db = (
        f"sqlite:///{data}/app.db"
        if args.profile == "lite"
        else "postgresql+psycopg://APP_ROLE:REPLACE_SECRET@127.0.0.1/APP_DATABASE"
    )
    env = f"CM_ENV=production\nCM_ORIGIN={args.origin.rstrip('/')}\nCM_APP_ID={args.app_id}\nCM_DATABASE_URL={db}\nCM_SQLITE_JOURNAL=WAL\nCM_POOL_SIZE={2 if args.profile == 'lite' else 4}\n"
    (args.output / "app.env.example").write_text(env)
    (args.output / "nginx.conf").write_text(
        nginx_config(
            [
                {
                    "listen": origin.port or 443,
                    "host": origin.hostname,
                    "api_port": 8000,
                    "root": static,
                    "streaming_routes": streaming_routes(json.loads(args.contract.read_text()))
                    if args.contract else {},
                }
            ],
            data,
            args.certificate,
            args.key,
        )
    )
    (args.output / "topology.json").write_text(
        json.dumps(
            {
                "profile": args.profile,
                "processes": ["nginx master + worker", "one Uvicorn API"]
                + (["all PostgreSQL processes"] if args.profile == "standard" else []),
                "requires_node_runtime": False,
                "requires_docker": False,
            },
            indent=2,
        )
    )
    print(f"Rendered only: {args.output}")


if __name__ == "__main__":
    main()
