from typing import Annotated

from pydantic import StringConstraints

# e.g. "bom.extract", "plan.decompose", "research.component"
CAPABILITY_PATTERN = r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$"
Capability = Annotated[str, StringConstraints(pattern=CAPABILITY_PATTERN)]
