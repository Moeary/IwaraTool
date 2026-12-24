"""One batch of the waiting list, to pick from before it downloads (``/downloads/waiting/<batch>``)."""
from __future__ import annotations

from dataclasses import dataclass

import flet as ft

from ...core.download.staging import STAGE_PICKED, STAGE_READY, STAGE_SKIP, STAGE_UNAVAILABLE
from ...core.models import DownloadTask
from ...core.remote.client import RemoteError
from ...i18n import tr
from ...logging_setup import get_logger

logger = get_logger(__name__)


def ready(task: DownloadTask) -> bool:
    """It downloads unless someone unticks it."""
    return task.stage_verdict in (STAGE_READY, STAGE_PICKED)


def can_pick(task: DownloadTask) -> bool:
    """Not a video whose file is here, nor one the site does not give."""
    return ready(task) or task.stage_verdict == STAGE_SKIP


def group_of(task: DownloadTask) -> str:
    return STAGE_READY if ready(task) else STAGE_UNAVAILABLE if task.stage_verdict == STAGE_UNAVAILABLE else STAGE_SKIP


@ft.observable
@dataclass
class WaitingState:
    tasks: tuple[DownloadTask, ...] = ()
    picked: frozenset[str] = frozenset()  # task ids
    group: str = ""  # only the videos of one group (``group_of``) show
    loaded: bool = False
    busy: bool = False
    error: str = ""


class WaitingStore:
    def __init__(self, shell, batch_id: str):
        self.shell = shell
        self.batch_id = batch_id
        self.state = WaitingState()

    # ── reading ──────────────────────────────────────────────────────────────

    async def load(self, *, fresh: bool = False) -> None:
        """Read the batch.  What was ticked or not stays so, unless another rule checked it again (``fresh``)."""
        state = self.state
        try:
            tasks = tuple(await self.shell.downloads.staged_tasks(self.batch_id))
        except RemoteError as exc:
            state.error = str(exc)
        except Exception:
            logger.exception("Could not read a waiting batch")
            state.error = tr("Could not read this batch.", "无法读取这一批。", "この一括分を読み込めません。")
        else:
            known = set() if fresh else {task.task_id for task in state.tasks}
            state.picked = frozenset(task.task_id for task in tasks if can_pick(task) and (
                task.task_id in state.picked if task.task_id in known else ready(task)))
            state.tasks, state.error = tasks, ""
            if state.group and state.group not in self.groups():
                state.group = ""
        state.loaded = True

    def groups(self) -> dict[str, int]:
        """How many videos each group has, those to download first."""
        counts = {group: sum(group_of(task) == group for task in self.state.tasks)
                  for group in (STAGE_READY, STAGE_SKIP, STAGE_UNAVAILABLE)}
        return {group: count for group, count in counts.items() if count}

    def shown(self) -> list[DownloadTask]:
        return [task for task in self.state.tasks if self.state.group in ("", group_of(task))]

    @property
    def rule_id(self) -> str:
        return next((task.rule_id for task in self.state.tasks), "")

    # ── picking ──────────────────────────────────────────────────────────────

    def toggle(self, task_id: str) -> None:
        if not self.state.busy:
            self.state.picked ^= {task_id}

    def tick_shown(self, on: bool) -> None:
        """Every video that shows and can be picked."""
        ids = frozenset(task.task_id for task in self.shown() if can_pick(task))
        self.state.picked = self.state.picked | ids if on else self.state.picked - ids

    def set_group(self, group: str) -> None:
        self.state.group = group

    # ── acting ───────────────────────────────────────────────────────────────

    async def _run(self, call, *args):
        """What ``call`` answers; None while another one runs, or when the NAS does not answer (``state.error``)."""
        state = self.state
        if state.busy:
            return None
        state.busy, state.error = True, ""
        try:
            return await call(*args)
        except RemoteError as exc:
            state.error = str(exc)
            return None
        finally:
            state.busy = False

    async def set_rule(self, rule_id: str) -> None:
        """Check the batch again under another rule (nothing is fetched)."""
        if rule_id != self.rule_id and await self._run(self.shell.downloads.restage, rule_id, self.batch_id) is not None:
            await self.load(fresh=True)

    async def confirm(self) -> dict[str, int] | None:
        """Download what is ticked; the rest of the batch leaves the list."""
        picked = [task.task_id for task in self.state.tasks if task.task_id in self.state.picked]
        return await self._run(self.shell.downloads.confirm_picked, self.batch_id, picked) if picked else None

    async def discard(self) -> int | None:
        return await self._run(self.shell.downloads.discard_staged, self.batch_id)
