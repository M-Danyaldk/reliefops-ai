from typing import Literal, Any
from pydantic import BaseModel, ConfigDict, Field, field_validator
import json
AREAS = ('shelter','food','transport','medical','budget','shifts')
Area = Literal['reading','shelter','food','transport','medical','budget','shifts']
class Closed(BaseModel):
    model_config = ConfigDict(extra='forbid')
class Claim(Closed):
    kind: Literal['fact','rule','proposal','irrelevant','unknown']
    area: Area
    entity: str
    field: str
    value_json: str
    effective_from: str | None
    supersedes: bool
    evidence: str
    reason: str
    @field_validator('value_json')
    @classmethod
    def valid_json(cls,v):
        json.loads(v, parse_constant=lambda x: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
        return v
class Message(Closed):
    raw: str
    sender: str
    date: str | None
    claims: list[Claim]
class Extraction(Closed):
    messages: list[Message]
class Filter(Closed):
    field: str
    op: Literal['eq','ne','lt','lte','gt','gte','in','not_in','contains']
    value: Any
class Rule(Closed):
    table: str
    filters: list[Filter] = Field(default_factory=list)
    aggregate: Literal['each','sum','count','min','max'] = 'each'
    field: str = ''
    group_by: list[str] = Field(default_factory=list)
    op: Literal['eq','ne','lt','lte','gt','gte','in','not_in','contains']
    value: Any
    # optional hard rules are still enforced; no arbitrary executable expressions
    effective_to: str | None = None
