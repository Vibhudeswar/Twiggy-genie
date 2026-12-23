"""Automated evaluator token provisioning contract (POST /api/eval/token)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.schemas.auth import EvalTokenRequest, EvalTokenResponse
from app.services.users import create_eval_user_and_token

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token", response_model=EvalTokenResponse)
def issue_eval_token(payload: EvalTokenRequest, db: Session = Depends(get_db)) -> EvalTokenResponse:
    """Create an isolated synthetic user with requested constraints and issue a real JWT."""
    if not get_settings().eval_token_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "EVAL_DISABLED", "message": "Evaluation token endpoint is disabled."},
        )
    token = create_eval_user_and_token(
        db,
        diet=payload.diet,
        allergens=payload.allergens,
        city=payload.city,
        budget=payload.budget,
    )
    return EvalTokenResponse(token=token)
