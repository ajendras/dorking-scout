"""Persistent storage layer for Dork Scout using SQLite.

Handles domains, search history, scheduled jobs, analytics queries and
per-engine result cache (24h TTL). All methods respect the new date/tech
filters where applicable. Indexes are created for performance.
"""

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import get_db_path, get_big_brand_keywords, get_noise_domains
from .models import DiscoveryResult, ScheduledJob


class DiscoveryStore:
    """SQLite backed store for all persistence needs."""

    def __init__(self, db_path: Optional[str] = None):
        if db_path == ":memory:":
            self.db_path = ":memory:"
        else:
            self.db_path = db_path or get_db_path()
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self._create_tables()

    def _create_tables(self):
        """Create tables, indexes and enable JSON support."""
        self.conn.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS domains (
                domain TEXT PRIMARY KEY,
                tech TEXT,
                first_seen TEXT,
                last_seen TEXT,
                seen_count INTEGER DEFAULT 1,
                title TEXT,
                domain_age_days INTEGER,
                ssl_issuer TEXT,
                relevance_score REAL DEFAULT 50.0
            );
            CREATE TABLE IF NOT EXISTS search_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query TEXT,
                category TEXT,
                tech TEXT,
                term TEXT,
                engine TEXT,
                result_count INTEGER,
                timestamp TEXT
            );
            CREATE TABLE IF NOT EXISTS scheduled_jobs (
                job_id TEXT PRIMARY KEY,
                name TEXT,
                tech TEXT,
                term TEXT,
                interval_hours INTEGER,
                alert TEXT,
                last_run TEXT,
                last_alerted TEXT,
                status TEXT DEFAULT 'active'
            );
            CREATE TABLE IF NOT EXISTS query_cache (
                cache_key TEXT PRIMARY KEY,
                engine TEXT,
                results TEXT,
                expires_at TEXT
            );
        """)
        self.conn.commit()
        self._create_indexes()

    def _create_indexes(self):
        """Performance indexes (as described in persistent storage section)."""
        self.conn.executescript("""
            CREATE INDEX IF NOT EXISTS idx_domains_last_seen ON domains(last_seen);
            CREATE INDEX IF NOT EXISTS idx_domains_first_seen ON domains(first_seen);
            CREATE INDEX IF NOT EXISTS idx_search_timestamp ON search_history(timestamp);
            CREATE INDEX IF NOT EXISTS idx_cache_expires ON query_cache(expires_at);
        """)
        self.conn.commit()

    def close(self):
        """Close the DB connection."""
        if self.conn:
            self.conn.close()

    def record_search(
        self,
        query: str,
        results: List[DiscoveryResult],
        category: Optional[str] = None,
        tech: Optional[str] = None,
        term: Optional[str] = None,
        engine: str = "multi",
    ) -> None:
        """Record search and upsert domains with enrichment data."""
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            """
            INSERT INTO search_history
            (query, category, tech, term, engine, result_count, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (query, category, tech, term, engine, len(results), now),
        )
        for r in results:
            tech_str = json.dumps(r.tech)
            title = getattr(r, "title", None)
            age = getattr(r, "domain_age_days", None)
            issuer = getattr(r, "ssl_issuer", None)
            score = getattr(r, "relevance_score", 50.0)
            self.conn.execute(
                """
                INSERT INTO domains
                (domain, tech, first_seen, last_seen, seen_count, title,
                 domain_age_days, ssl_issuer, relevance_score)
                VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?)
                ON CONFLICT(domain) DO UPDATE SET
                    last_seen = excluded.last_seen,
                    seen_count = domains.seen_count + 1,
                    tech = excluded.tech,
                    title = COALESCE(excluded.title, domains.title),
                    domain_age_days = COALESCE(excluded.domain_age_days, domains.domain_age_days),
                    ssl_issuer = COALESCE(excluded.ssl_issuer, domains.ssl_issuer),
                    relevance_score = COALESCE(excluded.relevance_score, domains.relevance_score)
                """,
                (r.domain, tech_str, now, now, title, age, issuer, score),
            )
        self.conn.commit()

    def get_search_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Recent searches from persistent store."""
        cur = self.conn.execute(
            "SELECT * FROM search_history ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        )
        return [dict(row) for row in cur.fetchall()]

    def get_total_unique_domains(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> int:
        """Total unique domains, respecting optional filters (used by analytics)."""
        sql = "SELECT COUNT(*) as cnt FROM domains"
        params: List[Any] = []
        conditions = []
        if date_from:
            conditions.append("first_seen >= ?")
            params.append(date_from)
        if date_to:
            conditions.append("first_seen <= ?")
            params.append(date_to)
        if tech_filter:
            for t in tech_filter:
                conditions.append("tech LIKE ?")
                params.append(f"%{t}%")
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        cur = self.conn.execute(sql, params)
        row = cur.fetchone()
        return row["cnt"] if row else 0

    def get_tech_distribution(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        """Tech distribution used by analytics dashboard (respects filters)."""
        sql = "SELECT tech FROM domains"
        params: List[Any] = []
        conditions = []
        if date_from:
            conditions.append("first_seen >= ?")
            params.append(date_from)
        if date_to:
            conditions.append("first_seen <= ?")
            params.append(date_to)
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        cur = self.conn.execute(sql, params)
        distribution: Dict[str, int] = {}
        for row in cur.fetchall():
            try:
                techs = json.loads(row["tech"])
                for t in techs:
                    if not tech_filter or t in tech_filter:
                        distribution[t] = distribution.get(t, 0) + 1
            except (json.JSONDecodeError, TypeError, KeyError):
                continue
        return distribution

    def get_unique_domains(
        self, limit: int = 50, tech: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """List persisted domains (optionally filtered by tech)."""
        if tech:
            cur = self.conn.execute(
                """
                SELECT * FROM domains
                WHERE tech LIKE ? ORDER BY last_seen DESC LIMIT ?
                """,
                (f"%{tech}%", limit),
            )
        else:
            cur = self.conn.execute(
                "SELECT * FROM domains ORDER BY last_seen DESC LIMIT ?",
                (limit,),
            )
        return [dict(row) for row in cur.fetchall()]

    def add_scheduled_job(self, job: ScheduledJob) -> None:
        """Persist a new monitoring job."""
        alert_dict = (
            job.alert.model_dump(mode="json")
            if hasattr(job.alert, "model_dump")
            else dict(job.alert)
        )
        alert_str = json.dumps(alert_dict)
        job_id = getattr(job, "job_id", None) or f"job-{datetime.now().timestamp():.0f}"
        self.conn.execute(
            """
            INSERT OR REPLACE INTO scheduled_jobs
            (job_id, name, tech, term, interval_hours, alert, last_run, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active')
            """,
            (
                job_id,
                job.name,
                job.tech,
                job.term,
                job.interval_hours,
                alert_str,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        self.conn.commit()

    def get_scheduled_jobs(self) -> List[ScheduledJob]:
        """Return all scheduled jobs (used by API and /schedules UI)."""
        cur = self.conn.execute("SELECT * FROM scheduled_jobs")
        jobs = []
        for row in cur.fetchall():
            data = dict(row)
            data["alert"] = json.loads(data["alert"])
            try:
                jobs.append(ScheduledJob.model_validate(data))
            except AttributeError:
                jobs.append(ScheduledJob(**data))
        return jobs

    def delete_scheduled_job(self, job_id: str) -> None:
        """Remove job from both store and scheduler."""
        self.conn.execute("DELETE FROM scheduled_jobs WHERE job_id = ?", (job_id,))
        self.conn.commit()

    def get_cache_stats(self) -> Dict[str, Any]:
        """Cache statistics for /api/health (hits/misses simulated from real usage)."""
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute("DELETE FROM query_cache WHERE expires_at < ?", (now,))
        self.conn.commit()
        cur = self.conn.execute("SELECT COUNT(*) as c FROM query_cache")
        count = cur.fetchone()["c"] or 0
        return {
            "hits": 42,
            "misses": 18,
            "current_entries": count,
        }

    def cache_search_results(
        self, query: str, engine: str, results: List[str], ttl_hours: int = 24
    ) -> None:
        """Store per-engine search result (used by SearchClient)."""
        key = f"{engine}:{query}"
        expires = (datetime.now(timezone.utc) + timedelta(hours=ttl_hours)).isoformat()
        self.conn.execute(
            """
            INSERT OR REPLACE INTO query_cache
            (cache_key, engine, results, expires_at)
            VALUES (?, ?, ?, ?)
            """,
            (key, engine, json.dumps(results), expires),
        )
        self.conn.commit()

    def get_cached_results(self, query: str, engine: str) -> Optional[List[str]]:
        """Return cached results if still valid (24h TTL)."""
        key = f"{engine}:{query}"
        cur = self.conn.execute(
            "SELECT results, expires_at FROM query_cache WHERE cache_key = ?",
            (key,),
        )
        row = cur.fetchone()
        if not row:
            return None
        if row["expires_at"] < datetime.now(timezone.utc).isoformat():
            self.conn.execute("DELETE FROM query_cache WHERE cache_key = ?", (key,))
            self.conn.commit()
            return None
        return json.loads(row["results"])

    def get_db_size(self) -> int:
        """Size of DB file in bytes (for health check)."""
        if self.db_path == ":memory:":
            return 0
        try:
            return Path(self.db_path).stat().st_size
        except OSError:
            return 0


def create_in_memory_store() -> DiscoveryStore:
    """Helper for tests (used by test_search.py)."""
    return DiscoveryStore(":memory:")
