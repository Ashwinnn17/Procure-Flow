"""Initial application tables. Checkpoint tables are owned by LangGraph's saver."""
from alembic import op
from sqlalchemy import MetaData, Table, Column, String, Integer, Text, CheckConstraint
metadata = MetaData()
Table('products', metadata, Column('id',String,primary_key=True),Column('data',Text,nullable=False),Column('stock',Integer,nullable=False),Column('internal',Integer,nullable=False),CheckConstraint('stock >= 0 AND internal >= 0'))
Table('budgets',metadata,Column('department',String,primary_key=True),Column('remaining',Integer,nullable=False),CheckConstraint('remaining >= 0'))
Table('requests',metadata,Column('id',String,primary_key=True),Column('owner',String,nullable=False),Column('department',String,nullable=False),Column('version',Integer,nullable=False),Column('status',String,nullable=False),Column('data',Text,nullable=False),Column('updated',String,nullable=False))
Table('audit',metadata,Column('id',Integer,primary_key=True,autoincrement=True),Column('actor',String),Column('request_id',String),Column('event',Text),Column('created',String))
Table('runs',metadata,Column('id',Integer,primary_key=True,autoincrement=True),Column('owner',String),Column('action',String),Column('duration_ms',Integer),Column('success',Integer))


revision='0001'
down_revision=None
branch_labels=None
depends_on=None

def upgrade(): metadata.create_all(bind=op.get_bind())
def downgrade(): metadata.drop_all(bind=op.get_bind())
