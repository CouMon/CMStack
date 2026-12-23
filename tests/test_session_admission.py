"""Exercise connection starvation and cancellation against real migrated SQLite."""

import asyncio
import threading
import time
import uuid
from dataclasses import replace
from pathlib import Path

import anyio
import httpx
import pytest
from alembic import command
from alembic.config import Config
from cmstack.config import Settings
from cmstack.database import make_engine, session_factory
from fastapi import HTTPException
from reference.dependencies import DB, digest
from reference.main import create_app
from reference.models import Item, LoginSession, User
from sqlalchemy import select


@pytest.fixture
def admission_settings(tmp_path, monkeypatch):
    database_url = f"sqlite:///{(tmp_path / 'admission.db').as_posix()}"
    monkeypatch.setenv("CM_DATABASE_URL", database_url)
    monkeypatch.setenv("CM_SQLITE_JOURNAL", "DELETE")
    monkeypatch.setenv("CM_ENV", "test")
    command.upgrade(Config(str(Path.cwd() / 'alembic.ini')), 'head')
    settings = Settings(database_url=database_url, sqlite_journal='DELETE',
                        origin='http://testserver', pool_size=4)
    engine = make_engine(settings)
    with session_factory(engine)() as db:
        db.add(User(id='admission-user', username='admission', password_hash='unused', role='user'))
        db.flush()
        db.add(LoginSession(token_hash=digest('admission-token'), user_id='admission-user',
                            csrf='admission-csrf', expires_at=int(time.time()) + 3600))
        db.commit()
    engine.dispose()
    return settings


def auth_headers():
    return {'Cookie': 'cmstack_session=admission-token', 'Origin': 'http://testserver',
            'X-CSRF-Token': 'admission-csrf'}


def test_burst_requests_finish_without_worker_starvation(admission_settings):
    async def exercise():
        app = create_app(admission_settings)
        async with app.router.lifespan_context(app):
            # DELETE mode has an effective pool of 1 despite the requested 4.
            assert app.state.engine.pool.size() == 1
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                        base_url=admission_settings.origin,
                                        headers=auth_headers()) as client:
                with anyio.fail_after(10):
                    responses = await asyncio.gather(*(
                        client.get('/api/v1/items?limit=20') for _ in range(80)))
                assert {r.status_code for r in responses} == {200}
                assert app.state.engine.pool.checkedout() == 0
                assert app.state.db_slots.value == 1
                assert (await client.get('/health/ready')).status_code == 200
    anyio.run(exercise)


@pytest.mark.parametrize('point', ['waiting_for_slot', 'inside_sync_work'])
def test_cancelled_request_returns_connection_and_rolls_back(admission_settings, point):
    async def exercise():
        app = create_app(admission_settings)
        entered, release = threading.Event(), threading.Event()
        title = 'must-roll-back-' + uuid.uuid4().hex

        @app.get('/diagnostic/held-transaction')
        def held_transaction(db: DB):
            now = int(time.time())
            db.add(Item(id=str(uuid.uuid4()), title=title, owner_id='admission-user',
                        created_at=now, updated_at=now))
            db.flush()
            entered.set()
            if not release.wait(5):
                raise RuntimeError('Test did not release its own worker')
            return {'okay': True}

        scopes, finished = {}, {}

        async def request(client, key, path):
            try:
                with anyio.CancelScope() as scope:
                    scopes[key] = scope
                    await client.get(path)
            finally:
                finished[key] = True

        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                        base_url=admission_settings.origin,
                                        headers=auth_headers()) as client:
                with anyio.fail_after(10):
                    async with anyio.create_task_group() as tasks:
                        tasks.start_soon(request, client, 'held', '/diagnostic/held-transaction')
                        while not entered.is_set():
                            await anyio.sleep(.01)
                        assert app.state.engine.pool.checkedout() == 1
                        if point == 'waiting_for_slot':
                            tasks.start_soon(request, client, 'waiting', '/api/v1/items')
                            while app.state.db_slots.statistics().tasks_waiting != 1:
                                await anyio.sleep(.01)
                            scopes['waiting'].cancel()
                            while not finished.get('waiting'):
                                await anyio.sleep(.01)
                            assert app.state.engine.pool.checkedout() == 1
                        else:
                            scopes['held'].cancel()
                            await anyio.sleep(.02)
                            assert not finished.get('held'), 'A running DB worker must finish before cleanup'
                        release.set()
                assert app.state.engine.pool.checkedout() == 0
                assert app.state.db_slots.value == 1
                with app.state.sessions() as db:
                    assert not db.scalar(select(Item).where(Item.title == title))
                assert (await client.get('/api/v1/items')).status_code == 200
    anyio.run(exercise)


def test_exception_rolls_back_and_next_transaction_commits(admission_settings):
    async def exercise():
        app = create_app(admission_settings)

        @app.get('/diagnostic/rollback')
        def rollback(db: DB):
            now = int(time.time())
            db.add(Item(id=str(uuid.uuid4()), title='must-rollback', owner_id='admission-user',
                        created_at=now, updated_at=now))
            db.flush()
            raise HTTPException(409, 'Diagnostic rollback')

        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                        base_url=admission_settings.origin,
                                        headers=auth_headers()) as client:
                assert (await client.get('/diagnostic/rollback')).status_code == 409
                assert app.state.engine.pool.checkedout() == 0
                assert app.state.db_slots.value == 1
                response = await client.post('/api/v1/items', json={'title': 'committed'})
                assert response.status_code == 201
                with app.state.sessions() as db:
                    assert not db.scalar(select(Item).where(Item.title == 'must-rollback'))
                    assert db.scalar(select(Item).where(Item.id == response.json()['id']))
    anyio.run(exercise)


def test_session_admission_is_per_application(admission_settings):
    async def exercise():
        first = create_app(admission_settings)
        second = create_app(replace(admission_settings, app_id='independent'))
        async with first.router.lifespan_context(first), second.router.lifespan_context(second):
            assert first.state.db_slots is not second.state.db_slots
            async with first.state.db_slots:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=second),
                                            base_url=admission_settings.origin) as client:
                    with anyio.fail_after(3):
                        assert (await client.get('/api/v1/items')).status_code == 401
            assert first.state.db_slots.value == second.state.db_slots.value == 1
    anyio.run(exercise)
