import logging
import threading
from typing import List, Dict, Any, Optional, Set
from datetime import datetime, timezone, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.entities import User, Subject, Topic, StudySession, QuizAttempt
from app.ml.retention_model import RetentionModel

logger = logging.getLogger("neurolearn.auto_scheduler")
AUTO_PREFIX = "[Auto-Scheduled]"

_USER_LOCKS: Dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
_ACTIVE_USERS: Set[str] = set()
_PENDING_TRIGGERS: Dict[str, List[str]] = {}
_LAST_REPLAN_STATUS: Dict[str, Dict[str, Any]] = {}


def get_replan_status(user_id: str) -> Dict[str, Any]:
    return _LAST_REPLAN_STATUS.get(
        user_id,
        {
            "status": "idle",
            "lastUpdatedAt": None,
            "triggerReason": None,
            "generatedCount": 0,
            "error": None,
        },
    )


def trigger_background_replan(
    user_id: str,
    trigger_reason: str = "learning_event",
    workflow_id: Optional[str] = None,
    parent_execution_id: Optional[str] = None,
) -> None:
    """
    Executes adaptive replanning in a background task with per-user pending-trigger
    coalescing so concurrent events are never silently discarded and never run in parallel
    for the same user.
    """
    with _LOCKS_GUARD:
        if user_id in _ACTIVE_USERS:
            _PENDING_TRIGGERS.setdefault(user_id, []).append(trigger_reason)
            logger.info("Replan active for user %s; queued coalesced trigger: %s.", user_id, trigger_reason)
            return
        _ACTIVE_USERS.add(user_id)
        pending_reasons = [trigger_reason]

    try:
        while True:
            start_dt = datetime.now(timezone.utc)
            coalesced_count = max(0, len(pending_reasons) - 1)
            reason_summary = ", ".join(dict.fromkeys(pending_reasons))
            _LAST_REPLAN_STATUS[user_id] = {
                "status": "running",
                "lastUpdatedAt": start_dt.isoformat(),
                "triggerReason": reason_summary,
                "generatedCount": 0,
                "error": None,
            }
            db = SessionLocal()
            try:
                res = AutoSchedulerService.generate_schedule(db, user_id, horizon_days=7, refresh=True)
                end_dt = datetime.now(timezone.utc)
                duration_ms = round((end_dt - start_dt).total_seconds() * 1000, 2)
                gen_count = res.get("generatedCount", 0)
                _LAST_REPLAN_STATUS[user_id] = {
                    "status": "completed",
                    "lastUpdatedAt": end_dt.isoformat(),
                    "triggerReason": reason_summary,
                    "generatedCount": gen_count,
                    "error": None,
                }
                logger.info(
                    "replan_completed user_id=%s trigger_reason=%s start_time=%s completion_time=%s duration_ms=%.2f generated_count=%d coalesced_count=%d status=completed",
                    user_id,
                    reason_summary,
                    start_dt.isoformat(),
                    end_dt.isoformat(),
                    duration_ms,
                    gen_count,
                    coalesced_count,
                )
                from app.services.agent_monitor_service import agent_monitor_service
                agent_monitor_service.record_execution(
                    db=db,
                    user_id=user_id,
                    agent_name="AdaptiveScheduler",
                    trigger_type=reason_summary,
                    status="completed",
                    workflow_id=workflow_id,
                    parent_execution_id=parent_execution_id,
                    duration_ms=duration_ms,
                    input_summary=f"horizon_days=7, coalesced={coalesced_count}",
                    output_summary=f"generated_count={gen_count}",
                    started_at=start_dt,
                    completed_at=end_dt,
                )
            except Exception as exc:
                end_dt = datetime.now(timezone.utc)
                duration_ms = round((end_dt - start_dt).total_seconds() * 1000, 2)
                err_cat = exc.__class__.__name__
                logger.error(
                    "replan_failed user_id=%s trigger_reason=%s start_time=%s completion_time=%s duration_ms=%.2f generated_count=0 coalesced_count=%d status=failed error_category=%s",
                    user_id,
                    reason_summary,
                    start_dt.isoformat(),
                    end_dt.isoformat(),
                    duration_ms,
                    coalesced_count,
                    err_cat,
                )
                _LAST_REPLAN_STATUS[user_id] = {
                    "status": "failed",
                    "lastUpdatedAt": end_dt.isoformat(),
                    "triggerReason": reason_summary,
                    "generatedCount": 0,
                    "error": "Adaptive replanning encountered an error.",
                }
            finally:
                db.close()

            with _LOCKS_GUARD:
                queued = _PENDING_TRIGGERS.pop(user_id, [])
                if not queued:
                    _ACTIVE_USERS.discard(user_id)
                    break
                pending_reasons = queued
    except BaseException:
        with _LOCKS_GUARD:
            _PENDING_TRIGGERS.pop(user_id, None)
            _ACTIVE_USERS.discard(user_id)
        raise

DEFAULT_SCHEDULER_PREFS: Dict[str, Any] = {
    "daily_capacity_minutes": 120,
    "session_duration_minutes": 45,
    "preferred_slot": "Morning (09:00 AM - 10:30 AM)",
    "paused": False,
    "excluded_topic_ids": [],
}


def get_user_scheduler_prefs(db: Session, user_id: str) -> Dict[str, Any]:
    user = db.get(User, user_id)
    stored = (user.scheduler_preferences if user and isinstance(user.scheduler_preferences, dict) else {})
    merged = dict(DEFAULT_SCHEDULER_PREFS)
    merged.update(stored)
    return merged


def update_user_scheduler_prefs(db: Session, user_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
    current = get_user_scheduler_prefs(db, user_id)
    for k in ("daily_capacity_minutes", "session_duration_minutes", "preferred_slot", "paused", "excluded_topic_ids"):
        if k in updates and updates[k] is not None:
            current[k] = updates[k]
    user = db.get(User, user_id)
    if user:
        user.scheduler_preferences = current
        db.commit()
        db.refresh(user)
    return current


class AutoSchedulerService:
    """
    Deterministic, explainable Automatic Adaptive Study Scheduling Engine.
    Prioritizes topics by retention risk, revision urgency, mastery gap, and exam proximity,
    respects daily capacity & existing manual sessions, and prevents duplicates.
    """

    @staticmethod
    def compute_topic_priority(
        topic: Topic,
        subject: Subject,
        today_date,
    ) -> Dict[str, Any]:
        # 1. Retention risk (0-100)
        retention_risk = max(0.0, min(100.0, 100.0 - (topic.retention_score or 70.0)))

        # 2. Revision urgency (0-100)
        overdue_days = 0
        if topic.next_revision:
            rev_date = topic.next_revision.date()
            overdue_days = (today_date - rev_date).days
            if overdue_days > 0:
                revision_urgency = 100.0
            elif overdue_days == 0:
                revision_urgency = 85.0
            elif overdue_days >= -2:
                revision_urgency = 60.0
            else:
                revision_urgency = 25.0
        else:
            revision_urgency = 40.0

        # 3. Mastery gap (0-100)
        target_m = subject.target_mastery or 80.0
        mastery_gap = max(0.0, min(100.0, target_m - (topic.mastery_score or 50.0)))

        # 4. Exam proximity (0-100)
        exam_days_left = None
        if subject.exam_date:
            exam_days_left = (subject.exam_date.date() - today_date).days
            if exam_days_left <= 7:
                exam_proximity = 100.0
            elif exam_days_left <= 14:
                exam_proximity = 75.0
            elif exam_days_left <= 30:
                exam_proximity = 45.0
            else:
                exam_proximity = 15.0
        else:
            exam_proximity = 10.0

        score = round(
            0.35 * retention_risk
            + 0.25 * revision_urgency
            + 0.20 * mastery_gap
            + 0.20 * exam_proximity,
            2,
        )

        if score >= 70:
            priority = "urgent"
        elif score >= 50:
            priority = "high"
        elif score >= 30:
            priority = "medium"
        else:
            priority = "low"

        reasons = []
        if overdue_days > 0:
            reasons.append(f"revision overdue by {overdue_days}d")
        elif overdue_days == 0:
            reasons.append("revision due today")
        if (topic.retention_score or 70.0) < 70.0:
            reasons.append(f"predicted retention is {round(topic.retention_score, 1)}%")
        if mastery_gap >= 15.0:
            reasons.append(f"mastery ({round(topic.mastery_score, 1)}%) is below target ({round(target_m, 1)}%)")
        if exam_days_left is not None and 0 <= exam_days_left <= 14:
            reasons.append(f"exam in {exam_days_left}d")

        reason_text = (
            f"{AUTO_PREFIX} Prioritized because " + ", ".join(reasons) + "."
            if reasons
            else f"{AUTO_PREFIX} Scheduled for proactive spaced repetition."
        )

        return {
            "topic": topic,
            "subject": subject,
            "score": score,
            "priority": priority,
            "reason": reason_text,
        }

    @staticmethod
    def generate_schedule(
        db: Session,
        user_id: str,
        horizon_days: int = 7,
        refresh: bool = False,
    ) -> Dict[str, Any]:
        prefs = get_user_scheduler_prefs(db, user_id)
        if prefs.get("paused"):
            return {
                "generatedCount": 0,
                "paused": True,
                "message": "Automatic scheduling is currently paused.",
                "sessions": [],
            }

        now_utc = datetime.now(timezone.utc)
        today_date = now_utc.date()
        today_str = today_date.strftime("%Y-%m-%d")
        end_str = (today_date + timedelta(days=horizon_days - 1)).strftime("%Y-%m-%d")

        # If refreshing, remove only future pending auto-scheduled sessions
        if refresh:
            old_auto = list(
                db.scalars(
                    select(StudySession).where(
                        StudySession.user_id == user_id,
                        StudySession.status == "pending",
                        StudySession.date >= today_str,
                        StudySession.ai_reason.startswith(AUTO_PREFIX),
                    )
                ).all()
            )
            for s in old_auto:
                db.delete(s)
            db.flush()

        # Fetch all user subjects & non-completed, non-excluded topics
        subjects = {
            s.id: s
            for s in db.scalars(select(Subject).where(Subject.user_id == user_id)).all()
        }
        excluded: Set[str] = set(prefs.get("excluded_topic_ids") or [])
        topics = [
            t
            for t in db.scalars(
                select(Topic)
                .join(Subject, Topic.subject_id == Subject.id)
                .where(Subject.user_id == user_id, Topic.completed == False)
            ).all()
            if t.id not in excluded
        ]

        if not topics:
            db.commit()
            return {
                "generatedCount": 0,
                "paused": False,
                "message": "No active topics available for scheduling.",
                "sessions": [],
            }

        ranked = sorted(
            [
                AutoSchedulerService.compute_topic_priority(t, subjects[t.subject_id], today_date)
                for t in topics
                if t.subject_id in subjects
            ],
            key=lambda x: x["score"],
            reverse=True,
        )

        # Load existing sessions in horizon to respect capacity & prevent duplicates
        existing_sessions = list(
            db.scalars(
                select(StudySession).where(
                    StudySession.user_id == user_id,
                    StudySession.date >= today_str,
                    StudySession.date <= end_str,
                )
            ).all()
        )
        day_minutes: Dict[str, int] = {}
        existing_topic_dates: Set[tuple] = set()
        existing_pending_topics: Set[str] = set()
        for s in existing_sessions:
            if s.status != "abandoned":
                day_minutes[s.date] = day_minutes.get(s.date, 0) + (s.duration_minutes or 0)
            if s.topic_id and s.status in ("pending", "in_progress", "completed"):
                existing_topic_dates.add((s.topic_id, s.date))
            if s.topic_id and s.status in ("pending", "in_progress"):
                existing_pending_topics.add(s.topic_id)

        daily_cap = prefs.get("daily_capacity_minutes", 120)
        dur = prefs.get("session_duration_minutes", 45)
        slot = prefs.get("preferred_slot", "Morning (09:00 AM - 10:30 AM)")

        created_sessions = []
        for item in ranked:
            topic = item["topic"]
            subject = item["subject"]
            if topic.id in existing_pending_topics:
                continue
            # Find earliest day within horizon with available capacity & no duplicate
            for offset in range(horizon_days):
                d_str = (today_date + timedelta(days=offset)).strftime("%Y-%m-%d")
                if (topic.id, d_str) in existing_topic_dates:
                    continue
                if day_minutes.get(d_str, 0) + dur > daily_cap:
                    continue

                new_sess = StudySession(
                    user_id=user_id,
                    subject_id=subject.id,
                    topic_id=topic.id,
                    date=d_str,
                    time_slot=slot,
                    duration_minutes=dur,
                    status="pending",
                    priority=item["priority"],
                    retention_score=topic.retention_score,
                    is_overdue=bool(topic.next_revision and topic.next_revision.date() < today_date),
                    ai_reason=item["reason"],
                )
                db.add(new_sess)
                day_minutes[d_str] = day_minutes.get(d_str, 0) + dur
                existing_topic_dates.add((topic.id, d_str))
                created_sessions.append(new_sess)
                break

        db.commit()
        return {
            "generatedCount": len(created_sessions),
            "paused": False,
            "message": f"Scheduled {len(created_sessions)} adaptive study session(s).",
            "sessions": [
                {
                    "id": s.id,
                    "subject_id": s.subject_id,
                    "topic_id": s.topic_id,
                    "date": s.date,
                    "duration_minutes": s.duration_minutes,
                    "priority": s.priority,
                    "ai_reason": s.ai_reason,
                }
                for s in created_sessions
            ],
        }


auto_scheduler = AutoSchedulerService()
