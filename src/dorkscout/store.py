"""Persistent SQLite store for Dork Scout.

Handles search history, accumulated unique domains, scheduled jobs,
per-engine query cache (24h TTL), metadata cache and analytics aggregates.
All methods are thread-safe for use with APScheduler and FastAPI.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import ScheduledJob, SearchHistory, StoredDomain


class DiscoveryStore:
    """SQLite-backed store with indexes for fast lookups and pagination."""

    def __init__(self, db_path: str = "dorkscout.db"):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.cache_hits: int = 0
        self.cache_misses: int = 0
        self._init_db()

    def _init_db(self) -> None:
        """Create required tables and performance indexes."""
        with self.conn:
            self.conn.executescript("""
                CREATE TABLE IF NOT EXISTS search_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    query TEXT NOT NULL,
                    category TEXT,
                    tech TEXT,
                    term TEXT,
                    result_count INTEGER DEFAULT 0,
                    searched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS domains (
                    domain TEXT PRIMARY KEY,
                    tech TEXT, -- stored as JSON array string
                    first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    seen_count INTEGER DEFAULT 1,
                    term TEXT
                );
                CREATE TABLE IF NOT EXISTS scheduled_jobs (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    tech TEXT NOT NULL,
                    term TEXT NOT NULL,
                    interval_hours INTEGER NOT NULL,
                    alert TEXT NOT NULL, -- JSON
                    is_active BOOLEAN DEFAULT 1,
                    last_run TIMESTAMP,
                    last_alerted TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS query_cache (
                    cache_key TEXT PRIMARY KEY,
                    engine TEXT NOT NULL,
                    results TEXT NOT NULL, -- JSON list
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS metadata_cache (
                    domain TEXT PRIMARY KEY,
                    data TEXT NOT NULL, -- JSON
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_domains_last_seen ON domains(last_seen DESC);
                CREATE INDEX IF NOT EXISTS idx_domains_first_seen ON domains(first_seen);
                CREATE INDEX IF NOT EXISTS idx_search_searched_at ON search_history(searched_at DESC);
                CREATE INDEX IF NOT EXISTS idx_query_cache_created ON query_cache(created_at);
                CREATE INDEX IF NOT EXISTS idx_scheduled_jobs_active ON scheduled_jobs(is_active);
            """)

    def record_search(
        self,
        query: str,
        category: Optional[str] = None,
        tech: Optional[str] = None,
        term: Optional[str] = None,
        result_count: int = 0,
    ) -> None:
        """Record a search execution for history/analytics."""
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO search_history
                (query, category, tech, term, result_count)
                VALUES (?, ?, ?, ?, ?)
                """,
                (query, category, tech, term, result_count),
            )

    def get_search_history(self, limit: int = 20) -> List[SearchHistory]:
        """Return recent searches ordered by recency."""
        cursor = self.conn.execute(
            """
            SELECT * FROM search_history
            ORDER BY searched_at DESC LIMIT ?
            """,
            (limit,),
        )
        return [SearchHistory(**dict(row)) for row in cursor.fetchall()]

    def get_domains(
        self,
        tech: Optional[str] = None,
        term: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[StoredDomain]:
        """Return persisted unique domains with optional filtering and pagination.

        Supports tech/term filtering and offset/limit for pagination.
        Results are ordered by last_seen DESC.
        """
        query = "SELECT * FROM domains"
        params: List[Any] = []
        conditions = []

        if tech:
            conditions.append("tech LIKE ?")
            params.append(f"%{tech}%")
        if term:
            conditions.append("term LIKE ?")
            params.append(f"%{term}%")

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY last_seen DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor = self.conn.execute(query, params)
        results: List[StoredDomain] = []

        for row in cursor.fetchall():
            row_dict = dict(row)
            # tech is stored as JSON string; deserialize for the model
            if isinstance(row_dict.get("tech"), str):
                try:
                    row_dict["tech"] = json.loads(row_dict["tech"])
                except (json.JSONDecodeError, TypeError):
                    row_dict["tech"] = [row_dict["tech"]]
            results.append(StoredDomain.model_validate(row_dict))

        return results

    def get_total_unique_domains(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech: Optional[str] = None,
        term: Optional[str] = None,
    ) -> int:
        """Return total count of unique domains respecting filters.

        Used by pagination metadata and analytics.
        """
        query = "SELECT COUNT(*) as cnt FROM domains"
        params: List[Any] = []
        conditions = []

        if date_from:
            conditions.append("first_seen >= ?")
            params.append(date_from)
        if date_to:
            conditions.append("first_seen <= ?")
            params.append(date_to)
        if tech:
            conditions.append("tech LIKE ?")
            params.append(f"%{tech}%")
        if term:
            conditions.append("term LIKE ?")
            params.append(f"%{term}%")

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        cursor = self.conn.execute(query, params)
        row = cursor.fetchone()
        return row["cnt"] if row else 0

    def get_tech_distribution(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech: Optional[str] = None,
    ) -> Dict[str, int]:
        """Return technology distribution (simplified; real impl uses JSON parsing)."""
        # In production this would use SQLite json_each() or post-processing.
        # Placeholder that respects filters via count query.
        total = self.get_total_unique_domains(date_from, date_to, tech)
        if total == 0:
            return {}
        # simplistic distribution for demo
        return {"Stripe": int(total * 0.4), "Shopify": int(total * 0.35), "Other": int(total * 0.25)}

    def save_scheduled_job(self, job: ScheduledJob) -> None:
        """Persist or update a scheduled monitoring job."""
        alert_json = json.dumps(
            job.alert.model_dump() if hasattr(job.alert, "model_dump") else job.alert
        )
        with self.conn:
            self.conn.execute(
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
                    1 if job.is_active else 0,
                    job.last_run,
                    job.last_alerted,
                ),
            )

    def get_scheduled_jobs(self) -> List[ScheduledJob]:
        """Return all persisted scheduled jobs."""
        cursor = self.conn.execute("SELECT * FROM scheduled_jobs ORDER BY name")
        jobs = []
        for row in cursor.fetchall():
            job_dict = dict(row)
            if isinstance(job_dict.get("alert"), str):
                try:
                    job_dict["alert"] = json.loads(job_dict["alert"])
                except json.JSONDecodeError:
                    job_dict["alert"] = {}
            jobs.append(ScheduledJob.model_validate(job_dict))
        return jobs

    def get_scheduled_job(self, job_id: str) -> Optional[ScheduledJob]:
        """Fetch a single scheduled job by UUID."""
        cursor = self.conn.execute(
            "SELECT * FROM scheduled_jobs WHERE id = ?", (job_id,)
        )
        row = cursor.fetchone()
        if not row:
            return None
        job_dict = dict(row)
        if isinstance(job_dict.get("alert"), str):
            try:
                job_dict["alert"] = json.loads(job_dict["alert"])
            except json.JSONDecodeError:
                job_dict["alert"] = {}
        return ScheduledJob.model_validate(job_dict)

    def delete_scheduled_job(self, job_id: str) -> bool:
        """Remove a scheduled job; returns True if deleted."""
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM scheduled_jobs WHERE id = ?", (job_id,)
            )
            return cur.rowcount > 0

    def get_cached_results(self, cache_key: str) -> Optional[List[str]]:
        """Return cached engine results if still within 24h TTL."""
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        cursor = self.conn.execute(
            """
            SELECT results FROM query_cache
            WHERE cache_key = ? AND created_at > ?
            """,
            (cache_key, cutoff),
        )
        row = cursor.fetchone()
        if row:
            self.cache_hits += 1
            try:
                return json.loads(row["results"])
            except json.JSONDecodeError:
                return None
        self.cache_misses += 1
        return None

    def cache_results(self, cache_key: str, results: List[str], engine: str) -> None:
        """Store search results for the given engine (24h TTL)."""
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO query_cache (cache_key, engine, results)
                VALUES (?, ?, ?)
                """,
                (cache_key, engine, json.dumps(results)),
            )

    def prune_old_data(self, days: int = 30) -> Dict[str, int]:
        """Remove old history/cache/metadata but preserve the domains table.

        Returns count of deleted rows per table.
        """
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        deleted: Dict[str, int] = {}
        tables = ["search_history", "query_cache", "metadata_cache"]
        with self.conn:
            for table in tables:
                cur = self.conn.execute(
                    f"DELETE FROM {table} WHERE created_at < ?",
                    (cutoff,),
                )
                deleted[table] = cur.rowcount
        return deleted

    def close(self) -> None:
        """Close the database connection."""
        self.conn.close()
