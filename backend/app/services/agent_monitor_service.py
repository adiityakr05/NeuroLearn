import uuid
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.models.entities import AgentExecution

logger = logging.getLogger("neurolearn.agent_monitor")

REGISTERED_AGENTS = [
    {"id": "StudentActivity", "label": "Student Activity", "role": "Event Source"},
    {"id": "AIOrchestrator", "label": "AIOrchestrator", "role": "Central Coordinator"},
    {"id": "CriticAgent", "label": "CriticAgent", "role": "Quiz Diagnosis"},
    {"id": "PerformanceAgent", "label": "PerformanceAgent", "role": "Pacing & Priority"},
    {"id": "LearningAgent", "label": "LearningAgent", "role": "Decay Calibration"},
    {"id": "ProblemGenerator", "label": "ProblemGenerator", "role": "Diagnostic Probes"},
    {"id": "RetentionModel", "label": "RetentionModel", "role": "Ebbinghaus Decay"},
    {"id": "AdaptiveScheduler", "label": "AdaptiveScheduler", "role": "Session Planner"},
]


class AgentMonitorService:
    @staticmethod
    def record_execution(
        db: Session,
        user_id: str,
        agent_name: str,
        trigger_type: str,
        status: str = "completed",
        duration_ms: Optional[float] = None,
        input_summary: Optional[str] = None,
        output_summary: Optional[str] = None,
        error_category: Optional[str] = None,
        workflow_id: Optional[str] = None,
        parent_execution_id: Optional[str] = None,
        started_at: Optional[datetime] = None,
        completed_at: Optional[datetime] = None,
    ) -> Optional[str]:
        try:
            now_utc = datetime.now(timezone.utc)
            rec = AgentExecution(
                id=str(uuid.uuid4()),
                workflow_id=workflow_id or str(uuid.uuid4()),
                user_id=user_id,
                agent_name=agent_name,
                trigger_type=trigger_type,
                status=status,
                started_at=started_at or now_utc,
                completed_at=completed_at or (now_utc if status in ("completed", "failed", "skipped") else None),
                duration_ms=round(duration_ms, 2) if duration_ms is not None else None,
                input_summary=input_summary[:500] if input_summary else None,
                output_summary=output_summary[:500] if output_summary else None,
                error_category=error_category[:100] if error_category else None,
                parent_execution_id=parent_execution_id,
            )
            db.add(rec)
            db.commit()
            return rec.id
        except Exception as exc:
            logger.warning("Failed to record agent execution (%s): %s", agent_name, exc.__class__.__name__)
            try:
                db.rollback()
            except Exception:
                pass
            return None

    @staticmethod
    def _format_exec(e: AgentExecution) -> Dict[str, Any]:
        return {
            "id": e.id,
            "workflow_id": e.workflow_id,
            "agent_name": e.agent_name,
            "trigger_type": e.trigger_type,
            "status": e.status,
            "started_at": e.started_at.isoformat() if e.started_at else None,
            "completed_at": e.completed_at.isoformat() if e.completed_at else None,
            "duration_ms": e.duration_ms,
            "input_summary": e.input_summary,
            "output_summary": e.output_summary,
            "error_category": e.error_category,
            "parent_execution_id": e.parent_execution_id,
        }

    @staticmethod
    def get_overview(db: Session, user_id: str) -> Dict[str, Any]:
        execs = list(
            db.scalars(
                select(AgentExecution)
                .where(AgentExecution.user_id == user_id)
                .order_by(AgentExecution.started_at.desc())
            ).all()
        )
        total = len(execs)
        completed = sum(1 for e in execs if e.status == "completed")
        failed = sum(1 for e in execs if e.status == "failed")
        running = sum(1 for e in execs if e.status == "running")
        durations = [e.duration_ms for e in execs if e.duration_ms is not None]
        avg_dur = round(sum(durations) / len(durations), 2) if durations else 0.0
        active_agents = len({e.agent_name for e in execs})
        health_pct = round((completed / total) * 100.0, 1) if total > 0 else None

        return {
            "systemHealth": health_pct,
            "registeredAgentsCount": len(REGISTERED_AGENTS),
            "activeAgentsCount": active_agents,
            "totalExecutions": total,
            "successfulExecutions": completed,
            "failedExecutions": failed,
            "runningWorkflows": running,
            "averageDurationMs": avg_dur,
            "lastExecutionAt": execs[0].started_at.isoformat() if execs else None,
        }

    @staticmethod
    def get_network(db: Session, user_id: str) -> Dict[str, Any]:
        execs = list(
            db.scalars(
                select(AgentExecution)
                .where(AgentExecution.user_id == user_id)
                .order_by(AgentExecution.started_at.desc())
            ).all()
        )
        by_agent: Dict[str, List[AgentExecution]] = {}
        for e in execs:
            by_agent.setdefault(e.agent_name, []).append(e)

        nodes = []
        for reg in REGISTERED_AGENTS:
            items = by_agent.get(reg["id"], [])
            latest = items[0] if items else None
            nodes.append({
                "id": reg["id"],
                "name": reg["label"],
                "role": reg["role"],
                "status": latest.status if latest else "idle",
                "executionCount": len(items),
                "failedCount": sum(1 for i in items if i.status == "failed"),
                "lastExecutedAt": latest.started_at.isoformat() if latest else None,
            })

        edges = [
            {"from": "StudentActivity", "to": "CriticAgent", "active": "CriticAgent" in by_agent},
            {"from": "StudentActivity", "to": "ProblemGenerator", "active": "ProblemGenerator" in by_agent},
            {"from": "StudentActivity", "to": "AdaptiveScheduler", "active": "AdaptiveScheduler" in by_agent},
            {"from": "AIOrchestrator", "to": "PerformanceAgent", "active": "PerformanceAgent" in by_agent},
            {"from": "AIOrchestrator", "to": "CriticAgent", "active": "CriticAgent" in by_agent},
            {"from": "AIOrchestrator", "to": "LearningAgent", "active": "LearningAgent" in by_agent},
            {"from": "AIOrchestrator", "to": "RetentionModel", "active": "RetentionModel" in by_agent},
        ]
        return {"nodes": nodes, "edges": edges}

    @staticmethod
    def get_executions(
        db: Session,
        user_id: str,
        status_filter: Optional[str] = None,
        agent_name: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        q = select(AgentExecution).where(AgentExecution.user_id == user_id)
        if status_filter:
            q = q.where(AgentExecution.status == status_filter)
        if agent_name:
            q = q.where(AgentExecution.agent_name == agent_name)
        q = q.order_by(AgentExecution.started_at.desc()).limit(limit)
        return [AgentMonitorService._format_exec(e) for e in db.scalars(q).all()]

    @staticmethod
    def get_execution_by_id(db: Session, user_id: str, execution_id: str) -> Optional[Dict[str, Any]]:
        e = db.scalar(
            select(AgentExecution).where(
                AgentExecution.id == execution_id,
                AgentExecution.user_id == user_id,
            )
        )
        return AgentMonitorService._format_exec(e) if e else None

    @staticmethod
    def get_incidents(db: Session, user_id: str) -> List[Dict[str, Any]]:
        q = (
            select(AgentExecution)
            .where(AgentExecution.user_id == user_id, AgentExecution.status == "failed")
            .order_by(AgentExecution.started_at.desc())
            .limit(50)
        )
        return [AgentMonitorService._format_exec(e) for e in db.scalars(q).all()]

    @staticmethod
    def get_insights(db: Session, user_id: str) -> Dict[str, Any]:
        execs = list(
            db.scalars(
                select(AgentExecution)
                .where(AgentExecution.user_id == user_id)
                .order_by(AgentExecution.started_at.desc())
            ).all()
        )
        total = len(execs)
        completed = sum(1 for e in execs if e.status == "completed")
        failed = sum(1 for e in execs if e.status == "failed")
        durations = [e.duration_ms for e in execs if e.duration_ms is not None]

        dist: Dict[str, int] = {}
        for e in execs:
            dist[e.agent_name] = dist.get(e.agent_name, 0) + 1

        most_frequent = max(dist.items(), key=lambda x: x[1])[0] if dist else None

        return {
            "totalExecutions": total,
            "successRate": round((completed / total) * 100.0, 1) if total > 0 else 0.0,
            "failureRate": round((failed / total) * 100.0, 1) if total > 0 else 0.0,
            "averageDurationMs": round(sum(durations) / len(durations), 2) if durations else 0.0,
            "mostFrequentAgent": most_frequent,
            "distribution": [{"agent": k, "count": v} for k, v in dist.items()],
        }


agent_monitor_service = AgentMonitorService()
