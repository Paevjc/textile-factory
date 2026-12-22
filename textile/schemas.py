from datetime import datetime, timezone
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator

Category = Literal["t-shirt","shirt","polo","trousers","jeans","shorts","jacket","sweater","other"]
Action = Literal["add","present","remove","review","count"]
Availability = Literal["available","out","uncertain"]
Evidence = Literal["distinct_new","visible_in_storage","observed_removal","partial","ambiguous","absence","confirmed_count"]

def now():
    return datetime.now(timezone.utc).isoformat()

def timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z","+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp must include timezone")
    return dt.astimezone(timezone.utc).isoformat()

class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

class Proposal(Strict):
    action: Action
    garment_id: str | None
    destination_area_id: str | None
    candidates: list[str]
    category: Category | None
    color: str | None
    pattern: str | None
    confidence: float = Field(ge=0,le=1)
    evidence: Evidence
    frame: int = Field(ge=0)
    bbox: list[int] | None
    count: int | None
    reason: str
    @model_validator(mode="after")
    def valid(self):
        if self.bbox is not None and (len(self.bbox)!=4 or not all(0<=v<=1000 for v in self.bbox) or self.bbox[0]>=self.bbox[2] or self.bbox[1]>=self.bbox[3]):
            raise ValueError("bbox must be ordered normalized xyxy coordinates in 0..1000")
        if len(set(self.candidates))!=len(self.candidates):
            raise ValueError("duplicate candidate IDs")
        if self.count is not None and not 0<=self.count<=len(self.candidates):
            raise ValueError("invalid count")
        return self

class Proposals(Strict):
    proposals: list[Proposal]

class SceneProposal(Proposal):
    storage: Literal["hanging","folded","stacked","other","unknown"]

class SceneScan(Strict):
    same_view: bool
    proposals: list[SceneProposal]

class TrackingDecision(Strict):
    """The model describes visual evidence. Only the service can change inventory."""
    model_config = ConfigDict(strict=True,extra="forbid",revalidate_instances="always")
    same_view: bool
    action: Literal["remove","return","review","unchanged"]
    evidence: Literal["leaving_in_motion","carried_out_in_final","stored_in_final","ambiguous","none"]
    garment_id: str | None
    identity_confidence: float = Field(ge=0,le=1)
    change_confidence: float = Field(ge=0,le=1)
    reason: str = Field(max_length=300)

    @property
    def confidence(self):
        # Keep the previous result score for existing clients and stored reviews.
        return min(self.identity_confidence,self.change_confidence) if self.garment_id is not None else 0.0

class TrackingStart(Strict):
    """Optional session overrides for the live comparison only."""
    model: str | None = None
    confidence: float | None = Field(default=None,gt=0,le=1,strict=True)

class TrackingResolution(Strict):
    """Confirm or dismiss a pending live observation from the local console."""
    action: Literal["remove","return","dismiss"]
    garment_id: UUID | None = None

class Area(Strict):
    name: str = Field(min_length=1,max_length=60)
    kind: Literal["rail","shelf","drawer","other"]
    visible: bool = False

class Resolution(Strict):
    learn: bool = False
    action: Literal["add","present","remove","dismiss"]
    garment_id: str | None = None
    category: Category | None = None
    color: str | None = None
    pattern: str | None = None

class PutAway(Strict):
    area_id: str = "auto"
    occurred_at: datetime | None = None

class Outfit(Strict):
    garment_ids: list[str] = Field(min_length=2,max_length=5)
    @model_validator(mode="after")
    def unique(self):
        if len(set(self.garment_ids))!=len(self.garment_ids):
            raise ValueError("duplicate garments")
        return self

class Favorite(Outfit):
    name: str = Field(min_length=1,max_length=80)

class Plan(Strict):
    favorite_id: str
    date: str
    garment_ids: list[str] | None = None

class Wear(Outfit):
    # A tracked selection can be partial when other garments are not cataloged.
    garment_ids: list[str] = Field(min_length=1,max_length=5)
    worn_at: datetime
    suggestion_id: str | None = None
    removal_review_ids: list[str] = Field(default_factory=list)

class Suggestion(Strict):
    occasion: str = Field(default="casual",max_length=100)
