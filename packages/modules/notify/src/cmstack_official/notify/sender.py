import os

from cmstack.config import Settings
from cmstack.database import make_engine
from cmstack.outbound import OutboundError, post_json, secret
from cmstack_official.tasks.models import Job
from cmstack_official.tasks.queue import timestamp, transaction
from cmstack_official.tasks.worker import TaskFailure

from .models import Channel, Delivery


def deliver(payload, context):
    # Endpoint addresses (including token-bearing Feishu URLs) are environment references.
    # No network request is allowed until both global and channel switches are enabled.
    engine = make_engine(Settings.from_env())
    try:
        with transaction(engine) as db:
            row = db.get(Delivery, payload.get("delivery_id"))
            if row is None or row.owner_id != context["owner_id"] or row.job_id != context["job_id"]:
                raise TaskFailure("delivery_not_found", False)
            if row.status == "sent":
                return {"delivery_id": row.id, "status": "sent"}
            job = db.get(Job, context["job_id"])
            if job.status != "running" or job.lease_token != context["lease_token"]:
                raise TaskFailure("lease_lost", False)
            channel = db.get(Channel, row.channel_id)
            disabled = None
            if os.environ.get("CM_NOTIFY_EXTERNAL_ENABLED") != "1":
                disabled = "external_sending_disabled"
            elif channel is None or not channel.enabled:
                disabled = "channel_disabled"
            if disabled:
                row.status, row.error_code = "failed", disabled
            else:
                adapter, url_ref, token_ref = channel.adapter, channel.url_reference, channel.token_reference
                body, title, identifier = row.body, row.title, row.id
                row.attempts += 1
                row.status = "sending"
        if disabled:
            raise TaskFailure(disabled, False)
        try:
            target = secret(url_ref)
            headers = {"Idempotency-Key": identifier}
            if token_ref:
                headers["Authorization"] = "Bearer " + secret(token_ref)
            data = {"id": identifier, "title": title, "body": body}
            if adapter == "feishu":
                data = {"msg_type": "text", "content": {"text": title + "\n" + body}}
            response = post_json(target, data, headers=headers, timeout=10,
                                 allow_local_test=os.environ.get("CM_PROTOCOL_TEST_LOCAL") == "1")
            if adapter == "feishu" and response.get("code", response.get("StatusCode")) != 0:
                raise OutboundError("feishu_rejected", False)
        except OutboundError as exc:
            with transaction(engine) as db:
                row = db.get(Delivery, identifier)
                job = db.get(Job, context["job_id"])
                if job.lease_token == context["lease_token"]:
                    row.status = "retrying" if exc.retryable and job.attempts < job.max_attempts else "failed"
                    row.error_code = exc.code
            raise TaskFailure(exc.code, exc.retryable) from None
        with transaction(engine) as db:
            row = db.get(Delivery, identifier)
            job = db.get(Job, context["job_id"])
            if job.status != "running" or job.lease_token != context["lease_token"]:
                raise TaskFailure("lease_lost", False)
            row.status, row.sent_at, row.error_code = "sent", timestamp(), None
        return {"delivery_id": identifier, "status": "sent"}
    finally:
        engine.dispose()
