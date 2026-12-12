"""Persistent SQLite store for searches, unique domains, scheduled jobs, query cache and metadata.

Includes indexes for performance, per-engine query cache (24h TTL), metadata cache (7-day TTL),
tech distribution analytics with optional date/tech filters, and scheduled job CRUD.
"""

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import DB_PATH, METADATA_TTL_DAYS
from .models import (
    AlertConfig,
    AnalyticsSummary,
    DiscoveryResult,
    ScheduledJob,
    SearchHistory,
    StoredDomain,
)


class DiscoveryStore:
    """SQLite-backed store for all persistence needs."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or DB_PATH
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self):
        """Create tables and indexes (including performance indexes and cache tables)."""
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS searches (
                id INTEGER PRIMARY KEY,
                query TEXT NOT NULL,
                category TEXT,
                tech TEXT,
                term TEXT,
                engine TEXT,
                result_count INTEGER,
                timestamp TEXT
            );
            CREATE TABLE IF NOT EXISTS domains (
                domain TEXT PRIMARY KEY,
                tech TEXT,
                first_seen TEXT,
                last_seen TEXT,
                seen_count INTEGER DEFAULT 1,
                metadata TEXT
            );
            CREATE TABLE IF NOT EXISTS metadata_cache (
                domain TEXT PRIMARY KEY,
                metadata TEXT,
                cached_at TEXT
            );
            CREATE TABLE IF NOT EXISTS scheduled_jobs (
                job_id TEXT PRIMARY KEY,
                name TEXT,
                tech TEXT,
                term TEXT,
                interval_hours INTEGER,
                alert_config TEXT,
                last_run TEXT,
                last_alerted TEXT
            );
            CREATE TABLE IF NOT EXISTS query_cache (
                cache_key TEXT PRIMARY KEY,
                engine TEXT,
                results TEXT,
                cached_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_searches_timestamp ON searches(timestamp);
            CREATE INDEX IF NOT EXISTS idx_domains_domain ON domains(domain);
            CREATE INDEX IF NOT EXISTS idx_domains_last_seen ON domains(last_seen);
            CREATE INDEX IF NOT EXISTS idx_metadata_cached_at ON metadata_cache(cached_at);
        """)
        self.conn.commit()

    def cache_metadata(self, domain: str, metadata: Dict[str, Any]) -> None:
        """Cache metadata (respects provided cached_at for tests)."""
        meta = metadata.copy()
        if "cached_at" not in meta:
            meta["cached_at"] = datetime.now(timezone.utc).isoformat()
        meta_json = json.dumps(meta)
        self.conn.execute(
            "INSERT OR REPLACE INTO metadata_cache (domain, metadata, cached_at) VALUES (?, ?, ?)",
            (domain.lower(), meta_json, meta["cached_at"]),
        )
        self.conn.commit()

    def get_cached_metadata(self, domain: str) -> Optional[Dict[str, Any]]:
        """Return cached metadata if within TTL, otherwise expire it."""
        row = self.conn.execute(
            "SELECT metadata, cached_at FROM metadata_cache WHERE domain = ?",
            (domain.lower(),),
        ).fetchone()
        if not row:
            return None
        try:
            metadata = json.loads(row["metadata"])
            cached_str = row["cached_at"] or metadata.get("cached_at")
            if not cached_str:
                return metadata
            cached_at = datetime.fromisoformat(cached_str.replace("Z", "+00:00"))
            if datetime.now(timezone.utc) - cached_at > timedelta(days=METADATA_TTL_DAYS):
                self.conn.execute(
                    "DELETE FROM metadata_cache WHERE domain = ?", (domain.lower(),)
                )
                self.conn.commit()
                return None
            return metadata
        except Exception:
            return None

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
        timestamp = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            """INSERT INTO searches
               (query, category, tech, term, engine, result_count, timestamp)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (query, category, tech, term, engine, len(results), timestamp),
        )
        for result in results:
            self._upsert_domain(result)
        self.conn.commit()

    def _upsert_domain(self, result: DiscoveryResult) -> None:
        """Upsert domain with tech, timestamps and seen count."""
        domain = result.domain.lower()
        tech_json = json.dumps(result.tech)
        now = datetime.now(timezone.utc).isoformat()
        meta = json.dumps(
            {
                "title": getattr(result, "title", ""),
                "relevance_score": getattr(result, "relevance_score", None),
            }
        )
        self.conn.execute(
            """INSERT INTO domains (domain, tech, first_seen, last_seen, seen_count, metadata)
               VALUES (?, ?, ?, ?, 1, ?)
               ON CONFLICT(domain) DO UPDATE SET
                   last_seen = excluded.last_seen,
                   seen_count = domains.seen_count + 1,
                   tech = excluded.tech,
                   metadata = excluded.metadata""",
            (domain, tech_json, now, now, meta),
        )

    def get_search_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Return recent searches."""
        if self.conn is None:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
        rows = self.conn.execute(
            "SELECT * FROM searches ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_unique_domains(
        self, limit: int = 50, tech: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Return persisted unique domains (optionally filtered by tech)."""
        if self.conn is None:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
        query = "SELECT domain, tech, first_seen, last_seen, seen_count FROM domains"
        params: List[Any] = []
        if tech:
            query += " WHERE tech LIKE ?"
            params.append(f"%{tech}%")
        query += " ORDER BY last_seen DESC LIMIT ?"
        params.append(limit)
        rows = self.conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def get_total_unique_domains(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> int:
        """Return count of unique domains (respecting optional filters)."""
        if self.conn is None:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
        query = "SELECT COUNT(*) as cnt FROM domains"
        params: List[Any] = []
        where = []
        if date_from:
            where.append("first_seen >= ?")
            params.append(date_from)
        if date_to:
            where.append("first_seen <= ?")
            params.append(date_to)
        if tech_filter:
            tech_conditions = " OR ".join("tech LIKE ?" for _ in tech_filter)
            where.append(f"({tech_conditions})")
            params.extend([f"%{t}%" for t in tech_filter])
        if where:
            query += " WHERE " + " AND ".join(where)
        row = self.conn.execute(query, params).fetchone()
        return row["cnt"] if row else 0

    def get_tech_distribution(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        """Return tech -> count distribution (respecting filters)."""
        if self.conn is None:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
        query = "SELECT tech FROM domains"
        params: List[Any] = []
        where = []
        if date_from:
            where.append("first_seen >= ?")
            params.append(date_from)
        if date_to:
            where.append("first_seen <= ?")
            params.append(date_to)
        if where:
            query += " WHERE " + " AND ".join(where)
        rows = self.conn.execute(query, params).fetchall()
        dist: Dict[str, int] = {}
        for row in rows:
            try:
                techs = json.loads(row["tech"])
                for t in techs:
                    if not tech_filter or t in tech_filter:
                        dist[t] = dist.get(t, 0) + 1
            except Exception:
                continue
        return dist

    def add_scheduled_job(self, job: ScheduledJob) -> None:
        """Persist a new scheduled job."""
        if self.conn is None:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
        alert_json = json.dumps(job.alert.model_dump(mode="json") if job.alert else {})
        self.conn.execute(
            """INSERT OR REPLACE INTO scheduled_jobs
               (job_id, name, tech, term, interval_hours, alert_config, last_run, last_alerted)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                job.job_id,
                job.name,
                job.tech,
                job.term,
                job.interval_hours,
                alert_json,
                job.last_run,
                job.last_alerted,
            ),
        )
        self.conn.commit()

    def get_scheduled_jobs(self) -> List[ScheduledJob]:
        """Return all scheduled jobs as model instances."""
        if self.conn is None:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
        rows = self.conn.execute("SELECT * FROM scheduled_jobs").fetchall()
        jobs = []
        for row in rows:
            data = dict(row)
            alert_data = json.loads(data.get("alert_config", "{}"))
            data["alert"] = AlertConfig.model_validate(alert_data) if alert_data else None
            jobs.append(ScheduledJob.model_validate(data))
        return jobs

    def delete_scheduled_job(self, job_id: str) -> None:
        """Remove a scheduled job."""
        if self.conn is None:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
        self.conn.execute("DELETE FROM scheduled_jobs WHERE job_id = ?", (job_id,))
        self.conn.commit()

    def close(self):
        """Close the database connection (idempotent)."""
        if self.conn is not None:
            self.conn.close()
            self.conn = None


__all__ = ["DiscoveryStore"]
