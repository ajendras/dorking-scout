"""Persistent SQLite storage for Dork Scout.

Stores search history, unique domains with metadata, and scheduled jobs.
Supports in-memory mode for tests using db_path=":memory:" or in_memory=True.
Includes optimized queries with indexes and filter support for analytics.
"""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from .config import get_db_path
from .models import DiscoveryResult, ScheduledJob


class DiscoveryStore:
    """SQLite backed store for searches, domains and scheduled jobs."""

    def __init__(self, db_path: Optional[Union[str, Path]] = None, in_memory: bool = False):
        self.in_memory = in_memory or (isinstance(db_path, str) and db_path == ":memory:")
        if self.in_memory:
            self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            path = Path(db_path) if isinstance(db_path, str) else (db_path or get_db_path())
            path.parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._create_tables()

    def _create_tables(self):
        """Create tables and indexes if not exist."""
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
                tech TEXT,
                first_seen TEXT,
                last_seen TEXT DEFAULT CURRENT_TIMESTAMP,
                seen_count INTEGER DEFAULT 1,
                title TEXT,
                domain_age_days INTEGER,
                ssl_issuer TEXT,
                relevance_score INTEGER DEFAULT 50
            );
            CREATE TABLE IF NOT EXISTS scheduled_jobs (
                id TEXT PRIMARY KEY,
                name TEXT,
                tech TEXT,
                term TEXT,
                interval_hours INTEGER,
                alert_type TEXT,
                alert_target TEXT,
                last_run TEXT,
                last_alerted TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_domains_domain ON domains(domain);
            CREATE INDEX IF NOT EXISTS idx_domains_last_seen ON domains(last_seen);
            CREATE INDEX IF NOT EXISTS idx_domains_first_seen ON domains(first_seen);
            CREATE INDEX IF NOT EXISTS idx_searches_ts ON searches(timestamp);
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
        """Record a search and upsert the discovered domains."""
        ts = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            """
            INSERT INTO searches
            (query, category, tech, term, engine, result_count, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (query, category, tech, term, engine, len(results), ts),
        )
        for result in results:
            self._upsert_domain(result, ts)
        self.conn.commit()

    def _upsert_domain(self, result: DiscoveryResult, ts: str):
        tech_json = (
            json.dumps(result.tech)
            if isinstance(result.tech, (list, tuple))
            else str(result.tech)
        )
        age = getattr(result, "domain_age_days", None)
        title = getattr(result, "title", None)
        issuer = getattr(result, "ssl_issuer", None)
        score = getattr(result, "relevance_score", 50)
        self.conn.execute(
            """
            INSERT INTO domains (domain, tech, first_seen, last_seen, seen_count, title, domain_age_days, ssl_issuer, relevance_score)
            VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?)
            ON CONFLICT(domain) DO UPDATE SET
                last_seen = excluded.last_seen,
                seen_count = domains.seen_count + 1,
                tech = excluded.tech,
                title = excluded.title,
                domain_age_days = excluded.domain_age_days,
                ssl_issuer = excluded.ssl_issuer,
                relevance_score = excluded.relevance_score
            """,
            (result.domain, tech_json, ts, ts, title, age, issuer, score),
        )

    def get_search_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        cursor = self.conn.execute(
            "SELECT * FROM searches ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        )
        return [dict(row) for row in cursor.fetchall()]

    def get_total_unique_domains(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> int:
        query = "SELECT COUNT(*) FROM domains WHERE 1=1"
        params: List[Any] = []
        if date_from:
            query += " AND first_seen >= ?"
            params.append(date_from)
        if date_to:
            query += " AND first_seen <= ?"
            params.append(date_to)
        if tech_filter and len(tech_filter) > 0:
            or_clauses = " OR ".join(["tech LIKE ?" for _ in tech_filter])
            query += f" AND ({or_clauses})"
            params.extend([f"%{t}%" for t in tech_filter])
        cursor = self.conn.execute(query, params)
        row = cursor.fetchone()
        return row[0] if row else 0

    def get_tech_distribution(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        query = "SELECT tech FROM domains WHERE 1=1"
        params: List[Any] = []
        if date_from:
            query += " AND first_seen >= ?"
            params.append(date_from)
        if date_to:
            query += " AND first_seen <= ?"
            params.append(date_to)
        if tech_filter and len(tech_filter) > 0:
            or_clauses = " OR ".join(["tech LIKE ?" for _ in tech_filter])
            query += f" AND ({or_clauses})"
            params.extend([f"%{t}%" for t in tech_filter])
        cursor = self.conn.execute(query, params)
        distribution: Dict[str, int] = {}
        for row in cursor.fetchall():
            tech_field = row[0]
            try:
                techs = (
                    json.loads(tech_field)
                    if isinstance(tech_field, str) and tech_field.startswith("[")
                    else [tech_field]
                )
                for t in techs if isinstance(techs, list) else [techs]:
                    if t:
                        distribution[str(t)] = distribution.get(str(t), 0) + 1
            except (json.JSONDecodeError, TypeError, ValueError):
                if tech_field:
                    t = str(tech_field)
                    distribution[t] = distribution.get(t, 0) + 1
        return distribution

    def get_unique_domains(
        self, limit: int = 50, tech: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        query = "SELECT domain, tech, first_seen, last_seen, seen_count, relevance_score FROM domains"
        params: List[Any] = []
        if tech:
            query += " WHERE tech LIKE ?"
            params.append(f"%{tech}%")
        query += " ORDER BY last_seen DESC LIMIT ?"
        params.append(limit)
        cursor = self.conn.execute(query, params)
        return [dict(r) for r in cursor.fetchall()]

    def add_job(self, job: ScheduledJob) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO scheduled_jobs
            (id, name, tech, term, interval_hours, alert_type, alert_target, last_run, last_alerted)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job.id,
                job.name,
                job.tech,
                job.term,
                job.interval_hours,
                job.alert.alert_type if hasattr(job, "alert") and job.alert else "webhook",
                job.alert.target if hasattr(job, "alert") and job.alert else "",
                job.last_run,
                job.last_alerted,
            ),
        )
        self.conn.commit()

    def get_jobs(self) -> List[Dict[str, Any]]:
        cursor = self.conn.execute("SELECT * FROM scheduled_jobs")
        return [dict(row) for row in cursor.fetchall()]

    def close(self) -> None:
        if hasattr(self, "conn") and self.conn:
            self.conn.close()
