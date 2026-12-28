"""Persistent SQLite store for Dork Scout.

DiscoveryStore manages search_history, unique domains (with tech and
metadata), scheduled_jobs, and a per-engine query_cache (24 h TTL).
All public methods are fully typed; indexes on domain/first_seen/last_seen
ensure fast lookups for freshness, analytics and pruning.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import DB_PATH, BIG_BRAND_KEYWORDS, get_noise_domains
from .models import (
    AnalyticsSummary,
    DiscoveryResult,
    ScheduledJob,
    SearchHistory,
    StoredDomain,
)


class DiscoveryStore:
    """SQLite-backed store with caching, analytics and scheduled-job persistence."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path: str = db_path or DB_PATH
        self.cache_hits: int = 0
        self.cache_misses: int = 0
        self._conn: Optional[sqlite3.Connection] = None
        self.create_tables()

    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path)
            self._conn.row_factory = sqlite3.Row
        return self._conn

    def create_tables(self) -> None:
        """Create all tables and performance indexes (idempotent)."""
        conn = self._get_conn()
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS search_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query TEXT NOT NULL,
                category TEXT,
                tech TEXT,
                term TEXT,
                result_count INTEGER DEFAULT 0,
                timestamp TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS domains (
                domain TEXT PRIMARY KEY,
                tech TEXT,
                first_seen TEXT,
                last_seen TEXT,
                seen_count INTEGER DEFAULT 1,
                metadata TEXT
            );
            CREATE TABLE IF NOT EXISTS scheduled_jobs (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                tech TEXT NOT NULL,
                term TEXT NOT NULL,
                interval_hours INTEGER NOT NULL,
                alert TEXT NOT NULL,
                is_active INTEGER DEFAULT 1,
                last_run TEXT,
                last_alerted TEXT
            );
            CREATE TABLE IF NOT EXISTS query_cache (
                key TEXT PRIMARY KEY,
                engine TEXT NOT NULL,
                results TEXT NOT NULL,
                timestamp TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_domains_domain ON domains(domain);
            CREATE INDEX IF NOT EXISTS idx_domains_first_seen ON domains(first_seen);
            CREATE INDEX IF NOT EXISTS idx_domains_last_seen ON domains(last_seen);
            CREATE INDEX IF NOT EXISTS idx_history_ts ON search_history(timestamp);
            CREATE INDEX IF NOT EXISTS idx_cache_ts ON query_cache(timestamp);
        """)
        conn.commit()

    def record_search(
        self,
        query: str,
        category: Optional[str] = None,
        tech: Optional[str] = None,
        term: str = "",
        result_count: int = 0,
    ) -> None:
        """Record a search execution for history and analytics."""
        conn = self._get_conn()
        ts: str = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO search_history
            (query, category, tech, term, result_count, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (query, category, tech, term, result_count, ts),
        )
        conn.commit()

    def get_search_history(self, limit: int = 20) -> List[SearchHistory]:
        """Return recent search records as Pydantic models."""
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM search_history ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [SearchHistory(**dict(row)) for row in rows]

    def save_domain(
        self,
        domain: str,
        tech: List[str],
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Upsert a discovered domain, merging tech lists and updating timestamps."""
        conn = self._get_conn()
        now: str = datetime.now(timezone.utc).isoformat()
        tech_json: str = json.dumps(sorted(set(tech)))
        meta_json: str = json.dumps(metadata or {})
        conn.execute(
            """
            INSERT INTO domains (domain, tech, first_seen, last_seen, seen_count, metadata)
            VALUES (?, ?, ?, ?, 1, ?)
            ON CONFLICT(domain) DO UPDATE SET
                last_seen = excluded.last_seen,
                seen_count = domains.seen_count + 1,
                tech = CASE
                    WHEN json_array_length(excluded.tech) > json_array_length(domains.tech)
                    THEN excluded.tech ELSE domains.tech END,
                metadata = excluded.metadata
            """,
            (domain, tech_json, now, now, meta_json),
        )
        conn.commit()

    def get_domains(
        self,
        tech: Optional[str] = None,
        term: Optional[str] = None,
        limit: int = 50,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> List[StoredDomain]:
        """Return persisted domains, optionally filtered by tech or date range."""
        conn = self._get_conn()
        query = "SELECT * FROM domains WHERE 1=1"
        params: List[Any] = []
        if tech:
            query += " AND tech LIKE ?"
            params.append(f"%{tech}%")
        if date_from:
            query += " AND first_seen >= ?"
            params.append(date_from)
        if date_to:
            query += " AND first_seen <= ?"
            params.append(date_to)
        query += " ORDER BY last_seen DESC LIMIT ?"
        params.append(limit)

        rows = conn.execute(query, params).fetchall()
        results: List[StoredDomain] = []
        for row in rows:
            d = dict(row)
            d["tech"] = json.loads(d["tech"]) if d.get("tech") else []
            if d.get("metadata"):
                d["metadata"] = json.loads(d["metadata"])
            results.append(StoredDomain(**d))
        return results

    def is_fresh_domain(self, domain: str) -> bool:
        """Return True if the domain has never been stored before."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT 1 FROM domains WHERE domain = ?", (domain,)
        ).fetchone()
        return row is None

    def get_total_unique_domains(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech: Optional[str] = None,
    ) -> int:
        """Count distinct domains, respecting optional date/tech filters."""
        conn = self._get_conn()
        query = "SELECT COUNT(*) as cnt FROM domains WHERE 1=1"
        params: List[Any] = []
        if date_from:
            query += " AND first_seen >= ?"
            params.append(date_from)
        if date_to:
            query += " AND first_seen <= ?"
            params.append(date_to)
        if tech:
            query += " AND tech LIKE ?"
            params.append(f"%{tech}%")
        row = conn.execute(query, params).fetchone()
        return row["cnt"] if row else 0

    def get_tech_distribution(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech: Optional[str] = None,
    ) -> Dict[str, int]:
        """Aggregate technology counts (uses in-memory aggregation for JSON tech)."""
        domains = self.get_domains(
            tech=tech, limit=2000, date_from=date_from, date_to=date_to
        )
        dist: Dict[str, int] = {}
        for d in domains:
            for t in d.tech:
                dist[t] = dist.get(t, 0) + 1
        return dist

    def cache_search_results(
        self, query: str, engine: str, results: List[str], ttl_hours: int = 24
    ) -> None:
        """Store search results with timestamp for 24 h TTL."""
        conn = self._get_conn()
        key = f"{engine}:{query}"
        data = json.dumps(results)
        ts = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT OR REPLACE INTO query_cache (key, engine, results, timestamp)
            VALUES (?, ?, ?, ?)
            """,
            (key, engine, data, ts),
        )
        conn.commit()

    def get_cached_results(
        self, query: str, engine: str, ttl_hours: int = 24
    ) -> Optional[List[str]]:
        """Return cached results if still fresh; auto-prunes stale entries."""
        conn = self._get_conn()
        key = f"{engine}:{query}"
        row = conn.execute(
            "SELECT results, timestamp FROM query_cache WHERE key = ?", (key,)
        ).fetchone()
        if not row:
            self.cache_misses += 1
            return None

        ts = datetime.fromisoformat(row["timestamp"])
        if datetime.now(timezone.utc) - ts > timedelta(hours=ttl_hours):
            self.cache_misses += 1
            conn.execute("DELETE FROM query_cache WHERE key = ?", (key,))
            conn.commit()
            return None

        self.cache_hits += 1
        return json.loads(row["results"])

    def prune_old_data(self, days: int = 30) -> Dict[str, int]:
        """Delete old history, cache and metadata rows while preserving the domains table."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        conn = self._get_conn()
        deleted: Dict[str, int] = {}
        for table in ("search_history", "query_cache"):
            cur = conn.execute(
                f"DELETE FROM {table} WHERE timestamp < ?", (cutoff,)
            )
            deleted[table] = cur.rowcount
        conn.commit()
        return deleted

    def get_scheduled_jobs(self) -> List[ScheduledJob]:
        """Return all persisted AlertScheduler jobs."""
        conn = self._get_conn()
        rows = conn.execute("SELECT * FROM scheduled_jobs").fetchall()
        jobs: List[ScheduledJob] = []
        for row in rows:
            d = dict(row)
            d["alert"] = json.loads(d["alert"]) if isinstance(d.get("alert"), str) else d.get("alert", {})
            if "is_active" in d:
                d["is_active"] = bool(d["is_active"])
            jobs.append(ScheduledJob(**d))
        return jobs

    def get_scheduled_job(self, job_id: str) -> Optional[ScheduledJob]:
        """Fetch a single job by UUID."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM scheduled_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["alert"] = json.loads(d["alert"]) if isinstance(d.get("alert"), str) else d.get("alert", {})
        if "is_active" in d:
            d["is_active"] = bool(d["is_active"])
        return ScheduledJob(**d)

    def save_scheduled_job(self, job: ScheduledJob) -> None:
        """Persist or update a ScheduledJob."""
        conn = self._get_conn()
        alert_json = json.dumps(job.alert.model_dump() if hasattr(job.alert, "model_dump") else job.alert)
        conn.execute(
            """
            INSERT OR REPLACE INTO scheduled_jobs
            (id, name, tech, term, interval_hours, alert, is_active, last_run, last_alerted)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job.id,
                job.name,
                job.tech,
                job.term,
                job.interval_hours,
                alert_json,
                1 if getattr(job, "is_active", True) else 0,
                job.last_run,
                job.last_alerted,
            ),
        )
        conn.commit()

    def delete_scheduled_job(self, job_id: str) -> bool:
        """Remove a job from the scheduler store."""
        conn = self._get_conn()
        cur = conn.execute("DELETE FROM scheduled_jobs WHERE id = ?", (job_id,))
        conn.commit()
        return cur.rowcount > 0

    def close(self) -> None:
        """Close the SQLite connection."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None
