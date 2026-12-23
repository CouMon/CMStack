"""Certification proxy: standard production protections, explicit app rate-limit zones."""

from pathlib import Path


def config(servers, folder, certificate, key):
    def quoted(value):
        value = str(value)
        if any(c in value for c in ('"', "\n", "\r", "{", "}")):
            raise ValueError("Invalid configuration value")
        return '"' + value + '"'

    blocks, zones = [], []
    for s in servers:
        zones.append(f"limit_req_zone $binary_remote_addr zone=login{s['index']}:1m rate=2r/s;")
        proxy = f"""proxy_pass http://127.0.0.1:{s["api_port"]};
            proxy_set_header Host $http_host;
            proxy_set_header X-Forwarded-For $remote_addr;
            proxy_set_header X-Forwarded-Proto https;
            proxy_connect_timeout 5s;
            proxy_read_timeout 15s;"""
        blocks.append(f"""
    server {{
        listen {s["bind"]}:{s["web_port"]} ssl;
        server_name {s["hostname"]};
        ssl_certificate {quoted(certificate)};
        ssl_certificate_key {quoted(key)};
        ssl_protocols TLSv1.2 TLSv1.3;
        root {quoted(s["static"])};
        client_max_body_size 64k;
        add_header X-Content-Type-Options nosniff always;
        add_header Content-Security-Policy "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'" always;
        location = /api/v1/auth/login {{
            limit_req zone=login{s["index"]} burst=5 nodelay;
            limit_req_status 429;
            {proxy}
        }}
        location ^~ /api/ {{ {proxy} }}
        location = /api {{ return 404; }}
        location ^~ /health/ {{ {proxy} }}
        location = /health {{ return 404; }}
        location ^~ /assets/ {{
            try_files $uri =404;
            add_header Cache-Control "public, max-age=31536000, immutable";
            add_header X-Content-Type-Options nosniff always;
            add_header Content-Security-Policy "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'" always;
        }}
        location ~ \\.[^/]+$ {{ try_files $uri =404; }}
        location / {{ try_files $uri $uri/ /index.html; }}
    }}""")
    folder = Path(folder)
    return f"""worker_processes 1;
pid {quoted(folder / "nginx.pid")};
error_log {quoted(folder / "error.log")} warn;
events {{ worker_connections 1024; }}
http {{
    types {{ text/html html; text/css css; application/javascript js; application/json json; image/svg+xml svg; }}
    default_type application/octet-stream;
    access_log {quoted(folder / "access.log.gz")} combined gzip=1 buffer=16k flush=5s;
    client_body_temp_path {quoted(folder / "body")};
    proxy_temp_path {quoted(folder / "proxy")};
    fastcgi_temp_path {quoted(folder / "fastcgi")};
    uwsgi_temp_path {quoted(folder / "uwsgi")};
    scgi_temp_path {quoted(folder / "scgi")};
    server_tokens off;
    gzip on;
    gzip_types application/javascript application/json text/css;
    {" ".join(zones)}
    {"".join(blocks)}
}}
"""
