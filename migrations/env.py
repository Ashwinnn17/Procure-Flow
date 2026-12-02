from alembic import context
from app.store import metadata, engine_for, database_url
if context.is_offline_mode():
    context.configure(url=database_url(),target_metadata=metadata,literal_binds=True)
    with context.begin_transaction(): context.run_migrations()
else:
    with engine_for(database_url()).connect() as connection:
        context.configure(connection=connection,target_metadata=metadata)
        with context.begin_transaction(): context.run_migrations()
