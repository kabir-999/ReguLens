from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, require
from app.core.config import get_settings
from app.core.db import get_db
from app.ingestion.manual import pending_alerts

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


@router.get("/rbi")
def rbi_alerts(auth: AuthContext = Depends(require("documents.read")), db: Session = Depends(get_db)) -> dict:
    """New RBI circulars not yet in the corpus, with official links for manual download."""
    items = pending_alerts(db)
    db.commit()
    folder = get_settings().watch_folder
    return {"items": items, "watch_folder": str(folder.expanduser() / "RBI") if folder else None}
