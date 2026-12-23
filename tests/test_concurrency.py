from concurrent.futures import ThreadPoolExecutor

from conftest import sign_in


def test_concurrent_updates_do_not_lose_writes(client):
    sign_in(client)
    item = client.post("/api/v1/items", json={"title": "original"}).json()
    path = "/api/v1/items/" + item["id"]

    def update(n):
        return client.patch(
            path, json={"title": f"change {n}", "description": "", "status": "done", "version": 1}
        ).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(update, range(8)))
    assert results.count(200) == 1
    assert results.count(409) == 7
    assert client.get(path).json()["version"] == 2
