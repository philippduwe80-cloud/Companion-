from enum import Enum


class ModuleStatus(str, Enum):
    STOPPED = "STOPPED"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    RESTART_WAIT = "RESTART_WAIT"
    FAILED = "FAILED"
    STOPPING = "STOPPING"
