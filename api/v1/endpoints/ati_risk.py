"""Stateless, authenticated ATI risk assessments."""
import json
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, StrictInt, StrictStr
from api.v1.endpoints.ati_scanner import require_session
from src.services.ati_portfolio_risk import evaluate_portfolio, SECTORS
from src.services.ati_pretrade_risk import evaluate_pretrade

router = APIRouter(dependencies=[Depends(require_session)])
MAX_BODY = 131072
Money = StrictStr | StrictInt | float

class Position(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    symbol: Annotated[str, Field(min_length=1,max_length=10)]
    sector: Annotated[str, Field(max_length=40)]
    shares: StrictInt
    price: Money
    stop_loss: Money

class PortfolioInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    cash: Money
    peak_equity: Money
    positions: Annotated[list[Position], Field(max_length=1000)]

class PretradeInput(PortfolioInput):
    task_id: Annotated[str, Field(min_length=1,max_length=64)]
    symbol: Annotated[str, Field(min_length=1,max_length=10)]
    strategy: Annotated[str, Field(min_length=1,max_length=40)]
    mode: Literal["short_term","swing"]
    sector: Annotated[str, Field(max_length=40)]

async def parse(request, model):
    if request.headers.get("X-ATI-Risk") != "1":
        raise HTTPException(403,"Risk request header required")
    if request.headers.get("content-type","").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415,"JSON required")
    body = bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>MAX_BODY:
            raise HTTPException(413,"Request too large")
        body.extend(chunk)
    try:
        return model.model_validate_json(bytes(body)).model_dump()
    except (ValidationError,ValueError):
        raise HTTPException(422,"Invalid risk request") from None

@router.get("/policy")
def policy():
    return dict(version="1.0",currency="USD",trade_risk_pct=0.5,stock_cap_pct=15,
                sector_cap_pct=30,heat_cap_pct=3,max_positions=8,min_rr=2,
                drawdown_warning_pct=5,drawdown_halt_pct=10,
                restricted_regimes=["BEAR","HIGH_RISK"],sectors=sorted(SECTORS),
                signal_eligible=False)

@router.post("/portfolio")
async def portfolio(request: Request):
    return evaluate_portfolio(**await parse(request,PortfolioInput))

@router.post("/pretrade")
async def pretrade(request: Request):
    from starlette.concurrency import run_in_threadpool
    payload = await parse(request,PretradeInput)
    return await run_in_threadpool(evaluate_pretrade,**payload)
