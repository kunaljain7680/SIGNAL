"""Persistent career profile and user-skill endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_user
from app.core.database import get_db
from app.models.career_profile import CareerProfile
from app.models.technology import Technology
from app.models.user import User
from app.models.user_skill import UserSkill
from app.workers.recommendation_job_runner import enqueue_recommendation_job, run_recommendation_job
from app.schemas.profile import (
    CareerProfileResponse,
    CareerProfileUpdate,
    UserSkillCreate,
    UserSkillResponse,
    UserSkillUpdate,
)

router = APIRouter()


def _clean_tags(values: list[str] | None) -> list[str]:
    if values is None:
        return []
    cleaned = []
    seen = set()
    for value in values:
        if not isinstance(value, str):
            continue
        normalized = " ".join(value.split()).strip()
        key = normalized.casefold()
        if normalized and key not in seen:
            cleaned.append(normalized)
            seen.add(key)
    return cleaned


@router.get("/profile", response_model=CareerProfileResponse)
async def get_profile(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await db.scalar(
        select(CareerProfile).where(CareerProfile.user_id == user.id)
    )
    if profile is None:
        profile = CareerProfile(user_id=user.id)
        db.add(profile)
        recommendation_date, should_run = await enqueue_recommendation_job(db, user.id)
    await db.commit()
    if should_run:
        background_tasks.add_task(run_recommendation_job, user.id, recommendation_date=recommendation_date)
        await db.refresh(profile)
    return profile


@router.patch("/profile", response_model=CareerProfileResponse)
async def update_profile(
    request: CareerProfileUpdate,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await db.scalar(
        select(CareerProfile)
        .where(CareerProfile.user_id == user.id)
        .with_for_update()
    )
    if profile is None:
        profile = CareerProfile(user_id=user.id)
        db.add(profile)
        await db.flush()

    values = request.model_dump(exclude_unset=True)
    for field in ("experience_level", "target_domains", "interests"):
        if field in values and values[field] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"{field} cannot be null.",
            )
    for field in ("target_domains", "interests"):
        if field in values:
            values[field] = _clean_tags(values[field])
    if "career_goal" in values and values["career_goal"] is not None:
        values["career_goal"] = values["career_goal"].strip() or None

    for field, value in values.items():
        setattr(profile, field, value)
    profile.updated_at = datetime.now(timezone.utc)

    recommendation_date, should_run = await enqueue_recommendation_job(db, user.id)
    await db.commit()
    await db.refresh(profile)
    if should_run:
        background_tasks.add_task(run_recommendation_job, user.id, recommendation_date=recommendation_date)
    return profile


@router.get("/skills", response_model=list[UserSkillResponse])
async def list_skills(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(UserSkill, Technology)
        .join(Technology, UserSkill.technology_id == Technology.id)
        .where(UserSkill.user_id == user.id)
        .order_by(Technology.canonical_name.asc())
    )
    return [
        UserSkillResponse(
            technology_id=skill.technology_id,
            canonical_name=technology.canonical_name,
            status=skill.status,
            notes=skill.notes,
            created_at=skill.created_at,
            completed_at=skill.completed_at,
        )
        for skill, technology in result.all()
    ]


@router.post("/skills", response_model=UserSkillResponse, status_code=201)
async def add_skill(
    request: UserSkillCreate,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    technology = await db.scalar(
        select(Technology).where(
            Technology.id == request.technology_id,
            Technology.status == "active",
        )
    )
    if technology is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active technology was not found.",
        )

    skill = UserSkill(
        user_id=user.id,
        technology_id=technology.id,
        status=request.status,
        notes=request.notes,
        completed_at=(
            datetime.now(timezone.utc) if request.status == "current" else None
        ),
    )
    statement = insert(UserSkill).values(
        user_id=user.id,
        technology_id=technology.id,
        status=request.status,
        notes=request.notes,
        completed_at=skill.completed_at,
    )
    statement = statement.on_conflict_do_update(
        index_elements=["user_id", "technology_id"],
        set_={
            "status": request.status,
            "notes": request.notes,
            "completed_at": skill.completed_at,
        },
    ).returning(UserSkill.id)
    skill_id = await db.scalar(statement)
    recommendation_date, should_run = await enqueue_recommendation_job(db, user.id)
    await db.commit()
    if should_run:
        background_tasks.add_task(run_recommendation_job, user.id, recommendation_date=recommendation_date)
    saved_skill = await db.scalar(select(UserSkill).where(UserSkill.id == skill_id))
    return UserSkillResponse(
        technology_id=technology.id,
        canonical_name=technology.canonical_name,
        status=saved_skill.status,
        notes=saved_skill.notes,
        created_at=saved_skill.created_at,
        completed_at=saved_skill.completed_at,
    )


@router.patch("/skills/{technology_id}", response_model=UserSkillResponse)
async def update_skill(
    technology_id: str,
    request: UserSkillUpdate,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    import uuid

    try:
        parsed_id = uuid.UUID(technology_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid technology ID.",
        ) from exc

    skill = await db.scalar(
        select(UserSkill)
        .where(
            UserSkill.user_id == user.id,
            UserSkill.technology_id == parsed_id,
        )
        .with_for_update()
    )
    if skill is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Skill was not found in this user profile.",
        )

    skill.status = request.status
    if "notes" in request.model_fields_set:
        skill.notes = request.notes
    skill.completed_at = (
        datetime.now(timezone.utc) if request.status == "current" else None
    )
    recommendation_date, should_run = await enqueue_recommendation_job(db, user.id)
    await db.commit()
    await db.refresh(skill)
    if should_run:
        background_tasks.add_task(run_recommendation_job, user.id, recommendation_date=recommendation_date)
    technology = await db.get(Technology, parsed_id)
    return UserSkillResponse(
        technology_id=parsed_id,
        canonical_name=technology.canonical_name,
        status=skill.status,
        notes=skill.notes,
        created_at=skill.created_at,
        completed_at=skill.completed_at,
    )


@router.delete("/skills/{technology_id}", status_code=204)
async def delete_skill(
    technology_id: str,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    import uuid
    from sqlalchemy import delete

    try:
        parsed_id = uuid.UUID(technology_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid technology ID.",
        ) from exc

    result = await db.execute(
        delete(UserSkill).where(
            UserSkill.user_id == user.id,
            UserSkill.technology_id == parsed_id,
        )
    )
    if not result.rowcount:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Skill was not found in this user profile.",
        )
    await db.commit()
