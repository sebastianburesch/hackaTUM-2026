"""BE-01 repository metadata, history, inventory and profile."""

from app.pipeline.step import PipelineStep
from app.steps.repository.history import Fetch, History, Identities, Snapshots
from app.steps.repository.inventory import Inventory
from app.steps.repository.profile import Profile

STEPS: tuple[type[PipelineStep], ...] = (Fetch, Snapshots, History, Identities, Inventory, Profile)
