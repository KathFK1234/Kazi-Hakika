"""The rules download."""

from fastapi.testclient import TestClient

from app.mcp.rules import coaching_rules


def test_the_rules_download_is_the_same_text_for_anyone(client: TestClient) -> None:
    r = client.get("/api/rules")
    assert r.status_code == 200
    assert r.text == coaching_rules(False) + "\n"
    assert r.headers["content-disposition"] == 'attachment; filename="kazi-hakika-rules.md"'
    assert r.headers["content-type"] == "text/markdown; charset=utf-8"
