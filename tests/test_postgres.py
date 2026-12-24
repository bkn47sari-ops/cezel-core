import os
import uuid

import pytest

from app import storage


@pytest.mark.skipif(
    not os.getenv("CEZEL_DATABASE_URL"),
    reason="PostgreSQL integration database is not configured",
)
def test_postgres_storage_round_trip(monkeypatch):
    monkeypatch.setattr(storage, "DATABASE_URL", os.environ["CEZEL_DATABASE_URL"])
    storage.initialize()

    key = "ci-" + uuid.uuid4().hex
    saved = storage.save_memory("AI-1", key, "postgres integration check")
    assert saved["content"] == "postgres integration check"
    assert storage.get_memory("AI-1", key)["content"] == "postgres integration check"
    assert storage.delete_memory("AI-1", key) is True

    proposal = storage.create_proposal("AI-2", "CI PostgreSQL check", "Verify proposal persistence")
    assert proposal["status"] == "pending"
    reviewed = storage.review_proposal(proposal["id"], "approved")
    assert reviewed is not None
    assert reviewed["status"] == "approved"
