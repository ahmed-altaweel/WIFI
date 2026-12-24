"""Repositories for processing configurations, runs, and stage results."""

from __future__ import annotations

from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models_orm import (
    ProcessingConfigORM,
    ProcessingRunORM,
    ProcessingStageResultORM,
)


class ProcessingRepository:
    # ---- Configs ----
    def list_configs(
        self,
        db: Session,
        pipeline_id: Optional[str] = None,
        experiment_id: Optional[str] = None,
    ) -> List[ProcessingConfigORM]:
        stmt = select(ProcessingConfigORM).order_by(ProcessingConfigORM.updated_at.desc())
        if pipeline_id:
            stmt = stmt.where(ProcessingConfigORM.pipeline_id == pipeline_id)
        if experiment_id:
            stmt = stmt.where(ProcessingConfigORM.experiment_id == experiment_id)
        return list(db.scalars(stmt).all())

    def get_config(self, db: Session, config_id: str) -> Optional[ProcessingConfigORM]:
        return db.get(ProcessingConfigORM, config_id)

    def create_config(self, db: Session, obj: ProcessingConfigORM) -> ProcessingConfigORM:
        db.add(obj)
        db.flush()
        return obj

    def delete_config(self, db: Session, obj: ProcessingConfigORM) -> None:
        db.delete(obj)
        db.flush()

    # ---- Runs ----
    def list_runs(
        self,
        db: Session,
        experiment_id: Optional[str] = None,
        pipeline_id: Optional[str] = None,
    ) -> List[ProcessingRunORM]:
        stmt = select(ProcessingRunORM).order_by(ProcessingRunORM.created_at.desc())
        if experiment_id:
            stmt = stmt.where(ProcessingRunORM.experiment_id == experiment_id)
        if pipeline_id:
            stmt = stmt.where(ProcessingRunORM.pipeline_id == pipeline_id)
        return list(db.scalars(stmt).all())

    def get_run(self, db: Session, run_id: str) -> Optional[ProcessingRunORM]:
        return db.get(ProcessingRunORM, run_id)

    def create_run(self, db: Session, obj: ProcessingRunORM) -> ProcessingRunORM:
        db.add(obj)
        db.flush()
        return obj

    # ---- Stages ----
    def list_stages(self, db: Session, run_id: str) -> List[ProcessingStageResultORM]:
        stmt = (
            select(ProcessingStageResultORM)
            .where(ProcessingStageResultORM.run_id == run_id)
            .order_by(ProcessingStageResultORM.stage_order.asc())
        )
        return list(db.scalars(stmt).all())

    def get_stage(self, db: Session, run_id: str, stage_id: str) -> Optional[ProcessingStageResultORM]:
        stmt = select(ProcessingStageResultORM).where(
            ProcessingStageResultORM.run_id == run_id,
            ProcessingStageResultORM.stage_id == stage_id,
        )
        return db.scalar(stmt)

    def upsert_stage(self, db: Session, obj: ProcessingStageResultORM) -> ProcessingStageResultORM:
        existing = self.get_stage(db, obj.run_id, obj.stage_id)
        if existing:
            existing.stage_order = obj.stage_order
            existing.stage_name = obj.stage_name
            existing.status = obj.status
            existing.reason = obj.reason
            existing.started_at = obj.started_at
            existing.finished_at = obj.finished_at
            existing.duration_seconds = obj.duration_seconds
            existing.metrics_json = obj.metrics_json
            existing.artifacts_json = obj.artifacts_json
            db.flush()
            return existing
        db.add(obj)
        db.flush()
        return obj
