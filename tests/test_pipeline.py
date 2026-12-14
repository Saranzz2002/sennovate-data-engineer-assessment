
import json
from pipeline import init_db, clean_record, save_assets


def test_db_initializes_owners(tmp_path):
    conn = init_db(str(tmp_path / "test.db"))

    assert conn.execute(
        "SELECT COUNT(*) FROM asset_owners"
    ).fetchone()[0] == 3

    conn.close()


def test_pii_scrubbing():
    raw = {
        "asset_id": "test-101",
        "name": "Test Asset",
        "tenant_id": "Tenant_A",
        "owner_id": "own-1",
        "provider": "AWS",
        "risk_score": 85,
        "metadata": {
            "region": "us-east-1",
            "api_key": "secret123",
            "contact_email": "test@example.com"
        }
    }

    cleaned = clean_record(raw)
    metadata = json.loads(cleaned["raw_metadata"])

    assert "api_key" not in metadata
    assert "contact_email" not in metadata
    assert metadata["region"] == "us-east-1"


def test_clean_record_edge_cases():
    raw = {
        "asset_id": "test-102",
        "name": "Test Asset",
        "tenant_id": "Tenant_A",
        "owner_id": "own-1",
        "provider": "GCP",
        "risk_score": None,
        "metadata": None
    }

    cleaned = clean_record(raw)

    assert cleaned["tenant_id"] == "tenant_a"
    assert cleaned["risk_score"] is None
    assert cleaned["region"] is None
    assert cleaned["raw_metadata"] == "{}"


def test_database_idempotency(tmp_path):
    conn = init_db(str(tmp_path / "test.db"))

    records = [
        {
            "asset_id": "test-101",
            "name": "Asset",
            "tenant_id": "tenant_a",
            "owner_id": "own-1",
            "provider": "AWS",
            "risk_score": 85,
            "region": "us-east-1",
            "raw_metadata": "{}"
        },
        {
            "asset_id": "test-101",
            "name": "Asset",
            "tenant_id": "tenant_a",
            "owner_id": "own-1",
            "provider": "AWS",
            "risk_score": 92,
            "region": "us-east-1",
            "raw_metadata": "{}"
        }
    ]

    save_assets(conn, records)

    count = conn.execute(
        "SELECT COUNT(*) FROM cloud_assets"
    ).fetchone()[0]

    risk = conn.execute(
        "SELECT risk_score FROM cloud_assets WHERE asset_id = ?",
        ("test-101",)
    ).fetchone()[0]

    assert count == 1
    assert risk == 92

    conn.close()

