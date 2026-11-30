"""Persistent SQLite store for Dork Scout.

Records search history, accumulates unique domains (with first_seen/last_seen,
seen_count, tech JSON, enrichment metadata), and manages scheduled_jobs.
All tables and queries are indexed for performance. The DiscoveryStore
is attached to the FastAPI app state on startup and supports an in_memory
mode for tests.
"""

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import get_db_path, get_noise_domains
from .models import DiscoveryResult


class DiscoveryStore:
    """SQLite persistence layer with optimized indexes."""

    def __init__(self, db_path: Optional[Path] = None, in_memory: bool = False):
        self.in_memory = in_memory
        if in_memory:
            self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            path = db_path or get_db_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._create_tables()

    def _create_tables(self) -> None:
        """Create tables + indexes on domain, last_seen (and first_seen for analytics)."""
        script = """
            CREATE TABLE IF NOT EXISTS search_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query TEXT NOT NULL,
                category TEXT,
                tech TEXT,
                term TEXT,
                engine TEXT,
                result_count INTEGER NOT NULL,
                searched_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS domains (
                domain TEXT PRIMARY KEY,
                first_seen DATETIME DEFAULT CURRENT_TIMESTAMP,
                last_seen DATETIME DEFAULT CURRENT_TIMESTAMP,
                seen_count INTEGER DEFAULT 1,
                tech TEXT DEFAULT '[]',
                title TEXT,
                domain_age_days INTEGER,
                ssl_issuer TEXT,
                ssl_valid_to TEXT,
                relevance_score REAL DEFAULT 0.0
            );

            CREATE TABLE IF NOT EXISTS scheduled_jobs (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                tech TEXT,
                term TEXT,
                interval_hours INTEGER NOT NULL,
                alert_type TEXT NOT NULL,
                alert_target TEXT NOT NULL,
                last_run DATETIME,
                last_alerted DATETIME,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            -- Optimization added for the current task: indexes on domain and last_seen.
            -- Domain index speeds up existence checks, upserts and tech-filtered lookups.
            -- last_seen index speeds up freshness queries, ORDER BY recency and scheduled alerts.
            -- first_seen index is included because analytics date-range filters use it.
            CREATE INDEX IF NOT EXISTS idx_domains_domain ON domains(domain);
            CREATE INDEX IF NOT EXISTS idx_domains_last_seen ON domains(last_seen);
            CREATE INDEX IF NOT EXISTS idx_domains_first_seen ON domains(first_seen);
            CREATE INDEX IF NOT EXISTS idx_jobs_last_run ON scheduled_jobs(last_run);
        """
        with self.conn:
            self.conn.executescript(script)

    def record_search(
        self,
        query: str,
        results: List[DiscoveryResult],
        category: Optional[str] = None,
        tech: Optional[str] = None,
        term: Optional[str] = None,
        engine: str = "multi",
    ) -> None:
        """Persist search metadata and upsert each discovered domain.

        Uses the new indexes for fast ON CONFLICT updates of last_seen/seen_count.
        Tech is stored as a JSON array; on update we prefer the newer list.
        """
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO search_history
                (query, category, tech, term, engine, result_count)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (query, category, tech, term, engine, len(results)),
            )

            for r in results:
                tech_json = json.dumps(r.tech) if r.tech else "[]"
                title = getattr(r, "title", None)
                age = getattr(r, "domain_age_days", None)
                issuer = getattr(r, "ssl_issuer", None)
                valid_to = getattr(r, "ssl_valid_to", None)
                score = getattr(r, "relevance_score", 50.0)

                self.conn.execute(
                    """
                    INSERT INTO domains (
                        domain, tech, title, domain_age_days,
                        ssl_issuer, ssl_valid_to, relevance_score,
                        first_seen, last_seen, seen_count
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1
                    )
                    ON CONFLICT(domain) DO UPDATE SET
                        last_seen = CURRENT_TIMESTAMP,
                        seen_count = seen_count + 1,
                        tech = CASE
                            WHEN length(excluded.tech) > 2 THEN excluded.tech
                            ELSE tech
                        END,
                        title = COALESCE(excluded.title, title),
                        domain_age_days = COALESCE(excluded.domain_age_days, domain_age_days),
                        ssl_issuer = COALESCE(excluded.ssl_issuer, ssl_issuer),
                        ssl_valid_to = COALESCE(excluded.ssl_valid_to, ssl_valid_to),
                        relevance_score = COALESCE(excluded.relevance_score, relevance_score)
                    """,
                    (r.domain, tech_json, title, age, issuer, valid_to, score),
                )

    def get_search_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Return recent search records ordered by recency (uses search_history table)."""
        cursor = self.conn.execute(
            """
            SELECT * FROM search_history
            ORDER BY searched_at DESC LIMIT ?
            """,
            (limit,),
        )
        return [dict(row) for row in cursor.fetchall()]

    def get_unique_domains(
        self, limit: int = 50, tech: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """List persisted domains, optionally filtered by technology.

        The domain index makes the LIKE filter and ORDER BY last_seen fast.
        """
        query = "SELECT domain, first_seen, last_seen, seen_count, tech FROM domains"
        params: List[Any] = []
        if tech:
            query += " WHERE tech LIKE ?"
            params.append(f'%"{tech}"%')
        query += " ORDER BY last_seen DESC LIMIT ?"
        params.append(limit)
        cursor = self.conn.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]

    def get_total_unique_domains(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> int:
        """Count distinct domains, respecting optional date range (first_seen)
        and tech filter. The first_seen index accelerates the date predicates.
        """
        query = "SELECT COUNT(*) as cnt FROM domains WHERE 1 = 1"
        params: List[Any] = []
        if date_from:
            query += " AND first_seen >= ?"
            params.append(f"{date_from} 00:00:00")
        if date_to:
            query += " AND first_seen <= ?"
            params.append(f"{date_to} 23:59:59")
        if tech_filter and len(tech_filter) > 0:
            conditions = []
            for t in tech_filter:
                conditions.append("tech LIKE ?")
                params.append(f'%"{t}"%')
            query += " AND (" + " OR ".join(conditions) + ")"
        row = self.conn.execute(query, params).fetchone()
        return row["cnt"] if row else 0

    def get_tech_distribution(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        """Return technology -> count map.

        Uses json_each (SQLite JSON1 extension) to handle multi-tech domains.
        The first_seen and domain indexes keep the CTE fast even with many rows.
        """
        query = """
            WITH techs AS (
                SELECT DISTINCT domain, value AS tech
                FROM domains, json_each(domains.tech)
                WHERE 1 = 1
        """
        params: List[Any] = []
        if date_from:
            query += " AND first_seen >= ?"
            params.append(f"{date_from} 00:00:00")
        if date_to:
            query += " AND first_seen <= ?"
            params.append(f"{date_to} 23:59:59")
        query += ") SELECT tech, COUNT(*) as count FROM techs"
        if tech_filter and len(tech_filter) > 0:
            placeholders = ",".join("?" for _ in tech_filter)
            query += f" WHERE tech IN ({placeholders})"
            params.extend(tech_filter)
        query += " GROUP BY tech ORDER BY count DESC"
        cursor = self.conn.execute(query, params)
        return {row["tech"]: row["count"] for row in cursor.fetchall()}

    def add_scheduled_job(
        self,
        name: str,
        tech: str,
        term: str,
        interval_hours: int,
        alert: Dict[str, Any],
    ) -> str:
        """Persist a new monitoring job and return its UUID."""
        job_id = str(uuid.uuid4())
        alert_type = alert.get("alert_type", "webhook")
        target = alert.get("target", "")
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO scheduled_jobs
                (id, name, tech, term, interval_hours, alert_type, alert_target)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (job_id, name, tech, term, interval_hours, alert_type, target),
            )
        return job_id

    def get_scheduled_jobs(self) -> List[Dict[str, Any]]:
        """Return all scheduled monitoring jobs."""
        cursor = self.conn.execute(
            "SELECT * FROM scheduled_jobs ORDER BY created_at DESC"
        )
        return [dict(row) for row in cursor.fetchall()]

    def delete_scheduled_job(self, job_id: str) -> bool:
        """Remove a job by UUID. Returns True if a row was deleted."""
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM scheduled_jobs WHERE id = ?", (job_id,)
            )
            return cur.rowcount > 0

    def update_job_last_run(self, job_id: str, alerted: bool = False) -> None:
        """Update last_run (and last_alerted if an alert was sent)."""
        now = datetime.now(timezone.utc).isoformat()
        with self.conn:
            if alerted:
                self.conn.execute(
                    """
                    UPDATE scheduled_jobs
                    SET last_run = ?, last_alerted = ?
                    WHERE id = ?
                    """,
                    (now, now, job_id),
                )
            else:
                self.conn.execute(
                    "UPDATE scheduled_jobs SET last_run = ? WHERE id = ?",
                    (now, job_id),
                )

    def get_fresh_domains(
        self, tech: Optional[str] = None, limit: int = 20
    ) -> List[str]:
        """Return domains never seen before the current scan (seen_count = 1).

        The last_seen and domain indexes make this query used by the scheduler
        extremely fast.
        """
        query = "SELECT domain FROM domains WHERE seen_count = 1"
        params: List[Any] = []
        if tech:
            query += " AND tech LIKE ?"
            params.append(f'%"{tech}"%')
        query += " ORDER BY first_seen DESC LIMIT ?"
        params.append(limit)
        cursor = self.conn.execute(query, params)
        return [row["domain"] for row in cursor.fetchall()]

    def is_noise_domain(self, domain: str) -> bool:
        """Check against the configurable noise blocklist."""
        noise = get_noise_domains()
        norm = (
            domain.lower()
            .replace("https://", "")
            .replace("http://", "")
            .replace("www.", "")
            .rstrip("/")
        )
        return any(nd in norm or norm.endswith(nd) for nd in noise)

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self.conn.close()


def create_in_memory_store() -> DiscoveryStore:
    """Factory used by tests."""
    store = DiscoveryStore(in_memory=True)
    return store
