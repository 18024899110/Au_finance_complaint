# Repository layer — data access objects, one per domain entity
from app.repositories.configuration_repository import ConfigurationRepository  # noqa: F401
from app.repositories.security_repository import SecurityRepository  # noqa: F401
# Services use repositories; repositories never call services
