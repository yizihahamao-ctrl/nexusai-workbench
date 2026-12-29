"""Account-scoped preferences and metadata-only execution traces."""
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar

import numpy as np
from fastapi import HTTPException
from sqlalchemy import Table, Column, Integer, Text, JSON, LargeBinary, delete, select, insert

from backend import retrieval
from backend.analysis_tools import parse_csv

current = ContextVar("agent_span", default=None)
DAY = 86400


def tables(meta):
    memories = Table("agent_preferences", meta,
                     Column("id", Integer, primary_key=True, autoincrement=True),
                     Column("owner", Integer, index=True, nullable=False),
                     Column("created", Integer), Column("metric", Text),
                     Column("prefs", JSON), Column("vector", LargeBinary), sqlite_autoincrement=True)
    traces = Table("agent_traces", meta, Column("id", Integer, primary_key=True),
                   Column("owner", Integer, index=True, nullable=False),
                   Column("created", Integer), Column("data", JSON), sqlite_autoincrement=True)
    return memories, traces


def prune(db, table, owner, days, capacity):
    scope = table.c.owner == owner
    db.execute(delete(table).where(scope, table.c.created <= int(time.time()) - days * DAY))
    old = select(table.c.id).where(scope).order_by(table.c.id.desc()).offset(capacity)
    db.execute(delete(table).where(scope, table.c.id.in_(old)))


def preferences(engine, table, owner, job=None, save=False):
    scope = table.c.owner == owner
    vector = None
    if job:
        try:
            metric = parse_csv(job.csv_text)[0]
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        if not job.goal.strip():
            raise HTTPException(400, "请填写任务目标")
        vector = retrieval.encode([job.goal.strip()])[0].astype("<f4")
    with engine.begin() as db:
        if save:
            prefs = dict(goal=job.goal.strip(), limit=job.limit, knowledge=job.knowledge)
            db.execute(insert(table).values(owner=owner, created=int(time.time()), metric=metric,
                                            prefs=prefs, vector=vector.tobytes()))
        prune(db, table, owner, 30, 30)
        if job and not save:
            scope = scope & (table.c.metric == metric)
        rows = db.execute(select(table).where(scope).order_by(table.c.id.desc())).all()
    items = []
    for row in rows:
        item = dict(id=row.id, metric=row.metric, expires=row.created + 30 * DAY, **row.prefs)
        if job and not save:
            score = float(vector @ np.frombuffer(row.vector, dtype="<f4"))
            item["similarity"] = round(min(1., max(-1., score)), 4)
        items.append(item)
    if job and not save:
        return sorted(items, key=lambda x: -x["similarity"])[:3]
    return items


class Trace:
    def __init__(self, rid):
        self.start = time.perf_counter()
        self.data = dict(request_id=rid, status="cancelled", spans=[])

    def ms(self):
        return round((time.perf_counter() - self.start) * 1000, 2)

    @contextmanager
    def span(self, name, parent=None, **meta):
        rows = self.data["spans"]
        row = dict(id=len(rows)+1, parent=parent, name=name, start=self.ms(), status="ok", **meta)
        rows.append(row)
        token = current.set((self, row["id"]))
        try:
            yield row
        except BaseException as exc:
            row.update(status="error" if isinstance(exc, Exception) else "cancelled",
                       error=type(exc).__name__)
            raise
        finally:
            row["ms"] = round(self.ms()-row["start"], 2)
            current.reset(token)

    def persist(self, engine, table, owner):
        self.data["ms"] = self.ms()
        try:
            with engine.begin() as db:
                db.execute(insert(table).values(owner=owner, created=int(time.time()), data=self.data))
                prune(db, table, owner, 7, 50)
        except Exception as exc:
            logging.getLogger("uvicorn.error").warning("Trace unavailable: %s", type(exc).__name__)


@contextmanager
def child(name, **meta):
    active = current.get()
    if active:
        trace, parent = active
        with trace.span(name, parent, **meta) as row:
            yield row
    else:
        yield {}


def recent(engine, table, owner):
    with engine.begin() as db:
        prune(db, table, owner, 7, 50)
        return [dict(id=r.id, created=r.created, **r.data) for r in db.execute(
            select(table).where(table.c.owner == owner).order_by(table.c.id.desc()))]
