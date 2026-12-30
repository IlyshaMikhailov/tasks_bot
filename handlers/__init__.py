from .common import router as common_router
from .owner import router as owner_router
from .spamblock import router as spamblock_router
from .tasks import router as tasks_router

__all__ = ["common_router", "owner_router", "spamblock_router", "tasks_router"]
