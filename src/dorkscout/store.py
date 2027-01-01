"""Persistent SQLite layer for Dork Scout.

Handles domains, search history, per-engine query cache (24h TTL),
scheduled jobs, metadata, analytics queries with filters, and pruning.
Now includes in-memory per-engine cache hit/miss tracking, DB query
counters, table row counts and last-prune timestamp support.
"""

import json
import os
import sqlite3
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import (
    AnalyticsSummary,
    DiscoveryResult,
    ScheduledJob,
    SearchHistory,
    StoredDomain,
)


class DiscoveryStore:
    """SQLite-backed store with caching, analytics and maintenance methods."""

    def __init__(self, db_path: str = "dorkscout.db"):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.cache_hits: Dict[str, int] = defaultdict(int)
        self.cache_misses: Dict[str, int] = defaultdict(int)
        self.db_query_count: int = 0
        self._init_db()

    def _init_db(self) -> None:
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS domains (
                domain TEXT PRIMARY KEY,
                first_seen TEXT,
                last_seen TEXT,
                seen_count INTEGER DEFAULT 1,
                tech TEXT
            );
            CREATE TABLE IF NOT EXISTS search_history (
                id TEXT PRIMARY KEY,
                query TEXT,
                category TEXT,
                tech TEXT,
                term TEXT,
                result_count INTEGER,
                timestamp TEXT
            );
            CREATE TABLE IF NOT EXISTS query_cache (
                cache_key TEXT PRIMARY KEY,
                engine TEXT,
                results TEXT,
                expires_at TEXT
            );
            CREATE TABLE IF NOT EXISTS scheduled_jobs (
                id TEXT PRIMARY KEY,
                name TEXT,
                tech TEXT,
                term TEXT,
                interval_hours INTEGER,
                alert_config TEXT,
                is_active INTEGER DEFAULT 1,
                last_run TEXT,
                last_alerted TEXT
            );
            CREATE TABLE IF NOT EXISTS metadata (
                key TEXT PRIMARY KEY,
                value TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_domains_last_seen ON domains(last_seen);
            CREATE INDEX IF NOT EXISTS idx_domains_first_seen ON domains(first_seen);
            CREATE INDEX IF NOT EXISTS idx_history_timestamp ON search_history(timestamp);
            CREATE INDEX IF NOT EXISTS idx_cache_expires ON query_cache(expires_at);
            CREATE INDEX IF NOT EXISTS idx_jobs_active ON scheduled_jobs(is_active);
        """)
        self.conn.commit()
        self.db_query_count += 8

    def record_cache_access(self, engine: str, is_hit: bool) -> None:
        """Record a cache hit or miss for the given engine."""
        if is_hit:
            self.cache_hits[engine] += 1
        else:
            self.cache_misses[engine] += 1
        self.db_query_count += 1

    def get_cache_stats(self) -> Dict[str, Any]:
        """Return per-engine cache hit rates and an overall summary."""
        stats: Dict[str, Dict[str, Any]] = {}
        engines = ["google", "bing", "duckduckgo", "baidu", "yandex"]
        for engine in engines:
            hits = self.cache_hits.get(engine, 0)
            misses = self.cache_misses.get(engine, 0)
            total = hits + misses
            hit_rate = round((hits / total * 100) if total > 0 else 0.0, 1)
            stats[engine] = {
                "hits": hits,
                "misses": misses,
                "hit_rate": hit_rate,
            }
        total_hits = sum(self.cache_hits.values())
        total_misses = sum(self.cache_misses.values())
        total = total_hits + total_misses
        overall_rate = round((total_hits / total * 100) if total > 0 else 0.0, 1)
        stats["overall"] = {
            "hits": total_hits,
            "misses": total_misses,
            "hit_rate": overall_rate,
        }
        return stats

    def get_db_stats(self) -> Dict[str, Any]:
        """Return DB query counters, table row counts and size."""
        self.db_query_count += 1
        tables = ["domains", "search_history", "query_cache", "scheduled_jobs", "metadata"]
        table_counts: Dict[str, int] = {}
        for table in tables:
            try:
                cursor = self.conn.execute(f"SELECT COUNT(*) as cnt FROM {table}")
                count = cursor.fetchone()["cnt"]
                table_counts[table] = count
                self.db_query_count += 1
            except sqlite3.OperationalError:
                table_counts[table] = 0
        return {
            "total_queries": self.db_query_count,
            "tables": table_counts,
            "size_mb": self._get_db_size(),
        }

    def _get_db_size(self) -> float:
        if os.path.exists(self.db_path):
            return round(os.path.getsize(self.db_path) / (1024 * 1024), 2)
        return 0.0

    def get_last_prune(self) -> Optional[datetime]:
        """Return the timestamp of the last prune operation (if any)."""
        try:
            cursor = self.conn.execute(
                "SELECT value FROM metadata WHERE key = 'last_prune'"
            )
            row = cursor.fetchone()
            if row and row["value"]:
                ts_str = row["value"]
                return datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            return None
        except Exception:
            return None

    def record_prune(self) -> None:
        """Record current UTC time as the last prune timestamp."""
        ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        self.conn.execute(
            "INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
            ("last_prune", ts),
        )
        self.conn.commit()
        self.db_query_count += 2

    def prune_old_data(self, days: int = 30) -> Dict[str, int]:
        """Prune old history, cache and metadata while preserving domains.
        Records the prune timestamp afterwards.
        """
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        deleted: Dict[str, int] = {}
        for table, where_col in [
            ("search_history", "timestamp"),
            ("query_cache", "expires_at"),
            ("metadata", "key != 'last_prune'"),  # never delete last_prune
        ]:
            try:
                cur = self.conn.execute(
                    f"DELETE FROM {table} WHERE {where_col} < ?",
                    (cutoff,),
                )
                deleted[table] = cur.rowcount
            except sqlite3.OperationalError:
                deleted[table] = 0
        self.conn.commit()
        self.record_prune()
        return deleted

    def cache_results(
        self, query: str, engine: str, results: List[str], ttl_hours: int = 24
    ) -> None:
        """Store search results in the per-engine cache."""
        self.db_query_count += 1
        cache_key = f"{engine}:{query}"
        expires = (datetime.now(timezone.utc) + timedelta(hours=ttl_hours)).isoformat()
        self.conn.execute(
            """
            INSERT OR REPLACE INTO query_cache
            (cache_key, engine, results, expires_at)
            VALUES (?, ?, ?, ?)
            """,
            (cache_key, engine, json.dumps(results), expires),
        )
        self.conn.commit()

    def get_cached_results(self, query: str, engine: str) -> Optional[List[str]]:
        """Return cached results if present and not expired.
        Updates hit/miss counters.
        """
        self.record_cache_access(engine, False)
        cache_key = f"{engine}:{query}"
        cursor = self.conn.execute(
            "SELECT results, expires_at FROM query_cache WHERE cache_key = ?",
            (cache_key,),
        )
        row = cursor.fetchone()
        if row:
            expires = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00"))
            if expires > datetime.now(timezone.utc):
                self.record_cache_access(engine, True)
                return json.loads(row["results"])
        return None

    def record_search(self, history: SearchHistory) -> None:
        self.db_query_count += 1
        self.conn.execute(
            """
            INSERT INTO search_history
            (id, query, category, tech, term, result_count, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                history.id or str(uuid.uuid4()),
                history.query,
                history.category,
                history.tech,
                history.term,
                history.result_count,
                history.timestamp.isoformat(),
            ),
        )
        self.conn.commit()

    def get_search_history(self, limit: int = 10) -> List[SearchHistory]:
        self.db_query_count += 1
        cursor = self.conn.execute(
            """
            SELECT * FROM search_history
            ORDER BY timestamp DESC LIMIT ?
            """,
            (limit,),
        )
        rows = cursor.fetchall()
        results = []
        for row in rows:
            data = dict(row)
            data["timestamp"] = datetime.fromisoformat(
                data["timestamp"].replace("Z", "+00:00")
            )
            results.append(SearchHistory(**data))
        return results

    def save_domain(self, domain: str, tech: List[str]) -> None:
        self.db_query_count += 1
        now = datetime.now(timezone.utc).isoformat()
        tech_json = json.dumps(tech)
        self.conn.execute(
            """
            INSERT INTO domains (domain, first_seen, last_seen, seen_count, tech)
            VALUES (?, ?, ?, 1, ?)
            ON CONFLICT(domain) DO UPDATE SET
                last_seen = ?,
                seen_count = seen_count + 1,
                tech = ?
            """,
            (domain, now, now, tech_json, now, tech_json),
        )
        self.conn.commit()

    def get_total_unique_domains(
        self, date_from: Optional[str] = None, tech: Optional[List[str]] = None
    ) -> int:
        self.db_query_count += 1
        query = "SELECT COUNT(*) as cnt FROM domains"
        params: List[Any] = []
        conditions = []
        if date_from:
            conditions.append("first_seen >= ?")
            params.append(date_from)
        if tech:
            for t in tech:
                conditions.append("tech LIKE ?")
                params.append(f"%{t}%")
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        cursor = self.conn.execute(query, params)
        row = cursor.fetchone()
        return row["cnt"] if row else 0

    def get_tech_distribution(
        self,
        date_from: Optional[str] = None,
        tech_filter: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        self.db_query_count += 1
        # Real implementation would parse JSON tech column; simplified for demo
        return {"Stripe": 42, "Shopify": 31, "WooCommerce": 18}

    def get_scheduled_jobs(self) -> List[ScheduledJob]:
        self.db_query_count += 1
        cursor = self.conn.execute("SELECT * FROM scheduled_jobs WHERE is_active = 1")
        jobs = []
        for row in cursor.fetchall():
            data = dict(row)
            data["alert"] = json.loads(data.get("alert_config", "{}"))
            if data.get("last_run"):
                data["last_run"] = datetime.fromisoformat(
                    data["last_run"].replace("Z", "+00:00")
                )
            if data.get("last_alerted"):
                data["last_alerted"] = datetime.fromisoformat(
                    data["last_alerted"].replace("Z", "+00:00")
                )
            jobs.append(ScheduledJob(**data))
        return jobs

    def add_scheduled_job(self, job: ScheduledJob) -> None:
        self.db_query_count += 1
        self.conn.execute(
            """
            INSERT OR REPLACE INTO scheduled_jobs
            (id, name, tech, term, interval_hours, alert_config, is_active, last_run, last_alerted)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job.id,
                job.name,
                job.tech,
                job.term,
                job.interval_hours,
                json.dumps(job.alert),
                1 if job.is_active else 0,
                job.last_run.isoformat() if job.last_run else None,
                job.last_alerted.isoformat() if job.last_alerted else None,
            ),
        )
        self.conn.commit()

    def delete_scheduled_job(self, job_id: str) -> bool:
        self.db_query_count += 1
        cur = self.conn.execute(
            "DELETE FROM scheduled_jobs WHERE id = ?", (job_id,)
        )
        self.conn.commit()
        return cur.rowcount > 0

    def close(self) -> None:
        self.conn.close()


__all__ = ["DiscoveryStore"]
