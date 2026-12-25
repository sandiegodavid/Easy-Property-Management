"""Bounded refreshes independent of Admin list and detail requests."""

import logging
from threading import Lock
from sqlalchemy import text
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.sqlite_engine import immediate_transaction
from app.modules.hosted_admin.infrastructure.unit_observations import (
    REFRESH_MS,
    observation_snapshot,
    save_observation,
)


class UnitRefreshWorker:
    def __init__(self, engine, inspector, clock, *, interval=REFRESH_MS):
        self.interval = interval
        self.engine, self.inspector, self.clock = engine, inspector, clock
        self.lock = Lock()
        self.pending = set()
        self.cursor = ""
        self.next_scan = 0

    def request(self, operator_id):
        with self.lock:
            self.pending.add(operator_id)

    def _targets(self):
        with self.lock:
            requested = sorted(self.pending)[:8]
            self.pending.difference_update(requested)
        now = self.clock()
        scan = now >= self.next_scan
        if not scan and not requested:
            return [], False
        with self.engine.connect() as db:
            base = """SELECT operator_id,workspace_id,access_epoch FROM operators
              WHERE setup_state IN ('active','ready_for_claim') AND desired_access='enabled' """
            rows = []
            if scan:
                rows = db.execute(
                    text(base + "AND operator_id>:cursor ORDER BY operator_id LIMIT 8"),
                    dict(cursor=self.cursor),
                ).all()
                self.cursor = rows[-1].operator_id if len(rows) == 8 else ""
            if requested:
                from sqlalchemy import bindparam

                rows += db.execute(
                    text(base + "AND operator_id IN :ids").bindparams(
                        bindparam("ids", expanding=True)
                    ),
                    dict(ids=requested),
                ).all()
        return list(dict.fromkeys(rows)), scan and not self.cursor

    def run_once(self):
        rows, finished = self._targets()
        for row in rows:
            try:
                self._refresh(row)
            except Exception as exc:
                logging.warning("Unit observation unavailable (%s)", type(exc).__name__)

        if finished:
            self.next_scan = self.clock() + self.interval

    def _refresh(self, row):
        scope = WorkspaceScope(operator_id=row.operator_id, workspace_id=row.workspace_id)
        with self.engine.connect() as db:
            prior = observation_snapshot(db, row.operator_id)
        try:
            reading = self.inspector(row.operator_id, row.workspace_id, row.access_epoch)
        except Exception:
            reading = None
        with immediate_transaction(self.engine) as db:
            if reading is None:
                db.execute(
                    text("""UPDATE operator_source_observations SET unit_state='stale',revision=revision+1
                  WHERE operator_id=:op AND workspace_id=:ws AND access_epoch=:epoch AND unit_state='known'
                  AND revision=:prior_revision"""),
                    dict(
                        op=row.operator_id,
                        ws=row.workspace_id,
                        epoch=row.access_epoch,
                        prior_revision=prior.revision if prior else None,
                    ),
                )
                return
            save_observation(
                db,
                scope=scope,
                access_epoch=row.access_epoch,
                reading=reading,
                window=(prior, self.clock()),
            )
