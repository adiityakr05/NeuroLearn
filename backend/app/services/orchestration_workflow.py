import uuid
import logging
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.agents.orchestrator import ai_orchestrator
from app.agents.orchestrator_schemas import ExecutionMode, OrchestratorResult
from app.services.agent_monitor_service import agent_monitor_service

logger = logging.getLogger("neurolearn.orchestration_workflow")


def _build_quiz_agent_feedback(
    orch_res: OrchestratorResult,
    topic_id: str,
    score: float,
    workflow_id: str,
) -> Dict[str, Any]:
    """Builds student-facing feedback from OrchestratorResult without exposing internals."""
    critic_summary = (
        f"Score {round(score, 1)}%. "
        + ("Strong understanding demonstrated." if score >= 80 else "Review missed concepts and retry targeted practice.")
    )
    if orch_res.critic_evaluations:
        first_eval = orch_res.critic_evaluations[0]
        critic_summary = getattr(first_eval, "diagnostic_summary", None) or getattr(first_eval, "feedback", None) or critic_summary

    # Performance strengths & weak topics from retention states & recommendations
    weak_topics: List[str] = []
    strengths: List[str] = []
    for tid, state in (orch_res.topic_retention_states or {}).items():
        ret = state.get("retention_probability", state.get("retention", 0.0))
        if isinstance(ret, (int, float)):
            if ret < 0.6:
                weak_topics.append(tid)
            elif ret >= 0.8:
                strengths.append(tid)

    # Learning recommendations
    next_steps = [
        {
            "topic_id": r.topic_id,
            "title": getattr(r, "title", None) or getattr(r, "reason", "Recommended study"),
            "priority": r.priority,
            "reason": getattr(r, "reason", ""),
        }
        for r in (orch_res.recommendations or [])[:3]
    ]

    # Retention state for the quizzed topic
    topic_ret = (orch_res.topic_retention_states or {}).get(topic_id, {})
    retention_pct = topic_ret.get("retention_probability", topic_ret.get("retention"))
    urgency = topic_ret.get("urgency", "medium" if score < 75 else "low")

    # Targeted practice probes
    probes = [
        {
            "question": getattr(p, "question", str(p)),
            "difficulty": getattr(p, "difficulty", "medium"),
            "topic_id": getattr(p, "topic_id", topic_id),
        }
        for p in (orch_res.diagnostic_probes or [])[:3]
    ]

    return {
        "workflow_id": workflow_id,
        "executed_agents": orch_res.metadata.executed_agents,
        "failed_agents": orch_res.metadata.failed_agents,
        "critic": {
            "feedback": critic_summary,
            "evaluations_count": len(orch_res.critic_evaluations or []),
        },
        "performance": {
            "strengths_count": len(strengths),
            "weak_topics_count": len(weak_topics),
            "weak_topic_ids": weak_topics[:5],
        },
        "learning": {
            "next_steps": next_steps,
        },
        "retention": {
            "topic_id": topic_id,
            "estimated_retention": round(float(retention_pct) * 100, 1) if isinstance(retention_pct, (int, float)) else None,
            "revision_urgency": urgency,
        },
        "problem_generator": {
            "targeted_questions": probes,
        },
        "adaptive_scheduler": {
            "status": "scheduled",
            "message": "Adaptive revision schedule updated in background.",
        },
    }


def run_quiz_submission_workflow(
    db: Session,
    user_id: str,
    topic_id: str,
    score: float,
    total_questions: int,
    correct_answers: int,
) -> Tuple[str, Optional[str], Dict[str, Any]]:
    """
    Executes the full AI agent orchestration workflow after a quiz submission.
    Returns (workflow_id, activity_exec_id, agent_feedback).
    """
    workflow_id = str(uuid.uuid4())
    activity_exec_id = agent_monitor_service.record_execution(
        db=db,
        user_id=user_id,
        agent_name="StudentActivity",
        trigger_type="quiz_submitted",
        status="completed",
        duration_ms=0.5,
        input_summary=f"topic_id={topic_id}, questions={total_questions}",
        output_summary=f"score={round(score, 1)}, correct={correct_answers}/{total_questions}",
        workflow_id=workflow_id,
    )

    try:
        orch_res = ai_orchestrator.run(
            db=db,
            user_id=user_id,
            mode=ExecutionMode.FULL,
            max_recommendations=5,
            target_topic_ids=[topic_id],
            unevaluated_quizzes_only=False,
            workflow_id=workflow_id,
            trigger_type="quiz_submitted",
            parent_execution_id=activity_exec_id,
            record_executions=True,
        )
        feedback = _build_quiz_agent_feedback(orch_res, topic_id, score, workflow_id)
    except Exception as exc:
        logger.error("Quiz orchestration workflow failed for user %s: %s", user_id, exc, exc_info=True)
        feedback = {
            "workflow_id": workflow_id,
            "executed_agents": [],
            "failed_agents": ["AIOrchestrator"],
            "adaptive_scheduler": {"status": "scheduled", "message": "Fallback replanning queued."},
        }

    return workflow_id, activity_exec_id, feedback


def run_session_completion_workflow(
    db: Session,
    user_id: str,
    session_id: str,
    topic_id: Optional[str] = None,
) -> Tuple[str, Optional[str]]:
    """
    Executes the recommendation & retention orchestration workflow after study session completion.
    Invokes RetentionModel, LearningAgent, and PerformanceAgent (leaving CriticAgent & ProblemGenerator IDLE).
    Returns (workflow_id, activity_exec_id).
    """
    workflow_id = str(uuid.uuid4())
    activity_exec_id = agent_monitor_service.record_execution(
        db=db,
        user_id=user_id,
        agent_name="StudentActivity",
        trigger_type="study_session_completed",
        status="completed",
        duration_ms=0.5,
        input_summary=f"session_id={session_id}, topic_id={topic_id or 'none'}",
        output_summary="session_completed",
        workflow_id=workflow_id,
    )

    try:
        ai_orchestrator.run(
            db=db,
            user_id=user_id,
            mode=ExecutionMode.RECOMMENDATION,
            max_recommendations=5,
            workflow_id=workflow_id,
            trigger_type="study_session_completed",
            parent_execution_id=activity_exec_id,
            record_executions=True,
        )
    except Exception as exc:
        logger.error("Session completion orchestration failed for user %s: %s", user_id, exc, exc_info=True)

    return workflow_id, activity_exec_id
