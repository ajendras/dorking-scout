import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import DB_PATH, METADATA_TTL_DAYS, get_big_brand_keywords
from .models import (
    AlertConfig,
    AnalyticsSummary,
    DiscoveryResult,
    ScheduledJob,
    SearchHistory,
    StoredDomain,
)


class DiscoveryStore:
    """Persistent SQLite store for search history, unique domains, scheduled jobs and query cache."""

    def __init__(self, db_path: Optional[Path] = None, in_memory: bool = False):
        """Support in_memory for tests (uses :memory: SQLite DB)."""
        if in_memory:
            self.db_path = ":memory:"
        else:
            self.db_path = db_path or DB_PATH
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self._create_tables()
        self._create_indexes()

    def _create_tables(self) -> None:
        """Create all tables with schema matching current models."""
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS domains (
                domain TEXT PRIMARY KEY,
                tech TEXT,
                first_seen TEXT,
                last_seen TEXT,
                seen_count INTEGER DEFAULT 1,
                title TEXT,
                domain_age_days INTEGER,
                creation_date TEXT,
                ssl_issuer TEXT,
                ssl_valid_from TEXT,
                ssl_valid_to TEXT,
                relevance_score INTEGER,
                metadata_cached_at TEXT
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
                alert_config TEXT,
                last_run TEXT,
                last_alerted TEXT,
                status TEXT
            );
            CREATE TABLE IF NOT EXISTS query_cache (
                cache_key TEXT PRIMARY KEY,
                engine TEXT,
                results TEXT,
                expires_at TEXT
            );
        """)
        self.conn.commit()

    def _create_indexes(self) -> None:
        """Performance indexes (as described in project docs)."""
        self.conn.executescript("""
            CREATE INDEX IF NOT EXISTS idx_domains_last_seen ON domains(last_seen);
            CREATE INDEX IF NOT EXISTS idx_domains_first_seen ON domains(first_seen);
            CREATE INDEX IF NOT EXISTS idx_cache_expires ON query_cache(expires_at);
        """)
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
        """Record a search and upsert domains."""
        timestamp = datetime.now().isoformat()
        self.conn.execute(
            """
            INSERT INTO search_history (query, category, tech, term, engine, result_count, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (query, category, tech, term, engine, len(results), timestamp),
        )
        for r in results:
            tech_json = json.dumps(r.tech)
            self.conn.execute(
                """
                INSERT INTO domains (
                    domain, tech, first_seen, last_seen, seen_count, title,
                    domain_age_days, creation_date, ssl_issuer, ssl_valid_from,
                    ssl_valid_to, relevance_score, metadata_cached_at
                )
                VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(domain) DO UPDATE SET
                    last_seen = excluded.last_seen,
                    seen_count = seen_count + 1,
                    title = COALESCE(excluded.title, title),
                    relevance_score = COALESCE(excluded.relevance_score, relevance_score)
                """,
                (
                    r.domain,
                    tech_json,
                    timestamp,
                    timestamp,
                    r.title,
                    r.domain_age_days,
                    r.creation_date,
                    r.ssl_issuer,
                    r.ssl_valid_from,
                    r.ssl_valid_to,
                    r.relevance_score,
                    timestamp,
                ),
            )
        self.conn.commit()

    def get_search_history(self, limit: int = 20) -> List[SearchHistory]:
        """Return recent searches."""
        cursor = self.conn.execute(
            "SELECT * FROM search_history ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        )
        rows = cursor.fetchall()
        return [SearchHistory.model_validate(dict(row)) for row in rows]

    def get_unique_domains(
        self, limit: int = 50, tech: Optional[str] = None
    ) -> List[StoredDomain]:
        """Return unique persisted domains (optionally filtered by tech)."""
        query = "SELECT * FROM domains ORDER BY last_seen DESC LIMIT ?"
        params: List[Any] = [limit]
        if tech:
            query = "SELECT * FROM domains WHERE tech LIKE ? ORDER BY last_seen DESC LIMIT ?"
            params = [f"%{tech}%", limit]
        cursor = self.conn.execute(query, params)
        rows = cursor.fetchall()
        return [StoredDomain.model_validate(dict(row)) for row in rows]

    def get_total_unique_domains(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> int:
        """Count unique domains respecting optional filters."""
        query = "SELECT COUNT(*) as cnt FROM domains WHERE 1=1"
        params: List[Any] = []
        if date_from:
            query += " AND first_seen >= ?"
            params.append(date_from)
        if date_to:
            query += " AND first_seen <= ?"
            params.append(date_to)
        if tech_filter:
            tech_conditions = " OR ".join("tech LIKE ?" for _ in tech_filter)
            query += f" AND ({tech_conditions})"
            params.extend([f"%{t}%" for t in tech_filter])
        cursor = self.conn.execute(query, params)
        row = cursor.fetchone()
        return row["cnt"] if row else 0

    def get_tech_distribution(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        """Return tech distribution (supports filters for analytics)."""
        query = "SELECT tech FROM domains WHERE 1=1"
        params: List[Any] = []
        if date_from:
            query += " AND first_seen >= ?"
            params.append(date_from)
        if date_to:
            query += " AND first_seen <= ?"
            params.append(date_to)
        cursor = self.conn.execute(query, params)
        distribution: Dict[str, int] = {}
        for row in cursor.fetchall():
            tech_list = json.loads(row["tech"]) if row["tech"] else []
            for t in tech_list:
                if not tech_filter or t in tech_filter:
                    distribution[t] = distribution.get(t, 0) + 1
        return distribution

    def add_scheduled_job(self, job: ScheduledJob) -> None:
        """Persist a new scheduled job."""
        alert_json = job.alert.model_dump_json() if job.alert else "{}"
        self.conn.execute(
            """
            INSERT OR REPLACE INTO scheduled_jobs
            (job_id, name, tech, term, interval_hours, alert_config, status)
            VALUES (?, ?, ?, ?, ?, ?, 'active')
            """,
            (job.job_id, job.name, job.tech, job.term, job.interval_hours, alert_json),
        )
        self.conn.commit()

    def get_scheduled_jobs(self) -> List[ScheduledJob]:
        """Return all scheduled jobs."""
        cursor = self.conn.execute("SELECT * FROM scheduled_jobs")
        jobs = []
        for row in cursor.fetchall():
            data = dict(row)
            if data.get("alert_config"):
                data["alert"] = AlertConfig.model_validate_json(data["alert_config"])
            jobs.append(ScheduledJob.model_validate(data))
        return jobs

    def delete_scheduled_job(self, job_id: str) -> None:
        """Remove a scheduled job."""
        self.conn.execute("DELETE FROM scheduled_jobs WHERE job_id = ?", (job_id,))
        self.conn.commit()

    def cache_query_result(self, cache_key: str, engine: str, results: List[str]) -> None:
        """Store per-engine query result with 24h TTL."""
        expires = (datetime.now() + timedelta(hours=24)).isoformat()
        self.conn.execute(
            "INSERT OR REPLACE INTO query_cache (cache_key, engine, results, expires_at) VALUES (?, ?, ?, ?)",
            (cache_key, engine, json.dumps(results), expires),
        )
        self.conn.commit()

    def get_cached_result(self, cache_key: str) -> Optional[List[str]]:
        """Return cached result if not expired; prunes stale entries."""
        now = datetime.now().isoformat()
        cursor = self.conn.execute(
            "SELECT results FROM query_cache WHERE cache_key = ? AND expires_at > ?",
            (cache_key, now),
        )
        row = cursor.fetchone()
        if row:
            return json.loads(row["results"])
        self.conn.execute("DELETE FROM query_cache WHERE expires_at <= ?", (now,))
        self.conn.commit()
        return None

    def close(self) -> None:
        """Close DB connection."""
        self.conn.close()
