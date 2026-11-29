import uuid
from unittest.mock import patch
from fastapi.testclient import TestClient

from app.agents.orchestrator import ai_orchestrator
from app.models.entities import AgentExecution


def _create_user_and_headers(client: TestClient, email: str) -> tuple[str, dict]:
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": "Password123!", "full_name": "Test Student"},
    )
    assert reg.status_code in (200, 201), reg.text
    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "Password123!"},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    return me.json()["id"], {"Authorization": f"Bearer {token}"}


def _create_subject_and_topic(client: TestClient, headers: dict) -> tuple[str, str]:
    subj = client.post(
        "/api/subjects",
        json={"name": f"Physics-{uuid.uuid4().hex[:6]}", "code": f"PHY{uuid.uuid4().hex[:4].upper()}", "color": "#6366F1"},
        headers=headers,
    )
    assert subj.status_code in (200, 201), subj.text
    subject_id = subj.json()["id"]

    topic = client.post(
        f"/api/subjects/{subject_id}/topics",
        json={"name": "Thermodynamics", "difficulty": "medium"},
        headers=headers,
    )
    assert topic.status_code in (200, 201), topic.text
    return subject_id, topic.json()["id"]


def test_quiz_submission_orchestrates_all_agents_and_records_executions(client: TestClient, db_session):
    user_id, headers = _create_user_and_headers(client, f"orch_quiz_{uuid.uuid4().hex[:6]}@test.com")
    subject_id, topic_id = _create_subject_and_topic(client, headers)

    resp = client.post(
        "/api/quiz-attempts",
        json={
            "topic_id": topic_id,
            "subject_id": subject_id,
            "title": "Thermo Quiz",
            "total_questions": 5,
            "correct_answers": 4,
            "score": 80.0,
            "score_percentage": 80.0,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert "agent_feedback" in data and data["agent_feedback"] is not None
    wf_id = data["agent_feedback"]["workflow_id"]

    execs = (
        db_session.query(AgentExecution)
        .filter(AgentExecution.user_id == user_id, AgentExecution.workflow_id == wf_id)
        .all()
    )
    agent_names = {e.agent_name for e in execs}
    for expected in [
        "StudentActivity",
        "AIOrchestrator",
        "RetentionModel",
        "CriticAgent",
        "LearningAgent",
        "ProblemGenerator",
        "PerformanceAgent",
    ]:
        assert expected in agent_names, f"Missing execution for {expected}"
    assert data["agent_feedback"]["adaptive_scheduler"]["status"] == "scheduled"

    for e in execs:
        assert e.status == "completed"
        assert e.duration_ms is not None


def test_session_completion_orchestrates_recommendation_agents_only(client: TestClient, db_session):
    user_id, headers = _create_user_and_headers(client, f"orch_sess_{uuid.uuid4().hex[:6]}@test.com")
    subject_id, topic_id = _create_subject_and_topic(client, headers)

    sess = client.post(
        "/api/study-sessions",
        json={
            "topic_id": topic_id,
            "subject_id": subject_id,
            "title": "Thermo Review",
            "date": "2026-11-30",
            "duration_minutes": 30,
        },
        headers=headers,
    )
    assert sess.status_code in (200, 201), sess.text
    session_id = sess.json()["id"]

    comp = client.post(f"/api/study-sessions/{session_id}/complete", headers=headers)
    assert comp.status_code == 200, comp.text

    execs = (
        db_session.query(AgentExecution)
        .filter(
            AgentExecution.user_id == user_id,
            AgentExecution.trigger_type == "study_session_completed",
        )
        .all()
    )
    agent_names = {e.agent_name for e in execs}
    for expected in [
        "StudentActivity",
        "AIOrchestrator",
        "RetentionModel",
        "LearningAgent",
        "PerformanceAgent",
    ]:
        assert expected in agent_names, f"Missing execution for {expected}"

    assert "CriticAgent" not in agent_names
    assert "ProblemGenerator" not in agent_names


def test_optional_agent_failure_does_not_break_quiz_submission(client: TestClient, db_session):
    user_id, headers = _create_user_and_headers(client, f"orch_fail_{uuid.uuid4().hex[:6]}@test.com")
    subject_id, topic_id = _create_subject_and_topic(client, headers)

    with patch.object(ai_orchestrator.problem_gen, "run", side_effect=RuntimeError("probe failure")):
        resp = client.post(
            "/api/quiz-attempts",
            json={
                "topic_id": topic_id,
                "subject_id": subject_id,
                "title": "Thermo Failure Test",
                "total_questions": 4,
                "correct_answers": 2,
                "score": 50.0,
                "score_percentage": 50.0,
            },
            headers=headers,
        )

    assert resp.status_code == 201, resp.text
    wf_id = resp.json()["agent_feedback"]["workflow_id"]
    failed = (
        db_session.query(AgentExecution)
        .filter(
            AgentExecution.user_id == user_id,
            AgentExecution.workflow_id == wf_id,
            AgentExecution.agent_name == "ProblemGenerator",
        )
        .first()
    )
    assert failed is not None
    assert failed.status == "failed"
    assert failed.error_category == "RuntimeError"


def test_agent_execution_user_isolation(client: TestClient):
    _, headers_a = _create_user_and_headers(client, f"iso_a_{uuid.uuid4().hex[:6]}@test.com")
    _, headers_b = _create_user_and_headers(client, f"iso_b_{uuid.uuid4().hex[:6]}@test.com")
    subject_id, topic_id = _create_subject_and_topic(client, headers_a)

    resp = client.post(
        "/api/quiz-attempts",
        json={
            "topic_id": topic_id,
            "subject_id": subject_id,
            "title": "Isolation Quiz",
            "total_questions": 2,
            "correct_answers": 2,
            "score": 100.0,
            "score_percentage": 100.0,
        },
        headers=headers_a,
    )
    assert resp.status_code == 201

    b_execs = client.get("/api/agents/executions", headers=headers_b)
    assert b_execs.status_code == 200
    assert b_execs.json() == []
