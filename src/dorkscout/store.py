"""Persistent SQLite layer for Dork Scout.

Stores search history, unique domains (with first_seen/last_seen and tech JSON),
scheduled monitoring jobs and a per-engine query cache (24h TTL). Provides
aggregated analytics queries that respect optional date-range and tech filters.
"""

import json
import sqlite3
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import (
    AlertConfig,
    AnalyticsSummary,
    DiscoveryResult,
    ScheduledJob,
    SearchHistory,
    StoredDomain,
)


class DiscoveryStore:
    """SQLite-backed store for search history, domains, schedules and cache."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._init_db()

    def _init_db(self) -> None:
        """Create tables, indexes and ensure schema is up-to-date."""
        conn = sqlite3.connect(self.db_path)
        try:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS search_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    query TEXT NOT NULL,
                    results_count INTEGER NOT NULL,
                    timestamp TEXT NOT NULL,
                    category TEXT,
                    tech TEXT,
                    term TEXT
                );

                CREATE TABLE IF NOT EXISTS domains (
                    domain TEXT PRIMARY KEY,
                    tech TEXT NOT NULL,
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    seen_count INTEGER DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS scheduled_jobs (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    tech TEXT NOT NULL,
                    term TEXT NOT NULL,
                    interval_hours INTEGER NOT NULL,
                    alert_type TEXT NOT NULL,
                    target TEXT NOT NULL,
                    last_run TEXT,
                    last_alerted TEXT
                );

                CREATE TABLE IF NOT EXISTS query_cache (
                    cache_key TEXT PRIMARY KEY,
                    engine TEXT NOT NULL,
                    results TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_search_timestamp ON search_history(timestamp);
                CREATE INDEX IF NOT EXISTS idx_domains_first_seen ON domains(first_seen);
                CREATE INDEX IF NOT EXISTS idx_domains_last_seen ON domains(last_seen);
                CREATE INDEX IF NOT EXISTS idx_domains_tech ON domains(tech);
                CREATE INDEX IF NOT EXISTS idx_cache_created ON query_cache(created_at);
            """)
            conn.commit()
        finally:
            conn.close()

    def get_connection(self) -> sqlite3.Connection:
        """Return a connection with row factory set."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def record_search(
        self,
        query: str,
        results: List[DiscoveryResult],
        category: Optional[str] = None,
        tech: Optional[str] = None,
        term: Optional[str] = None,
        engine: str = "multi",
    ) -> None:
        """Record a search and upsert discovered domains."""
        conn = self.get_connection()
        try:
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                INSERT INTO search_history
                (query, results_count, timestamp, category, tech, term)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (query, len(results), now, category, tech, term),
            )

            for result in results:
                tech_json = json.dumps(result.tech)
                conn.execute(
                    """
                    INSERT INTO domains (domain, tech, first_seen, last_seen, seen_count)
                    VALUES (?, ?, ?, ?, 1)
                    ON CONFLICT(domain) DO UPDATE SET
                        last_seen = ?,
                        seen_count = seen_count + 1,
                        tech = json_patch(tech, ?)
                    """,
                    (result.domain, tech_json, now, now, now, tech_json),
                )

            conn.commit()
        finally:
            conn.close()

    def get_search_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Return recent searches ordered by timestamp descending."""
        conn = self.get_connection()
        try:
            rows = conn.execute(
                """
                SELECT * FROM search_history
                ORDER BY timestamp DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def get_total_unique_domains(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> int:
        """Count distinct domains, optionally filtered by date and tech."""
        conn = self.get_connection()
        try:
            query = "SELECT COUNT(DISTINCT domain) as total FROM domains WHERE 1=1"
            params: List[Any] = []
            if date_from:
                query += " AND first_seen >= ?"
                params.append(date_from)
            if date_to:
                query += " AND first_seen <= ?"
                params.append(f"{date_to}T23:59:59")
            if tech_filter:
                conditions = ["tech LIKE ?" for _ in tech_filter]
                query += f" AND ({' OR '.join(conditions)})"
                for t in tech_filter:
                    params.append(f"%{t}%")
            row = conn.execute(query, params).fetchone()
            return row["total"] if row else 0
        finally:
            conn.close()

    def get_tech_distribution(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        """Return count of domains per technology, respecting filters."""
        conn = self.get_connection()
        try:
            query = "SELECT tech FROM domains WHERE 1=1"
            params: List[Any] = []
            if date_from:
                query += " AND first_seen >= ?"
                params.append(date_from)
            if date_to:
                query += " AND first_seen <= ?"
                params.append(f"{date_to}T23:59:59")
            if tech_filter:
                conditions = ["tech LIKE ?" for _ in tech_filter]
                query += f" AND ({' OR '.join(conditions)})"
                for t in tech_filter:
                    params.append(f"%{t}%")
            rows = conn.execute(query, params).fetchall()

            counts: Dict[str, int] = defaultdict(int)
            for row in rows:
                try:
                    tech_list = json.loads(row["tech"])
                    for t in tech_list:
                        counts[t] += 1
                except (json.JSONDecodeError, TypeError, KeyError):
                    continue
            return dict(counts)
        finally:
            conn.close()

    def get_domain_age_distribution(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        """Return binned counts of domains by age (derived from first_seen).

        Buckets are fixed and returned in chronological order even when count is zero.
        Respects the same date and tech filters used by other analytics methods.
        """
        conn = self.get_connection()
        try:
            query = """
                SELECT
                    CASE
                        WHEN (julianday('now') - julianday(substr(first_seen, 1, 19))) < 30 THEN '0-30 days'
                        WHEN (julianday('now') - julianday(substr(first_seen, 1, 19))) < 90 THEN '31-90 days'
                        WHEN (julianday('now') - julianday(substr(first_seen, 1, 19))) < 365 THEN '91-365 days'
                        WHEN (julianday('now') - julianday(substr(first_seen, 1, 19))) < 730 THEN '1-2 years'
                        ELSE '>2 years'
                    END as bucket,
                    COUNT(DISTINCT domain) as cnt
                FROM domains
                WHERE 1=1
            """
            params: List[Any] = []
            if date_from:
                query += " AND first_seen >= ?"
                params.append(f"{date_from}T00:00:00")
            if date_to:
                query += " AND first_seen <= ?"
                params.append(f"{date_to}T23:59:59")
            if tech_filter and len(tech_filter) > 0:
                conditions = ["tech LIKE ?" for _ in tech_filter]
                query += f" AND ({' OR '.join(conditions)})"
                for t in tech_filter:
                    params.append(f"%{t}%")
            query += " GROUP BY bucket"
            rows = conn.execute(query, params).fetchall()

            dist = {row["bucket"]: row["cnt"] for row in rows}
            ordered_buckets = [
                "0-30 days",
                "31-90 days",
                "91-365 days",
                "1-2 years",
                ">2 years",
            ]
            return {b: dist.get(b, 0) for b in ordered_buckets}
        finally:
            conn.close()

    def get_unique_domains(
        self, limit: int = 50, tech: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Return list of persisted domains, optionally filtered by tech."""
        conn = self.get_connection()
        try:
            query = """
                SELECT domain, tech, first_seen, last_seen, seen_count
                FROM domains
            """
            params: List[Any] = []
            if tech:
                query += " WHERE tech LIKE ?"
                params.append(f"%{tech}%")
            query += " ORDER BY first_seen DESC LIMIT ?"
            params.append(limit)
            rows = conn.execute(query, params).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def add_scheduled_job(self, job: ScheduledJob) -> None:
        """Persist a new scheduled monitoring job."""
        conn = self.get_connection()
        try:
            conn.execute(
                """
                INSERT INTO scheduled_jobs
                (id, name, tech, term, interval_hours, alert_type, target, last_run, last_alerted)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job.id,
                    job.name,
                    job.tech,
                    job.term,
                    job.interval_hours,
                    job.alert.alert_type,
                    job.alert.target,
                    job.last_run,
                    job.last_alerted,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def get_scheduled_jobs(self) -> List[ScheduledJob]:
        """Return all persisted scheduled jobs as model instances."""
        conn = self.get_connection()
        try:
            rows = conn.execute("SELECT * FROM scheduled_jobs").fetchall()
            jobs = []
            for row in rows:
                d = dict(row)
                alert = AlertConfig(
                    alert_type=d["alert_type"], target=d.get("target", "")
                )
                job = ScheduledJob(
                    id=d["id"],
                    name=d["name"],
                    tech=d["tech"],
                    term=d.get("term", ""),
                    interval_hours=d["interval_hours"],
                    alert=alert,
                    last_run=d.get("last_run"),
                    last_alerted=d.get("last_alerted"),
                )
                jobs.append(job)
            return jobs
        finally:
            conn.close()

    def delete_scheduled_job(self, job_id: str) -> None:
        """Remove a scheduled job by ID."""
        conn = self.get_connection()
        try:
            conn.execute("DELETE FROM scheduled_jobs WHERE id = ?", (job_id,))
            conn.commit()
        finally:
            conn.close()

    def cache_results(self, key: str, engine: str, results: List[str]) -> None:
        """Store search results for 24h."""
        conn = self.get_connection()
        try:
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                INSERT OR REPLACE INTO query_cache (cache_key, engine, results, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (key, engine, json.dumps(results), now),
            )
            conn.commit()
        finally:
            conn.close()

    def get_cached_results(self, key: str, engine: str) -> Optional[List[str]]:
        """Return cached results if younger than 24 hours."""
        conn = self.get_connection()
        try:
            row = conn.execute(
                """
                SELECT results, created_at FROM query_cache
                WHERE cache_key = ? AND engine = ?
                """,
                (key, engine),
            ).fetchone()
            if not row:
                return None
            created = datetime.fromisoformat(row["created_at"])
            if (datetime.now(timezone.utc) - created).total_seconds() > 86400:
                self._prune_cache()
                return None
            return json.loads(row["results"])
        finally:
            conn.close()

    def _prune_cache(self) -> None:
        """Remove entries older than 24h."""
        conn = self.get_connection()
        try:
            cutoff = (
                datetime.now(timezone.utc) - timezone.timedelta(days=1)
            ).isoformat()
            conn.execute("DELETE FROM query_cache WHERE created_at < ?", (cutoff,))
            conn.commit()
        finally:
            conn.close()
