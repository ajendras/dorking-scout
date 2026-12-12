"""Persistent SQLite layer for Dork Scout.

DiscoveryStore manages:
- search history
- unique domains with first/last seen timestamps and tech
- scheduled monitoring jobs
- per-engine query cache (24h TTL)
- NEW: metadata_cache for domain age, SSL issuer/validity with 7-day TTL

All tables are created with performance indexes. The metadata cache
is consulted before hitting external APIs (Wayback CDX, crt.sh) and
is automatically expired after METADATA_TTL_DAYS.
"""

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from .config import DB_PATH, METADATA_TTL_DAYS, get_noise_domains
from .models import (
    AnalyticsSummary,
    DiscoveryResult,
    MetadataCache,
    ScheduledJob,
    SearchHistory,
    StoredDomain,
)


class DiscoveryStore:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or str(DB_PATH)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self) -> None:
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS searches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query TEXT NOT NULL,
                category TEXT,
                tech TEXT,
                term TEXT,
                engine TEXT,
                result_count INTEGER,
                timestamp TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS domains (
                domain TEXT PRIMARY KEY,
                first_seen TEXT,
                last_seen TEXT,
                seen_count INTEGER DEFAULT 1,
                tech JSON,
                title TEXT,
                domain_age_days INTEGER,
                ssl_issuer TEXT,
                relevance_score REAL
            );
            CREATE TABLE IF NOT EXISTS scheduled_jobs (
                job_id TEXT PRIMARY KEY,
                name TEXT,
                tech TEXT,
                term TEXT,
                interval_hours INTEGER,
                alert_config JSON,
                last_run TEXT,
                last_alerted TEXT,
                is_active INTEGER DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS query_cache (
                cache_key TEXT PRIMARY KEY,
                engine TEXT,
                results JSON,
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS metadata_cache (
                domain TEXT PRIMARY KEY,
                domain_age_days INTEGER,
                creation_date TEXT,
                ssl_issuer TEXT,
                ssl_valid_from TEXT,
                ssl_valid_to TEXT,
                relevance_score REAL,
                cached_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_searches_ts ON searches(timestamp);
            CREATE INDEX IF NOT EXISTS idx_domains_seen ON domains(last_seen);
            CREATE INDEX IF NOT EXISTS idx_domains_first ON domains(first_seen);
            CREATE INDEX IF NOT EXISTS idx_query_cache_at ON query_cache(created_at);
            CREATE INDEX IF NOT EXISTS idx_metadata_cached_at ON metadata_cache(cached_at);
        """)
        self.conn.commit()

    def record_search(
        self,
        query: str,
        results: List[DiscoveryResult],
        category: Optional[str] = None,
        tech: Optional[str] = None,
        term: Optional[str] = None,
        engine: str = "multi",
    ) -> None:
        """Record a search and update domain metadata (including cache)."""
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            """
            INSERT INTO searches (query, category, tech, term, engine, result_count, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (query, category, tech, term, engine, len(results), now),
        )

        for r in results:
            tech_json = json.dumps(r.tech)
            self.conn.execute(
                """
                INSERT INTO domains (
                    domain, first_seen, last_seen, seen_count, tech,
                    title, domain_age_days, ssl_issuer, relevance_score
                )
                VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)
                ON CONFLICT(domain) DO UPDATE SET
                    last_seen = excluded.last_seen,
                    seen_count = domains.seen_count + 1,
                    tech = json_patch(domains.tech, excluded.tech),
                    title = COALESCE(excluded.title, domains.title),
                    domain_age_days = COALESCE(excluded.domain_age_days, domains.domain_age_days),
                    ssl_issuer = COALESCE(excluded.ssl_issuer, domains.ssl_issuer),
                    relevance_score = COALESCE(excluded.relevance_score, domains.relevance_score)
                """,
                (
                    r.domain.lower(),
                    now,
                    now,
                    tech_json,
                    r.title,
                    r.domain_age_days,
                    r.ssl_issuer,
                    r.relevance_score,
                ),
            )

            # Also populate metadata cache
            meta = {
                "domain_age_days": r.domain_age_days,
                "creation_date": getattr(r, "creation_date", None),
                "ssl_issuer": r.ssl_issuer,
                "ssl_valid_from": getattr(r, "ssl_valid_from", None),
                "ssl_valid_to": getattr(r, "ssl_valid_to", None),
                "relevance_score": r.relevance_score,
            }
            if any(v is not None for v in meta.values() if v != []):
                self.cache_metadata(r.domain, meta)

        self.conn.commit()

    def get_search_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Return recent searches."""
        rows = self.conn.execute(
            "SELECT * FROM searches ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_unique_domains(
        self, limit: int = 50, tech: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Return persisted unique domains, optionally filtered by tech."""
        query = "SELECT * FROM domains"
        params: List[Any] = []
        if tech:
            query += " WHERE tech LIKE ?"
            params.append(f"%{tech}%")
        query += " ORDER BY last_seen DESC LIMIT ?"
        params.append(limit)
        rows = self.conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def get_tech_distribution(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        """Aggregate tech counts respecting optional date and tech filters."""
        query = "SELECT tech FROM domains"
        where = []
        params: List[Any] = []
        if date_from:
            where.append("first_seen >= ?")
            params.append(date_from)
        if date_to:
            where.append("first_seen <= ?")
            params.append(date_to + "T23:59:59")
        if where:
            query += " WHERE " + " AND ".join(where)
        rows = self.conn.execute(query, params).fetchall()
        dist: Dict[str, int] = {}
        for row in rows:
            techs = json.loads(row["tech"] or "[]")
            for t in techs:
                if not tech_filter or t in tech_filter:
                    dist[t] = dist.get(t, 0) + 1
        return dist

    def get_total_unique_domains(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> int:
        """Count distinct domains, optionally filtered."""
        query = "SELECT COUNT(DISTINCT domain) as cnt FROM domains"
        where = []
        params: List[Any] = []
        if date_from:
            where.append("first_seen >= ?")
            params.append(date_from)
        if date_to:
            where.append("first_seen <= ?")
            params.append(date_to + "T23:59:59")
        if where:
            query += " WHERE " + " AND ".join(where)
        row = self.conn.execute(query, params).fetchone()
        return row["cnt"] if row else 0

    def get_cached_query(self, cache_key: str, engine: str) -> Optional[List[str]]:
        """Return cached search results if still fresh (24h)."""
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        row = self.conn.execute(
            """
            SELECT results FROM query_cache
            WHERE cache_key = ? AND engine = ? AND created_at > ?
            """,
            (cache_key, engine, cutoff),
        ).fetchone()
        if row:
            return json.loads(row["results"])
        return None

    def cache_query(self, cache_key: str, engine: str, results: List[str]) -> None:
        """Store search results for 24h."""
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            """
            INSERT OR REPLACE INTO query_cache (cache_key, engine, results, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (cache_key, engine, json.dumps(results), now),
        )
        self.conn.commit()

    def get_cached_metadata(self, domain: str) -> Optional[Dict[str, Any]]:
        """Return cached metadata if within the configured TTL (default 7 days)."""
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=METADATA_TTL_DAYS)
        ).isoformat()
        row = self.conn.execute(
            """
            SELECT domain_age_days, creation_date, ssl_issuer,
                   ssl_valid_from, ssl_valid_to, relevance_score, cached_at
            FROM metadata_cache
            WHERE domain = ? AND cached_at > ?
            """,
            (domain.lower(), cutoff),
        ).fetchone()
        if row:
            return dict(row)
        return None

    def cache_metadata(self, domain: str, metadata: Dict[str, Any]) -> None:
        """Store or replace enriched metadata with current timestamp."""
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            """
            INSERT OR REPLACE INTO metadata_cache
            (domain, domain_age_days, creation_date, ssl_issuer,
             ssl_valid_from, ssl_valid_to, relevance_score, cached_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                domain.lower(),
                metadata.get("domain_age_days"),
                metadata.get("creation_date"),
                metadata.get("ssl_issuer"),
                metadata.get("ssl_valid_from"),
                metadata.get("ssl_valid_to"),
                metadata.get("relevance_score"),
                now,
            ),
        )
        self.conn.commit()

    def add_scheduled_job(self, job: ScheduledJob) -> None:
        """Persist a new monitoring job."""
        self.conn.execute(
            """
            INSERT OR REPLACE INTO scheduled_jobs
            (job_id, name, tech, term, interval_hours, alert_config, last_run, last_alerted, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job.job_id,
                job.name,
                job.tech,
                job.term,
                job.interval_hours,
                json.dumps(job.alert.model_dump()),
                job.last_run,
                job.last_alerted,
                int(job.is_active),
            ),
        )
        self.conn.commit()

    def get_scheduled_jobs(self) -> List[ScheduledJob]:
        """Return all scheduled jobs."""
        rows = self.conn.execute("SELECT * FROM scheduled_jobs WHERE is_active = 1").fetchall()
        jobs = []
        for row in rows:
            data = dict(row)
            alert_data = json.loads(data.pop("alert_config", "{}"))
            data["alert"] = alert_data
            jobs.append(ScheduledJob.model_validate(data))
        return jobs

    def delete_scheduled_job(self, job_id: str) -> bool:
        """Remove a job."""
        self.conn.execute("DELETE FROM scheduled_jobs WHERE job_id = ?", (job_id,))
        self.conn.commit()
        return True

    def prune_stale_cache(self) -> int:
        """Remove expired query cache and old metadata (older than 30 days)."""
        now = datetime.now(timezone.utc)
        q_cutoff = (now - timedelta(hours=24)).isoformat()
        m_cutoff = (now - timedelta(days=30)).isoformat()
        self.conn.execute("DELETE FROM query_cache WHERE created_at < ?", (q_cutoff,))
        self.conn.execute("DELETE FROM metadata_cache WHERE cached_at < ?", (m_cutoff,))
        self.conn.commit()
        return self.conn.total_changes

    def close(self) -> None:
        self.conn.close()


__all__ = ["DiscoveryStore"]
