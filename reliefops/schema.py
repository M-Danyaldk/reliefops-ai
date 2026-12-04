from typing import Literal, Any
from pydantic import BaseModel, ConfigDict, Field, field_validator
import json
from math import isfinite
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
    def valid_json(cls,v,info):
        if info.data.get('kind') in ('irrelevant','unknown') and v.strip().lower() in ('', 'unknown','unspecified','n/a'):
            return 'null'
        def only_finite(text):
            value=float(text)
            if not isfinite(value):
                raise ValueError('Nonfinite JSON number')
            return value
        json.loads(v,parse_float=only_finite,parse_constant=only_finite)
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
