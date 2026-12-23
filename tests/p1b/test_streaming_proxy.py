from pathlib import Path

import pytest

from tools.deploy.render import nginx_config, streaming_routes


def test_streaming_deployment_uses_protected_contract(automation):
    client, _, _ = automation
    routes = streaming_routes(client.app.openapi())
    assert routes == {"/api/v1/automation/files/upload": 10485760}
    config = nginx_config([{
        "listen": "127.0.0.1:8443", "host": "localhost", "api_port": 8000,
        "root": Path("/srv/web"), "streaming_routes": routes,
    }], Path("/srv/runtime"), Path("/srv/cert.pem"), Path("/srv/key.pem"))
    assert "location = /api/v1/automation/files/upload" in config
    assert "client_max_body_size 10485760;" in config
    assert "proxy_request_buffering off;" in config
    assert "client_max_body_size 64k;" in config


def test_unprotected_contract_cannot_open_upload_limit():
    with pytest.raises(ValueError, match="permission"):
        streaming_routes({"paths": {"/api/upload": {
            "post": {"x-cmstack-streaming-max-bytes": 10485760}}}})
