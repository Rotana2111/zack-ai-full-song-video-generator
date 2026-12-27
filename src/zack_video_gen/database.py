"""SQLite persistence layer for projects, audio analysis caching, scenes, jobs, and logs."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Optional

from zack_video_gen.models import (
    AudioAnalysis,
    ContinuityBible,
    ExportSettings,
    JobStatus,
    ProjectRecord,
    ProjectStatus,
    SceneJob,
    VideoStyleConfig,
    utc_now_iso,
)


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS audio_cache (
    audio_hash TEXT PRIMARY KEY,
    audio_path TEXT NOT NULL,
    duration REAL NOT NULL,
    bpm REAL NOT NULL,
    analysis_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    audio_path TEXT NOT NULL,
    audio_hash TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    status TEXT NOT NULL,
    style_json TEXT NOT NULL,
    export_json TEXT NOT NULL,
    continuity_json TEXT,
    final_video_path TEXT,
    total_scenes INTEGER NOT NULL DEFAULT 0,
    completed_scenes INTEGER NOT NULL DEFAULT 0,
    failed_scenes INTEGER NOT NULL DEFAULT 0,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scene_jobs (
    job_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    scene_index INTEGER NOT NULL,
    provider_id TEXT NOT NULL,
    status TEXT NOT NULL,
    prompt TEXT NOT NULL,
    start_time REAL NOT NULL,
    end_time REAL NOT NULL,
    target_duration REAL NOT NULL,
    requested_duration REAL NOT NULL,
    section_label TEXT NOT NULL,
    energy_level REAL NOT NULL,
    camera_motion TEXT NOT NULL,
    transition_in TEXT NOT NULL,
    color_accent_hex TEXT NOT NULL,
    subtitle_text TEXT NOT NULL DEFAULT '',
    remote_job_id TEXT,
    output_clip_path TEXT,
    thumbnail_path TEXT,
    last_frame_path TEXT,
    reference_image_path TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 4,
    error_message TEXT NOT NULL DEFAULT '',
    error_category TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE CASCADE,
    UNIQUE(project_id, scene_index)
);

CREATE TABLE IF NOT EXISTS project_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    level TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_scene_jobs_project ON scene_jobs(project_id, scene_index);
CREATE INDEX IF NOT EXISTS idx_project_logs_project ON project_logs(project_id, id);
"""


class ProjectDatabase:
    """Thread-safe SQLite repository backing resumable full-song production."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    # ---------------- Audio Analysis Cache ----------------

    def get_cached_audio_analysis(self, audio_hash: str) -> Optional[AudioAnalysis]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT analysis_json FROM audio_cache WHERE audio_hash = ?",
                (audio_hash,),
            ).fetchone()
            if not row:
                return None
            return AudioAnalysis.from_dict(json.loads(row["analysis_json"]))

    def save_audio_analysis(self, analysis: AudioAnalysis) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audio_cache (audio_hash, audio_path, duration, bpm, analysis_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(audio_hash) DO UPDATE SET
                    audio_path = excluded.audio_path,
                    duration = excluded.duration,
                    bpm = excluded.bpm,
                    analysis_json = excluded.analysis_json,
                    created_at = excluded.created_at
                """,
                (
                    analysis.audio_hash,
                    analysis.audio_path,
                    analysis.duration,
                    analysis.bpm,
                    json.dumps(analysis.to_dict()),
                    utc_now_iso(),
                ),
            )

    # ---------------- Projects ----------------

    def create_project(self, project: ProjectRecord) -> ProjectRecord:
        now = utc_now_iso()
        project.created_at = project.created_at or now
        project.updated_at = now
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO projects (
                    project_id, name, audio_path, audio_hash, provider_id, status,
                    style_json, export_json, continuity_json, final_video_path,
                    total_scenes, completed_scenes, failed_scenes, error_message,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project.project_id,
                    project.name,
                    project.audio_path,
                    project.audio_hash,
                    project.provider_id,
                    project.status.value,
                    json.dumps(project.style_config.to_dict()),
                    json.dumps(project.export_settings.to_dict()),
                    json.dumps(project.continuity_bible.to_dict()) if project.continuity_bible else None,
                    project.final_video_path,
                    project.total_scenes,
                    project.completed_scenes,
                    project.failed_scenes,
                    project.error_message,
                    project.created_at,
                    project.updated_at,
                ),
            )
        return project

    def update_project(self, project: ProjectRecord) -> None:
        project.updated_at = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE projects SET
                    name = ?,
                    audio_path = ?,
                    audio_hash = ?,
                    provider_id = ?,
                    status = ?,
                    style_json = ?,
                    export_json = ?,
                    continuity_json = ?,
                    final_video_path = ?,
                    total_scenes = ?,
                    completed_scenes = ?,
                    failed_scenes = ?,
                    error_message = ?,
                    updated_at = ?
                WHERE project_id = ?
                """,
                (
                    project.name,
                    project.audio_path,
                    project.audio_hash,
                    project.provider_id,
                    project.status.value,
                    json.dumps(project.style_config.to_dict()),
                    json.dumps(project.export_settings.to_dict()),
                    json.dumps(project.continuity_bible.to_dict()) if project.continuity_bible else None,
                    project.final_video_path,
                    project.total_scenes,
                    project.completed_scenes,
                    project.failed_scenes,
                    project.error_message,
                    project.updated_at,
                    project.project_id,
                ),
            )

    def _row_to_project(self, row: sqlite3.Row) -> ProjectRecord:
        continuity = None
        if row["continuity_json"]:
            continuity = ContinuityBible.from_dict(json.loads(row["continuity_json"]))
        return ProjectRecord(
            project_id=row["project_id"],
            name=row["name"],
            audio_path=row["audio_path"],
            audio_hash=row["audio_hash"],
            provider_id=row["provider_id"],
            status=ProjectStatus(row["status"]),
            style_config=VideoStyleConfig.from_dict(json.loads(row["style_json"])),
            export_settings=ExportSettings.from_dict(json.loads(row["export_json"])),
            continuity_bible=continuity,
            final_video_path=row["final_video_path"],
            total_scenes=int(row["total_scenes"]),
            completed_scenes=int(row["completed_scenes"]),
            failed_scenes=int(row["failed_scenes"]),
            error_message=row["error_message"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_project(self, project_id: str) -> Optional[ProjectRecord]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            return self._row_to_project(row) if row else None

    def list_projects(self, limit: int = 100) -> List[ProjectRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM projects ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_project(r) for r in rows]

    def delete_project(self, project_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM projects WHERE project_id = ?", (project_id,))

    # ---------------- Scene Jobs ----------------

    def upsert_scene_jobs(self, jobs: List[SceneJob]) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            for job in jobs:
                job.updated_at = now
                conn.execute(
                    """
                    INSERT INTO scene_jobs (
                        job_id, project_id, scene_index, provider_id, status, prompt,
                        start_time, end_time, target_duration, requested_duration,
                        section_label, energy_level, camera_motion, transition_in,
                        color_accent_hex, subtitle_text, remote_job_id,
                        output_clip_path, thumbnail_path, last_frame_path,
                        reference_image_path, attempts, max_attempts,
                        error_message, error_category, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(project_id, scene_index) DO UPDATE SET
                        provider_id = excluded.provider_id,
                        status = excluded.status,
                        prompt = excluded.prompt,
                        start_time = excluded.start_time,
                        end_time = excluded.end_time,
                        target_duration = excluded.target_duration,
                        requested_duration = excluded.requested_duration,
                        section_label = excluded.section_label,
                        energy_level = excluded.energy_level,
                        camera_motion = excluded.camera_motion,
                        transition_in = excluded.transition_in,
                        color_accent_hex = excluded.color_accent_hex,
                        subtitle_text = excluded.subtitle_text,
                        remote_job_id = excluded.remote_job_id,
                        output_clip_path = excluded.output_clip_path,
                        thumbnail_path = excluded.thumbnail_path,
                        last_frame_path = excluded.last_frame_path,
                        reference_image_path = excluded.reference_image_path,
                        attempts = excluded.attempts,
                        max_attempts = excluded.max_attempts,
                        error_message = excluded.error_message,
                        error_category = excluded.error_category,
                        updated_at = excluded.updated_at
                    """,
                    (
                        job.job_id,
                        job.project_id,
                        job.scene_index,
                        job.provider_id,
                        job.status.value,
                        job.prompt,
                        job.start_time,
                        job.end_time,
                        job.target_duration,
                        job.requested_duration,
                        job.section_label,
                        job.energy_level,
                        job.camera_motion,
                        job.transition_in,
                        job.color_accent_hex,
                        job.subtitle_text,
                        job.remote_job_id,
                        job.output_clip_path,
                        job.thumbnail_path,
                        job.last_frame_path,
                        job.reference_image_path,
                        job.attempts,
                        job.max_attempts,
                        job.error_message,
                        job.error_category,
                        job.updated_at,
                    ),
                )

    def update_scene_job(self, job: SceneJob) -> None:
        self.upsert_scene_jobs([job])

    def _row_to_job(self, row: sqlite3.Row) -> SceneJob:
        return SceneJob(
            job_id=row["job_id"],
            project_id=row["project_id"],
            scene_index=int(row["scene_index"]),
            provider_id=row["provider_id"],
            status=JobStatus(row["status"]),
            prompt=row["prompt"],
            start_time=float(row["start_time"]),
            end_time=float(row["end_time"]),
            target_duration=float(row["target_duration"]),
            requested_duration=float(row["requested_duration"]),
            section_label=row["section_label"],
            energy_level=float(row["energy_level"]),
            camera_motion=row["camera_motion"],
            transition_in=row["transition_in"],
            color_accent_hex=row["color_accent_hex"],
            subtitle_text=row["subtitle_text"] or "",
            remote_job_id=row["remote_job_id"],
            output_clip_path=row["output_clip_path"],
            thumbnail_path=row["thumbnail_path"],
            last_frame_path=row["last_frame_path"],
            reference_image_path=row["reference_image_path"],
            attempts=int(row["attempts"]),
            max_attempts=int(row["max_attempts"]),
            error_message=row["error_message"] or "",
            error_category=row["error_category"] or "",
            updated_at=row["updated_at"],
        )

    def get_scene_jobs(self, project_id: str) -> List[SceneJob]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM scene_jobs WHERE project_id = ? ORDER BY scene_index ASC",
                (project_id,),
            ).fetchall()
            return [self._row_to_job(r) for r in rows]

    def reset_failed_or_incomplete_jobs(self, project_id: str) -> int:
        """Mark failed/cancelled/running/retrying jobs back to pending while preserving completed jobs."""
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE scene_jobs
                SET status = ?, error_message = '', error_category = '', updated_at = ?
                WHERE project_id = ? AND status IN (?, ?, ?, ?)
                """,
                (
                    JobStatus.PENDING.value,
                    now,
                    project_id,
                    JobStatus.FAILED.value,
                    JobStatus.CANCELLED.value,
                    JobStatus.RUNNING.value,
                    JobStatus.RETRYING.value,
                ),
            )
            return cur.rowcount

    def get_job_counts(self, project_id: str) -> Dict[str, int]:
        counts = {
            "total": 0,
            "completed": 0,
            "failed": 0,
            "pending": 0,
            "running": 0,
            "cancelled": 0,
        }
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) as cnt FROM scene_jobs WHERE project_id = ? GROUP BY status",
                (project_id,),
            ).fetchall()
            for r in rows:
                st = r["status"]
                cnt = int(r["cnt"])
                counts["total"] += cnt
                if st == JobStatus.COMPLETED.value:
                    counts["completed"] += cnt
                elif st == JobStatus.FAILED.value:
                    counts["failed"] += cnt
                elif st in (JobStatus.RUNNING.value, JobStatus.RETRYING.value, JobStatus.QUEUED.value):
                    counts["running"] += cnt
                elif st == JobStatus.CANCELLED.value:
                    counts["cancelled"] += cnt
                else:
                    counts["pending"] += cnt
        return counts

    # ---------------- Logs ----------------

    def add_log(self, project_id: str, level: str, message: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO project_logs (project_id, level, message, created_at) VALUES (?, ?, ?, ?)",
                (project_id, level.upper(), message, utc_now_iso()),
            )

    def get_logs(self, project_id: str, limit: int = 200) -> List[Dict[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT level, message, created_at FROM project_logs WHERE project_id = ? ORDER BY id DESC LIMIT ?",
                (project_id, limit),
            ).fetchall()
            return [
                {"level": r["level"], "message": r["message"], "created_at": r["created_at"]}
                for r in reversed(rows)
            ]
