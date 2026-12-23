from pathlib import Path

import pytest

from tools.bench.linux import postgres_bindir, postgres_libdir
from tools.deploy.render import nginx_config


def test_proxy_topology_keeps_api_errors_and_tls():
    text = nginx_config(
        [
            {
                "listen": "127.0.0.1:8443",
                "host": "localhost",
                "api_port": 8000,
                "root": Path("/srv/web"),
            }
        ],
        Path("/srv/runtime"),
        Path("/srv/cert.pem"),
        Path("/srv/key.pem"),
    )
    assert "ssl_protocols TLSv1.2 TLSv1.3" in text
    assert "location = /api { return 404; }" in text
    assert "location ^~ /api/" in text
    assert "location ^~ /health/" in text
    assert "proxy_set_header X-Forwarded-For $remote_addr" in text
    assert "worker_processes 1" in text
    assert "worker_connections 2048" in text
    assert "client_max_body_size 64k" in text
    assert 'fastcgi_temp_path "/srv/runtime/fastcgi";' in text
    assert 'scgi_temp_path "/srv/runtime/scgi";' in text
    assert 'uwsgi_temp_path "/srv/runtime/uwsgi";' in text
    assert 'nginx-access.log.gz" combined gzip=1 buffer=16k flush=5s;' in text


def test_postgres_bindir_resolves_relocated_sysroot(monkeypatch, tmp_path):
    sysroot = tmp_path / "sysroot"
    pg_config = sysroot / "usr/bin/pg_config"
    bindir = sysroot / "usr/lib/postgresql/18/bin"
    bindir.mkdir(parents=True)
    pg_config.parent.mkdir(parents=True)
    pg_config.touch()
    (bindir / "initdb").touch()
    (bindir / "postgres").touch()
    monkeypatch.setattr(
        "tools.bench.linux.subprocess.check_output",
        lambda *args, **kwargs: "/usr/lib/postgresql/18/bin\n",
    )

    assert postgres_bindir(pg_config) == bindir


def test_postgres_libdir_resolves_relocated_sysroot(monkeypatch, tmp_path):
    sysroot = tmp_path / "sysroot"
    pg_config = sysroot / "usr/bin/pg_config"
    libdir = sysroot / "usr/lib/x86_64-linux-gnu"
    pg_config.parent.mkdir(parents=True)
    libdir.mkdir(parents=True)
    pg_config.touch()
    (libdir / "libpq.so.5").touch()
    monkeypatch.setattr(
        "tools.bench.linux.subprocess.check_output",
        lambda *args, **kwargs: "/usr/lib/x86_64-linux-gnu\n",
    )

    assert postgres_libdir(pg_config) == libdir


def test_postgres_bindir_rejects_missing_sysroot_tools(monkeypatch, tmp_path):
    pg_config = tmp_path / "sysroot/usr/bin/pg_config"
    pg_config.parent.mkdir(parents=True)
    pg_config.touch()
    monkeypatch.setattr(
        "tools.bench.linux.subprocess.check_output",
        lambda *args, **kwargs: "/usr/lib/postgresql/18/bin\n",
    )

    with pytest.raises(RuntimeError, match="PostgreSQL bindir is unavailable"):
        postgres_bindir(pg_config)
