"""Persistent SQLite store for Dork Scout.

Handles search history, unique domains with tech and metadata, scheduled jobs,
and the per-engine query cache with TTL.
"""

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import get_db_path
from .models import AlertConfig, DiscoveryResult, ScheduledJob


class DiscoveryStore:
    """SQLite backed storage."""

    def __init__(self, db_path: Optional[Path] = None):
        if db_path is None:
            self.db_path = get_db_path()
        else:
            self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_tables()
        self.cache_hits: int = 0
        self.cache_misses: int = 0

    def _init_tables(self):
        self.conn.executescript("""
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
            CREATE TABLE IF NOT EXISTS domains (
                domain TEXT PRIMARY KEY,
                tech TEXT,
                first_seen TEXT,
                last_seen TEXT,
                seen_count INTEGER DEFAULT 1,
                metadata TEXT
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
                expires TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_history_ts ON search_history(timestamp);
            CREATE INDEX IF NOT EXISTS idx_domains_first ON domains(first_seen);
            CREATE INDEX IF NOT EXISTS idx_domains_last ON domains(last_seen);
            CREATE INDEX IF NOT EXISTS idx_cache_exp ON query_cache(expires);
        """)
        self.conn.commit()

    def get_db_size(self) -> int:
        """Return DB file size in bytes for the health endpoint."""
        try:
            return self.db_path.stat().st_size
        except OSError:
            return 0

    def get_cache_stats(self) -> Dict[str, int]:
        """Return cache hits, misses and live entry count."""
        now = datetime.now(timezone.utc).isoformat()
        cur = self.conn.execute(
            "SELECT COUNT(*) as n FROM query_cache WHERE expires > ?",
            (now,),
        )
        row = cur.fetchone()
        current = row["n"] if row else 0
        return {
            "hits": self.cache_hits,
            "misses": self.cache_misses,
            "current_entries": current,
        }

    def get_cached_results(self, query: str, engine: str) -> Optional[List[str]]:
        key = f"{engine}:{query}"
        now = datetime.now(timezone.utc).isoformat()
        row = self.conn.execute(
            "SELECT results FROM query_cache WHERE cache_key=? AND expires > ?",
            (key, now),
        ).fetchone()
        if row:
            self.cache_hits += 1
            return json.loads(row["results"])
        self.cache_misses += 1
        return None

    def cache_results(self, query: str, engine: str, results: List[str], ttl_hours: int = 24) -> None:
        key = f"{engine}:{query}"
        expires = (datetime.now(timezone.utc) + timedelta(hours=ttl_hours)).isoformat()
        self.conn.execute(
            "INSERT OR REPLACE INTO query_cache(cache_key, engine, results, expires) VALUES (?, ?, ?, ?)",
            (key, engine, json.dumps(results), expires),
        )
        self.conn.commit()

    def prune_cache(self) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute("DELETE FROM query_cache WHERE expires < ?", (now,))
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
        timestamp = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            "INSERT INTO search_history (query, category, tech, term, engine, result_count, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (query, category, tech, term, engine, len(results), timestamp),
        )
        for res in results:
            tech_json = json.dumps(res.tech)
            meta = {
                "title": getattr(res, "title", None),
                "relevance_score": getattr(res, "relevance_score", 50.0),
                "domain_age_days": getattr(res, "domain_age_days", None),
            }
            meta_json = json.dumps(meta)
            self.conn.execute(
                """
                INSERT INTO domains (domain, tech, first_seen, last_seen, seen_count, metadata)
                VALUES (?, ?, ?, ?, 1, ?)
                ON CONFLICT(domain) DO UPDATE SET
                    last_seen = excluded.last_seen,
                    seen_count = domains.seen_count + 1,
                    tech = excluded.tech,
                    metadata = excluded.metadata
                """,
                (res.domain, tech_json, timestamp, timestamp, meta_json),
            )
        self.conn.commit()
        if len(results) > 5:
            self.prune_cache()

    def get_search_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        cur = self.conn.execute(
            "SELECT * FROM search_history ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in cur.fetchall()]

    def get_total_unique_domains(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> int:
        sql = "SELECT COUNT(DISTINCT domain) as cnt FROM domains"
        params = []
        conds = []
        if date_from:
            conds.append("first_seen >= ?")
            params.append(date_from)
        if date_to:
            conds.append("first_seen <= ?")
            params.append(date_to)
        if tech_filter:
            tech_conds = " OR ".join(["tech LIKE ?" for _ in tech_filter])
            conds.append(f"({tech_conds})")
            for t in tech_filter:
                params.append(f"%{t}%")
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        row = self.conn.execute(sql, params).fetchone()
        return row["cnt"] if row else 0

    def get_tech_distribution(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        sql = "SELECT tech FROM domains"
        params: List[str] = []
        conds = []
        if date_from:
            conds.append("first_seen >= ?")
            params.append(date_from)
        if date_to:
            conds.append("first_seen <= ?")
            params.append(date_to)
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        rows = self.conn.execute(sql, params).fetchall()
        dist: Dict[str, int] = {}
        for row in rows:
            try:
                tlist = json.loads(row["tech"] or "[]")
                for t in tlist:
                    if not tech_filter or t.lower() in [tf.lower() for tf in tech_filter]:
                        dist[t] = dist.get(t, 0) + 1
            except (json.JSONDecodeError, TypeError, KeyError):
                pass
        return dist

    def get_unique_domains(
        self, limit: int = 50, tech: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM domains"
        params = []
        if tech:
            sql += " WHERE tech LIKE ?"
            params.append(f"%{tech}%")
        sql += " ORDER BY last_seen DESC LIMIT ?"
        params.append(limit)
        rows = self.conn.execute(sql, params).fetchall()
        out = []
        for r in rows:
            try:
                tlist = json.loads(r["tech"] or "[]")
            except Exception:
                tlist = []
            out.append(
                {
                    "domain": r["domain"],
                    "tech": tlist,
                    "first_seen": r["first_seen"],
                    "seen_count": r["seen_count"],
                }
            )
        return out

    def get_scheduled_jobs(self) -> List[ScheduledJob]:
        rows = self.conn.execute("SELECT * FROM scheduled_jobs").fetchall()
        jobs = []
        for r in rows:
            try:
                alert_dict = json.loads(r["alert_config"])
                alert = AlertConfig.model_validate(alert_dict)
                job = ScheduledJob.model_validate(
                    {
                        "job_id": r["job_id"],
                        "name": r["name"],
                        "tech": r["tech"],
                        "term": r["term"],
                        "interval_hours": r["interval_hours"],
                        "alert": alert,
                        "last_run": r["last_run"],
                        "last_alerted": r["last_alerted"],
                    }
                )
                jobs.append(job)
            except Exception:
                continue
        return jobs

    def add_scheduled_job(self, job: ScheduledJob) -> None:
        alert_json = json.dumps(job.alert.model_dump(mode="json"))
        self.conn.execute(
            """
            INSERT OR REPLACE INTO scheduled_jobs 
            (job_id, name, tech, term, interval_hours, alert_config, last_run, last_alerted)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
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

    def delete_scheduled_job(self, job_id: str) -> None:
        self.conn.execute(
            "DELETE FROM scheduled_jobs WHERE job_id = ?", (job_id,)
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
