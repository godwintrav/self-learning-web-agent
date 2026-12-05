from typing import Literal
from pydantic import BaseModel, Field, HttpUrl


class LocatorCandidate(BaseModel):
    strategy: Literal["label", "role", "placeholder", "test_id", "css", "xpath"]
    value: str


class FormField(BaseModel):
    semantic_name: str | None = None
    label: str | None = None
    name: str | None = None
    input_type: str = "unknown"
    required: bool = False
    options: list[str] = Field(default_factory=list)
    locators: list[LocatorCandidate] = Field(default_factory=list)
    classification: Literal["known", "known_variant", "new", "sensitive", "unknown"] = "unknown"


class PageSnapshot(BaseModel):
    url: HttpUrl
    title: str
    platform: str | None = None
    page_text: str = ""
    fields: list[FormField] = Field(default_factory=list)
    captured_at: str
