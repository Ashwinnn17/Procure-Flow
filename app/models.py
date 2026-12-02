from typing import Literal
from pydantic import BaseModel, Field, ConfigDict

Category = Literal['laptop', 'monitor', 'keyboard', 'mouse', 'dock']
Role = Literal['general', 'developer', 'designer']

class Item(BaseModel):
    model_config = ConfigDict(extra='forbid')
    category: Category
    quantity: int = Field(ge=1, le=100)
    role: Role = 'general'

class Intent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['purchase', 'policy', 'stock', 'compare', 'status', 'clarify']
    items: list[Item] = Field(default_factory=list, max_length=20)
    budget: int | None = Field(default=None, ge=0, le=100000000)
    max_days: int | None = Field(default=None, ge=0, le=365)
    question: str = ''
    reference: str | None = None

class ChatInput(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    request_id: str | None = None
    expected_version: int | None = None

class VersionInput(BaseModel):
    version: int = Field(ge=1)

class Decision(VersionInput):
    decision: Literal['approve', 'reject']

class StructuredRequest(BaseModel):
    items: list[Item] = Field(min_length=1, max_length=20)
    budget: int = Field(ge=0, le=100000000)
    max_days: int | None = Field(default=None, ge=0, le=365)
