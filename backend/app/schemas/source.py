from datetime import datetime

from pydantic import BaseModel


class SourceHealthResponse(BaseModel):
    name: str
    type: str
    is_active: bool
    health_status: str
    last_run_at: datetime | None
