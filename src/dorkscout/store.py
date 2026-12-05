"""Persistent SQLite store for Dork Scout.

Handles search history, unique domain accumulation with metadata,
scheduled job persistence, tech-distribution analytics (with optional
date/tech filters) and the new per-engine query result cache (24h TTL).
All tables are created with appropriate indexes for performance.
"""

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import DB_PATH
from .models import DiscoveryResult, ScheduledJob


class DiscoveryStore:
    """SQLite-backed store for searches, domains, jobs and query cache."""

    def __init__(self, db_path: Optional[Path] = None, in_memory: bool = False):
        if in_memory:
            self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            path = db_path or DB_PATH
            path.parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.create_tables()

    def create_tables(self) -> None:
        """Create all tables and indexes (including the new query_cache)."""
        # Search history
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS search_history (
                id INTEGER PRIMARY KEY,
                query TEXT,
                category TEXT,
                tech TEXT,
                term TEXT,
                engine TEXT,
                result_count INTEGER,
                searched_at TEXT
            )
        """)
        # Unique domains with enrichment
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS domains (
                domain TEXT PRIMARY KEY,
                first_seen TEXT,
                last_seen TEXT,
                seen_count INTEGER DEFAULT 1,
                tech TEXT,
                title TEXT,
                domain_age_days INTEGER,
                relevance_score REAL
            )
        """)
        # Scheduled monitoring jobs
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS scheduled_jobs (
                job_id TEXT PRIMARY KEY,
                name TEXT,
                tech TEXT,
                term TEXT,
                interval_hours INTEGER,
                alert_config TEXT,
                last_run TEXT,
                last_alerted TEXT,
                is_active INTEGER DEFAULT 1
            )
        """)
        # Per-engine result cache (new)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS query_cache (
                query TEXT NOT NULL,
                engine TEXT NOT NULL,
                domains TEXT NOT NULL,
                cached_at TEXT NOT NULL,
                PRIMARY KEY (query, engine)
            )
        """)
        # Performance indexes
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_search_time ON search_history(searched_at)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_domains_domain ON domains(domain)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_domains_first ON domains(first_seen)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_domains_last ON domains(last_seen)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_cache_time ON query_cache(cached_at)")
        self.conn.commit()

    def record_search(
        self,
        query: str,
        results: List[DiscoveryResult],
        category: Optional[str] = None,
        tech: Optional[str] = None,
        term: str = "",
        engine: str = "multi",
    ) -> None:
        """Record a search and upsert discovered domains."""
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            """
            INSERT INTO search_history
            (query, category, tech, term, engine, result_count, searched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (query, category, tech, term, engine, len(results), now),
        )
        for r in results:
            tech_json = json.dumps(getattr(r, "tech", []))
            self.conn.execute(
                """
                INSERT INTO domains (
                    domain, first_seen, last_seen, seen_count, tech,
                    title, domain_age_days, relevance_score
                ) VALUES (?, ?, ?, 1, ?, ?, ?, ?)
                ON CONFLICT(domain) DO UPDATE SET
                    last_seen = ?,
                    seen_count = seen_count + 1,
                    tech = ?,
                    title = COALESCE(?, title),
                    domain_age_days = COALESCE(?, domain_age_days),
                    relevance_score = COALESCE(?, relevance_score)
                """,
                (
                    r.domain,
                    now,
                    now,
                    tech_json,
                    getattr(r, "title", ""),
                    getattr(r, "domain_age_days", None),
                    getattr(r, "relevance_score", 0.0),
                    now,
                    tech_json,
                    getattr(r, "title", None),
                    getattr(r, "domain_age_days", None),
                    getattr(r, "relevance_score", None),
                ),
            )
        self.conn.commit()

    def get_search_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Return recent searches ordered by time."""
        cursor = self.conn.execute(
            """
            SELECT * FROM search_history
            ORDER BY searched_at DESC LIMIT ?
            """,
            (limit,),
        )
        return [dict(row) for row in cursor.fetchall()]

    def get_total_unique_domains(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> int:
        """Count unique domains, optionally filtered by date/tech."""
        sql = "SELECT COUNT(DISTINCT domain) FROM domains WHERE 1=1"
        params: List[Any] = []
        if date_from:
            sql += " AND first_seen >= ?"
            params.append(date_from)
        if date_to:
            sql += " AND first_seen <= ?"
            params.append(f"{date_to}T23:59:59")
        if tech_filter:
            clauses = " OR ".join("tech LIKE ?" for _ in tech_filter)
            sql += f" AND ({clauses})"
            params.extend([f"%{t}%" for t in tech_filter])
        cursor = self.conn.execute(sql, params)
        row = cursor.fetchone()
        return row[0] if row else 0

    def get_tech_distribution(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        """Aggregate tech counts (Python-side JSON parsing for simplicity)."""
        sql = "SELECT tech FROM domains WHERE 1=1"
        params: List[Any] = []
        if date_from:
            sql += " AND first_seen >= ?"
            params.append(date_from)
        if date_to:
            sql += " AND first_seen <= ?"
            params.append(f"{date_to}T23:59:59")
        if tech_filter:
            clauses = " OR ".join("tech LIKE ?" for _ in tech_filter)
            sql += f" AND ({clauses})"
            params.extend([f"%{t}%" for t in tech_filter])
        cursor = self.conn.execute(sql, params)
        from collections import Counter
        counts: Counter[str] = Counter()
        for row in cursor.fetchall():
            try:
                tech_list = json.loads(row[0] or "[]")
                for t in tech_list:
                    counts[t] += 1
            except (json.JSONDecodeError, TypeError):
                pass
        return dict(counts)

    def get_unique_domains(
        self, limit: int = 50, tech: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Return persisted domains, optionally filtered by tech."""
        sql = "SELECT * FROM domains"
        params: List[Any] = []
        if tech:
            sql += " WHERE tech LIKE ?"
            params.append(f"%{tech}%")
        sql += " ORDER BY last_seen DESC LIMIT ?"
        params.append(limit)
        cursor = self.conn.execute(sql, params)
        return [dict(row) for row in cursor.fetchall()]

    def add_scheduled_job(self, job: ScheduledJob) -> None:
        """Persist a new scheduled job."""
        if not getattr(job, "job_id", None):
            job.job_id = str(uuid.uuid4())  # type: ignore[attr-defined]
        alert_json = json.dumps(
            job.alert.model_dump(mode="json")
            if hasattr(job.alert, "model_dump")
            else job.alert
        )
        self.conn.execute(
            """
            INSERT OR REPLACE INTO scheduled_jobs
            (job_id, name, tech, term, interval_hours, alert_config,
             last_run, last_alerted, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                job.job_id,
                job.name,
                job.tech,
                job.term,
                job.interval_hours,
                alert_json,
                getattr(job, "last_run", None),
                getattr(job, "last_alerted", None),
            ),
        )
        self.conn.commit()

    def get_scheduled_jobs(self) -> List[ScheduledJob]:
        """Return all active scheduled jobs as model instances."""
        cursor = self.conn.execute(
            "SELECT * FROM scheduled_jobs WHERE is_active = 1"
        )
        jobs: List[ScheduledJob] = []
        for row in cursor.fetchall():
            data = dict(row)
            try:
                alert_data = json.loads(data.get("alert_config", "{}"))
                data["alert"] = alert_data
                if "alert_config" in data:
                    del data["alert_config"]
                job = ScheduledJob.model_validate(data)
                jobs.append(job)
            except Exception:  # pylint: disable=broad-except
                continue
        return jobs

    def delete_scheduled_job(self, job_id: str) -> None:
        """Mark a scheduled job as inactive (soft delete)."""
        self.conn.execute(
            "UPDATE scheduled_jobs SET is_active = 0 WHERE job_id = ?",
            (job_id,),
        )
        self.conn.commit()

    def get_cached_result(self, query: str, engine: str) -> Optional[List[str]]:
        """Return cached domains if present and not expired (TTL = 24h)."""
        cursor = self.conn.execute(
            """
            SELECT domains, cached_at FROM query_cache
            WHERE query = ? AND engine = ?
            """,
            (query.strip(), engine),
        )
        row = cursor.fetchone()
        if not row:
            return None
        domains_json, cached_at_str = row
        try:
            cached_at = datetime.fromisoformat(
                cached_at_str.replace("Z", "+00:00")
            )
            if datetime.now(timezone.utc) - cached_at <= timedelta(hours=24):
                return json.loads(domains_json)
        except Exception:  # pylint: disable=broad-except
            pass
        # Clean up expired entry
        self.conn.execute(
            "DELETE FROM query_cache WHERE query = ? AND engine = ?",
            (query.strip(), engine),
        )
        self.conn.commit()
        return None

    def cache_search_result(self, query: str, engine: str, domains: List[str]) -> None:
        """Cache search result for the exact (query, engine) pair."""
        domains_json = json.dumps(domains[:50])  # cap size
        cached_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        self.conn.execute(
            """
            INSERT OR REPLACE INTO query_cache
            (query, engine, domains, cached_at)
            VALUES (?, ?, ?, ?)
            """,
            (query.strip(), engine, domains_json, cached_at),
        )
        self.conn.commit()

    def close(self) -> None:
        """Close the database connection."""
        self.conn.close()
