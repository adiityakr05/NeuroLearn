from datetime import datetime, timezone, timedelta
from app.models.entities import User, Subject, Topic, StudySession
from app.services.auto_scheduler import auto_scheduler, update_user_scheduler_prefs, AUTO_PREFIX


def test_auto_scheduler_empty_topics(db_session):
    user = User(email="empty_sched@test.edu", hashed_password="h", full_name="Empty")
    db_session.add(user)
    db_session.commit()

    res = auto_scheduler.generate_schedule(db_session, user.id)
    assert res["generatedCount"] == 0
    assert res["sessions"] == []


def test_auto_scheduler_priority_and_duplicate_prevention(db_session):
    user = User(email="prio_sched@test.edu", hashed_password="h", full_name="Prio")
    db_session.add(user)
    db_session.flush()

    now = datetime.now(timezone.utc)
    sub = Subject(user_id=user.id, name="CS", code="CS101", target_mastery=90.0, exam_date=now + timedelta(days=5))
    db_session.add(sub)
    db_session.flush()

    t_low = Topic(subject_id=sub.id, name="Easy Topic", difficulty="Easy", mastery_score=85.0, retention_score=90.0)
    t_high = Topic(
        subject_id=sub.id,
        name="Weak Overdue Topic",
        difficulty="Hard",
        mastery_score=30.0,
        retention_score=40.0,
        next_revision=now - timedelta(days=2),
    )
    db_session.add_all([t_low, t_high])
    db_session.commit()

    res1 = auto_scheduler.generate_schedule(db_session, user.id)
    assert res1["generatedCount"] == 2
    assert res1["sessions"][0]["topic_id"] == t_high.id
    assert res1["sessions"][0]["priority"] == "urgent"
    assert AUTO_PREFIX in res1["sessions"][0]["ai_reason"]

    # Second run must not create duplicates
    res2 = auto_scheduler.generate_schedule(db_session, user.id)
    assert res2["generatedCount"] == 0


def test_auto_scheduler_preserves_manual_and_respects_capacity(db_session):
    user = User(email="cap_sched@test.edu", hashed_password="h", full_name="Cap")
    db_session.add(user)
    db_session.flush()

    sub = Subject(user_id=user.id, name="Math", code="M101")
    db_session.add(sub)
    db_session.flush()

    t1 = Topic(subject_id=sub.id, name="Calculus", difficulty="Hard", mastery_score=40.0, retention_score=50.0)
    db_session.add(t1)
    db_session.flush()

    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    manual = StudySession(
        user_id=user.id,
        subject_id=sub.id,
        date=today_str,
        duration_minutes=100,
        status="pending",
        ai_reason="Manual session",
    )
    db_session.add(manual)
    db_session.commit()

    update_user_scheduler_prefs(db_session, user.id, {"daily_capacity_minutes": 120, "session_duration_minutes": 45})
    res = auto_scheduler.generate_schedule(db_session, user.id, horizon_days=3)
    assert res["generatedCount"] == 1
    # Must not schedule on today (100 + 45 > 120), so it moves to tomorrow
    assert res["sessions"][0]["date"] != today_str

    # Refresh must preserve manual session
    ref = auto_scheduler.generate_schedule(db_session, user.id, horizon_days=3, refresh=True)
    assert ref["generatedCount"] == 1
    assert db_session.get(StudySession, manual.id) is not None

    # Verify DB persistence of preferences
    db_session.expire_all()
    from app.services.auto_scheduler import get_user_scheduler_prefs, get_replan_status
    persisted = get_user_scheduler_prefs(db_session, user.id)
    assert persisted["daily_capacity_minutes"] == 120
    assert persisted["session_duration_minutes"] == 45

    status_info = get_replan_status(user.id)
    assert status_info["status"] in ("idle", "running", "completed", "failed")


def test_concurrent_replan_coalesces_without_discarding(monkeypatch):
    import threading
    from unittest.mock import MagicMock
    from app.services import auto_scheduler as mod

    calls = []
    first_entered = threading.Event()
    allow_first_exit = threading.Event()

    def fake_generate(db, uid, horizon_days=7, refresh=True):
        calls.append((uid, len(calls) + 1))
        if len(calls) == 1:
            first_entered.set()
            allow_first_exit.wait(timeout=3)
        return {"generatedCount": 1}

    monkeypatch.setattr(mod, "SessionLocal", lambda: MagicMock())
    monkeypatch.setattr(mod.AutoSchedulerService, "generate_schedule", staticmethod(fake_generate))

    t1 = threading.Thread(target=mod.trigger_background_replan, args=("u_conc", "quiz_submitted"))
    t1.start()
    assert first_entered.wait(timeout=3)

    # While first replan is running, fire two more events for the same user
    mod.trigger_background_replan("u_conc", "session_completed")
    mod.trigger_background_replan("u_conc", "exam_updated")

    allow_first_exit.set()
    t1.join(timeout=3)

    # Must have run exactly twice: initial + 1 coalesced follow-up
    assert len(calls) == 2
    st = mod.get_replan_status("u_conc")
    assert st["status"] == "completed"
    assert "session_completed" in st["triggerReason"]
    assert "exam_updated" in st["triggerReason"]


def test_replan_exception_releases_lock_and_clears_pending(monkeypatch):
    from unittest.mock import MagicMock
    from app.services import auto_scheduler as mod

    def boom(db, uid, horizon_days=7, refresh=True):
        raise RuntimeError("db error")

    monkeypatch.setattr(mod, "SessionLocal", lambda: MagicMock())
    monkeypatch.setattr(mod.AutoSchedulerService, "generate_schedule", staticmethod(boom))

    mod.trigger_background_replan("u_err", "quiz_submitted")
    st = mod.get_replan_status("u_err")
    assert st["status"] == "failed"
    assert "u_err" not in mod._ACTIVE_USERS
