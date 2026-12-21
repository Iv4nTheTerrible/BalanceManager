"""HTTP contracts for savings, funding previews and expense averages."""

from contextlib import closing
from typing import Literal
from uuid import UUID

from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import database
import goal_reports
import savings


class Funding(BaseModel, extra="forbid"):
    choose: bool = False
    mode: Literal["single", "split", "transfer"] | None = None
    other: str | None = None
    share: str | None = None
    releases: dict[str, str] = Field(default_factory=dict)
    complete: str | None = None
    token: str | None = None
    request: str | None = Field(None, max_length=80)


class WithFunding(BaseModel):
    funding: Funding = Field(default_factory=Funding)


class GoalFields(WithFunding, extra="forbid"):
    name: str = Field(max_length=120)
    target: str
    deadline: str | None = None
    accounts: list[str] = Field(default_factory=list)


class AccountFunding(WithFunding, extra="forbid"):
    goals: list[str]
    mode: Literal["none", "fixed", "percent"]
    value: str = "0"


def install(app, path, clock, valid_date):
    @app.exception_handler(savings.Conflict)
    async def conflict(request, error):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.exception_handler(savings.Review)
    async def preview(request, error):
        return JSONResponse({"review": error.data}, status_code=409)

    @app.get("/api/goals")
    def goals():
        with closing(database.connect_web_database(path)) as db:
            db.execute("BEGIN")
            return JSONResponse(savings.dashboard(db, clock()), headers={"Cache-Control": "no-store"})

    @app.get("/api/goals/{key}/history")
    def events(key: UUID):
        with closing(database.connect_web_database(path)) as db:
            return {"events": savings.history(db, str(key))}

    def mutate(action, key, fields):
        data = fields.model_dump()
        if isinstance(fields, GoalFields):
            data["name"] = fields.name.strip()
            savings.require(data["name"], "Enter a goal name.")
            data["target"] = savings.number(fields.target, 1)
            data["deadline"] = fields.deadline or None
            savings.require(not fields.deadline or valid_date(fields.deadline), "Enter a valid deadline.")
        with closing(database.connect_web_database(path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            uid = savings.change(db, clock(), action, str(key), data, fields.funding.token)
            return {"uuid": uid}

    @app.post("/api/goals")
    def create(fields: GoalFields):
        return mutate("create", None, fields)

    @app.put("/api/goals/{key}")
    def edit(key: UUID, fields: GoalFields):
        return mutate("edit", key, fields)

    @app.post("/api/goals/{key}/complete")
    def complete(key: UUID, fields: WithFunding = WithFunding()):
        return mutate("complete", key, fields)

    @app.put("/api/accounts/{account}/funding")
    def funding(account: int, fields: AccountFunding):
        return mutate("account", account, fields)

    @app.get("/api/reports/averages")
    def averages(period: Literal["30d", "3", "6", "12", "all"] = "3"):
        with closing(database.connect_web_database(path)) as db:
            return JSONResponse(
                goal_reports.averages(db, clock(), period), headers={"Cache-Control": "no-store"}
            )
