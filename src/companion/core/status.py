"""Lebenszyklus-Zustände eines Moduls."""

from enum import StrEnum


class ModuleStatus(StrEnum):
    STOPPED = "STOPPED"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    RESTART_WAIT = "RESTART_WAIT"
    FAILED = "FAILED"
    STOPPING = "STOPPING"
