"""The job protocol shared by pipelines and the runner.

A pipeline is a generator. It yields a ProcessSpec to have a process run and
receives the ProcessResult; it yields a JobEvent to tell the UI something.
Cleanup belongs in try/finally: the runner cancels a job by killing the running
process and calling close() on the generator, so a pipeline must never swallow
GeneratorExit and must never wait for user input.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Mapping
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path

from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.failures import Failure


class Stage(Enum):
    LOOKUP = auto()
    DOWNLOAD = auto()
    CONVERT = auto()


class ItemStatus(Enum):
    DONE = auto()
    FAILED = auto()


@dataclass(frozen=True)
class ItemOutcome:
    status: ItemStatus
    output_path: Path | None = None
    failure: Failure | None = None


# Every event carries an item index, so a one-item job and a many-item job
# look the same to a view.


@dataclass(frozen=True)
class ItemStarted:
    item: int


@dataclass(frozen=True)
class ItemInfo:
    item: int
    title: str
    duration_s: float | None


@dataclass(frozen=True)
class StageChanged:
    item: int
    stage: Stage


@dataclass(frozen=True)
class Progress:
    item: int
    fraction: float | None  # None = indeterminate


@dataclass(frozen=True)
class ItemFinished:
    item: int
    outcome: ItemOutcome


JobEvent = ItemStarted | ItemInfo | StageChanged | Progress | ItemFinished


@dataclass(frozen=True)
class ProcessSpec:
    binary: Binary
    args: tuple[str, ...]
    # Pure parser, called for each stdout line; a returned event is forwarded.
    on_stdout_line: Callable[[str], JobEvent | None] | None = None
    capture_stdout: bool = False  # keep the whole stdout in the result


@dataclass(frozen=True)
class ProcessResult:
    started: bool  # False: the binary is missing or not executable
    exit_code: int
    crashed: bool
    stdout: str = ""  # filled only when capture_stdout was set
    stderr_tail: str = ""  # the end of stderr, shown under "Details"

    @property
    def ok(self) -> bool:
        return self.started and not self.crashed and self.exit_code == 0


@dataclass(frozen=True)
class JobOutcome:
    # Items that reached an end. When `cancelled`, items absent from the map
    # were cancelled or never started.
    items: Mapping[int, ItemOutcome] = field(default_factory=dict)
    cancelled: bool = False
    # Set only when the pipeline itself broke (FailureKind.INTERNAL); items
    # absent from the map were then not completed.
    failure: Failure | None = None


Pipeline = Generator[ProcessSpec | JobEvent, ProcessResult | None, None]
