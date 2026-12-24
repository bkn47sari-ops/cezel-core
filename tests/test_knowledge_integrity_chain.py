from app.knowledge_integrity_chain import build_snapshot_integrity_chain


def test_snapshot_integrity_chain_is_stable_and_checkpointed():
    snapshots = [
        {
            "snapshot_id": "snap-a", "node_id": "claim-a",
            "source_fingerprint": "source-a", "result_fingerprint": "fingerprint-a",
            "integrity_version": 1, "created_at": "2026-01-01T00:00:00",
            "result": {"value": 1},
        },
        {
            "snapshot_id": "snap-b", "node_id": "claim-a",
            "source_fingerprint": "source-b", "result_fingerprint": "fingerprint-b",
            "integrity_version": 1, "created_at": "2026-01-02T00:00:00",
            "result": {"value": 2},
        },
    ]
    first = build_snapshot_integrity_chain(snapshots)
    second = build_snapshot_integrity_chain(list(reversed(snapshots)))
    assert first["chain_root"] == second["chain_root"]
    assert first["count"] == 2
    assert first["chain_status"] == "modified"
    assert first["records"][1]["previous_chain_hash"] == first["records"][0]["chain_hash"]
    checkpointed = build_snapshot_integrity_chain(snapshots, first["chain_root"])
    assert checkpointed["checkpoint_matches"] is True
    changed = build_snapshot_integrity_chain(snapshots, "0" * 64)
    assert changed["checkpoint_matches"] is False
