from app.models.entities import User, AgentExecution
from app.services.agent_monitor_service import agent_monitor_service


def test_agent_monitor_records_and_isolates_by_user(db_session):
    u1 = User(email="mon1@test.edu", hashed_password="h", full_name="Mon1")
    u2 = User(email="mon2@test.edu", hashed_password="h", full_name="Mon2")
    db_session.add_all([u1, u2])
    db_session.commit()

    exec_id = agent_monitor_service.record_execution(
        db_session,
        user_id=u1.id,
        agent_name="CriticAgent",
        trigger_type="quiz_submitted",
        status="completed",
        duration_ms=42.5,
        output_summary="score=90.0",
    )
    assert exec_id is not None

    ov1 = agent_monitor_service.get_overview(db_session, u1.id)
    assert ov1["totalExecutions"] == 1
    assert ov1["systemHealth"] == 100.0

    # User 2 must see 0 executions
    ov2 = agent_monitor_service.get_overview(db_session, u2.id)
    assert ov2["totalExecutions"] == 0
    assert ov2["systemHealth"] is None
    assert agent_monitor_service.get_execution_by_id(db_session, u2.id, exec_id) is None


def test_agent_monitor_incidents_and_network(db_session):
    u = User(email="mon3@test.edu", hashed_password="h", full_name="Mon3")
    db_session.add(u)
    db_session.commit()

    agent_monitor_service.record_execution(
        db_session,
        user_id=u.id,
        agent_name="AdaptiveScheduler",
        trigger_type="session_completed",
        status="failed",
        error_category="RuntimeError",
    )
    incidents = agent_monitor_service.get_incidents(db_session, u.id)
    assert len(incidents) == 1
    assert incidents[0]["error_category"] == "RuntimeError"

    net = agent_monitor_service.get_network(db_session, u.id)
    sched_node = next(n for n in net["nodes"] if n["id"] == "AdaptiveScheduler")
    assert sched_node["status"] == "failed"
    assert sched_node["failedCount"] == 1
