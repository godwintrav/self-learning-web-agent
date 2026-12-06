from typing import Any, Literal

from pydantic import BaseModel, Field


class WorkflowStep(BaseModel):
    action: Literal["fill", "select", "upload", "check", "click", "verify"]
    semantic_field: str | None = None
    locator_strategy: str
    locator_value: str
    value_template: str | None = None
    required: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class PageTransition(BaseModel):
    after_step: int = Field(ge=0)
    control: str
    next_signature: str


class WorkflowTemplate(BaseModel):
    workflow_id: str
    platform: str
    page_type: str
    version: int = 1
    fields: list[dict[str, Any]] = Field(default_factory=list)
    steps: list[WorkflowStep] = Field(default_factory=list)
    transitions: list[PageTransition] = Field(default_factory=list)
    success_count: int = 0
    failure_count: int = 0


class FieldMapping(BaseModel):
    field_id: int
    profile_key: str | None
    draft_source_keys: list[str] = Field(default_factory=list)
    true_option: str | None
    false_option: str | None


class LearningPlan(BaseModel):
    mappings: list[FieldMapping]
