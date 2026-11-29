from typing import Optional
from fastapi import APIRouter, Depends, Query, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.api.deps import get_current_user
from app.models.entities import User
from app.services.agent_monitor_service import agent_monitor_service

router = APIRouter()


@router.get("/overview", summary="Get AI agent monitoring overview metrics")
def get_agents_overview(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return agent_monitor_service.get_overview(db, current_user.id)


@router.get("/network", summary="Get live AI agent network graph")
def get_agents_network(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return agent_monitor_service.get_network(db, current_user.id)


@router.get("/executions", summary="List agent execution traces")
def list_agent_executions(
    status: Optional[str] = Query(None),
    agent_name: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return agent_monitor_service.get_executions(db, current_user.id, status_filter=status, agent_name=agent_name, limit=limit)


@router.get("/executions/{execution_id}", summary="Get a single agent execution trace")
def get_agent_execution(
    execution_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = agent_monitor_service.get_execution_by_id(db, current_user.id, execution_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution trace not found")
    return item


@router.get("/incidents", summary="List failed agent executions / incidents")
def list_agent_incidents(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return agent_monitor_service.get_incidents(db, current_user.id)


@router.get("/insights", summary="Get agent execution insights")
def get_agents_insights(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return agent_monitor_service.get_insights(db, current_user.id)
