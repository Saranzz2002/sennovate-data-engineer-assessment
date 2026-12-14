import json, sqlite3, requests, re

API_BASE_URL = "http://127.0.0.1:8000/api/v1/assets"
DB_PATH = "assets.db"


def init_db(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    # Create asset owners table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS asset_owners (
            owner_id TEXT PRIMARY KEY,
            owner_name TEXT NOT NULL,
            department TEXT NOT NULL
        )
    """)

    cur.executemany(
        "INSERT OR IGNORE INTO asset_owners VALUES (?, ?, ?)",
        [
            ("own-1", "Alice Sharma", "Security"),
            ("own-2", "Bob Verma", "Data Platform"),
            ("own-3", "Charlie Rao", "AI Engineering")
        ]
    )

    # Create cloud assets table with asset_id as PRIMARY KEY
    cur.execute("""
        CREATE TABLE IF NOT EXISTS cloud_assets (
            asset_id TEXT PRIMARY KEY,
            name TEXT,
            tenant_id TEXT,
            owner_id TEXT,
            provider TEXT,
            risk_score INTEGER,
            region TEXT,
            raw_metadata TEXT
        )
    """)

    conn.commit()
    return conn




def fetch_all_assets(base_url: str = API_BASE_URL) -> list[dict]:
    import time

    all_records = []
    page = 1
    max_retries = 3

    while page is not None:
        print(f"\nFetching page {page}...")

        for attempt in range(max_retries + 1):
            try:
                response = requests.get(
                    base_url,
                    params={"page": page},
                    timeout=10
                )
            except requests.RequestException:
                if attempt == max_retries:
                    raise

                wait_time = 2 ** attempt
                print(f"Connection error. Retrying in {wait_time}s...")
                time.sleep(wait_time)
                continue

            # Handle rate limiting
            if response.status_code == 429:
                if attempt == max_retries:
                    response.raise_for_status()

                retry_after = response.headers.get("Retry-After", "1")

                try:
                    wait_time = float(retry_after)
                except ValueError:
                    wait_time = 1

                print(f"Rate limited. Retrying in {wait_time}s...")
                time.sleep(wait_time)
                continue

            # Handle server errors
            if 500 <= response.status_code < 600:
                if attempt == max_retries:
                    response.raise_for_status()

                wait_time = 2 ** attempt
                print(f"Server error. Retrying in {wait_time}s...")
                time.sleep(wait_time)
                continue

            # Raise errors for other unsuccessful responses
            response.raise_for_status()

            result = response.json()

            records = result.get("data", [])
            all_records.extend(records)

            print(f"Records received: {len(records)}")
            print(f"Next page: {result.get('next_page')}")

            page = result.get("next_page")
            break

        else:
            raise RuntimeError(
                f"Failed to fetch page {page} after maximum retries"
            )

    print(f"\nTotal records collected: {len(all_records)}")

    return all_records




def sanitize_metadata(value):
    sensitive_keys = {
        "api_key",
        "contact_email",
        "secret_token",
        "password",
        "token",
        "authorization",
        "credentials"
    }

    if isinstance(value, dict):
        cleaned = {}

        for key, val in value.items():
            if key.lower() in sensitive_keys:
                continue

            cleaned[key] = sanitize_metadata(val)

        return cleaned

    elif isinstance(value, list):
        return [sanitize_metadata(item) for item in value]

    elif isinstance(value, str):
        # Detect JSON stored inside strings
        try:
            parsed = json.loads(value)

            if isinstance(parsed, (dict, list)):
                return json.dumps(sanitize_metadata(parsed))

        except (ValueError, TypeError):
            pass

        # Remove email addresses from text
        value = re.sub(
            r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}',
            '[REDACTED]',
            value
        )

        return value

    return value


def clean_record(raw: dict) -> dict:
    meta = raw.get("metadata")

    if not isinstance(meta, dict):
        meta = {}

    # Sanitize before storing metadata
    clean_meta = sanitize_metadata(meta)

    risk = raw.get("risk_score")

    return {
        "asset_id": raw["asset_id"],
        "name": raw["name"],
        "tenant_id": raw["tenant_id"].strip().lower(),
        "owner_id": raw["owner_id"],
        "provider": raw["provider"],
        "risk_score": int(risk) if risk is not None else None,
        "region": clean_meta.get("region"),
        "raw_metadata": json.dumps(clean_meta)
    }




def save_assets(conn: sqlite3.Connection, records: list[dict]) -> None:
    cur = conn.cursor()

    for r in records:
        cur.execute(
            """
            INSERT INTO cloud_assets
            (asset_id, name, tenant_id, owner_id, provider,
             risk_score, region, raw_metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)

            ON CONFLICT(asset_id) DO UPDATE SET
                name = excluded.name,
                tenant_id = excluded.tenant_id,
                owner_id = excluded.owner_id,
                provider = excluded.provider,
                risk_score = excluded.risk_score,
                region = excluded.region,
                raw_metadata = excluded.raw_metadata
            """,
            (
                r["asset_id"],
                r["name"],
                r["tenant_id"],
                r["owner_id"],
                r["provider"],
                r["risk_score"],
                r["region"],
                r["raw_metadata"]
            )
        )

    conn.commit()




def get_tenant_risk_summary(conn: sqlite3.Connection) -> list[tuple]:
    cur = conn.cursor()

    cur.execute("""
        SELECT
            a.tenant_id,
            o.department,
            COUNT(a.asset_id),
            ROUND(AVG(a.risk_score), 2)
        FROM cloud_assets a
        JOIN asset_owners o
            ON a.owner_id = o.owner_id
        GROUP BY a.tenant_id, o.department
        ORDER BY a.tenant_id, o.department
    """)

    return cur.fetchall()


def run_pipeline(db_path: str = DB_PATH, base_url: str = API_BASE_URL) -> None:
    conn = init_db(db_path)
    save_assets(conn, [clean_record(r) for r in fetch_all_assets(base_url)])
    conn.close()
    conn = sqlite3.connect(DB_PATH)

if __name__ == "__main__":
    run_pipeline()
    conn = sqlite3.connect(DB_PATH)

    print("\nTenant Risk Summary:")

    for row in get_tenant_risk_summary(conn):
        print(row)

    conn.close()
    print("Pipeline finished.")
