from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, text


def test_migrations_upgrade_and_downgrade(alembic_config: Config, engine: Engine) -> None:
    command.upgrade(alembic_config, "head")
    head = ScriptDirectory.from_config(alembic_config).get_current_head()
    with engine.connect() as conn:
        current = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert current == head

    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
