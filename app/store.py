import json
import os
from functools import lru_cache
from sqlalchemy import create_engine, text, MetaData, Table, Column, String, Integer, Text, CheckConstraint
from dotenv import load_dotenv
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env')
POLICIES = json.loads((ROOT / 'data/policies.json').read_text(encoding='utf-8'))
APPROVED_SUPPLIERS = {'Northstar IT', 'Circuit Supply'}

def now():
    return datetime.now(timezone.utc).isoformat()

metadata = MetaData()
Table('creation_operations', metadata, Column('owner',String,primary_key=True),Column('operation',String,primary_key=True),Column('idem_key',String,primary_key=True),Column('payload_hash',String,nullable=False),Column('response',Text),Column('created',String,nullable=False))
Table('products', metadata, Column('id',String,primary_key=True),Column('data',Text,nullable=False),Column('stock',Integer,nullable=False),Column('internal',Integer,nullable=False),CheckConstraint('stock >= 0 AND internal >= 0'))
Table('budgets',metadata,Column('department',String,primary_key=True),Column('remaining',Integer,nullable=False),CheckConstraint('remaining >= 0'))
Table('requests',metadata,Column('id',String,primary_key=True),Column('owner',String,nullable=False),Column('department',String,nullable=False),Column('version',Integer,nullable=False),Column('status',String,nullable=False),Column('data',Text,nullable=False),Column('updated',String,nullable=False))
Table('audit',metadata,Column('id',Integer,primary_key=True,autoincrement=True),Column('actor',String),Column('request_id',String),Column('event',Text),Column('created',String))
Table('runs',metadata,Column('id',Integer,primary_key=True,autoincrement=True),Column('owner',String),Column('action',String),Column('duration_ms',Integer),Column('success',Integer))

def database_url():
    return os.getenv('DATABASE_URL', 'sqlite:///' + str(ROOT/'data/procureflow.sqlite3'))

@lru_cache(maxsize=4)
def engine_for(url):
    options={'connect_args':{'timeout':15,'check_same_thread':False}} if url.startswith('sqlite') else {'pool_pre_ping':True}
    return create_engine(url,**options)

class Connection:
    """Small parameter-binding adapter shared by SQLite tests and PostgreSQL."""
    def __init__(self, connection): self.connection=connection
    def execute(self, sql, params=()):
        if sql=='BEGIN IMMEDIATE':
            if self.connection.dialect.name=='postgresql':
                # Serialize short write transactions across processes for this MVP.
                return self.connection.execute(text('SELECT pg_advisory_xact_lock(7132026)')).mappings()
            return self.connection.execute(text(sql)).mappings()
        if 'INSERT OR IGNORE' in sql:
            sql=sql.replace('INSERT OR IGNORE','INSERT')+' ON CONFLICT DO NOTHING'
        if 'INSERT OR REPLACE INTO requests' in sql:
            sql=sql.replace('INSERT OR REPLACE','INSERT')+' ON CONFLICT(id) DO UPDATE SET owner=excluded.owner, department=excluded.department, version=excluded.version, status=excluded.status, data=excluded.data, updated=excluded.updated'
        for i in range(len(params)):
            sql=sql.replace('?',f':p{i}',1)
        return self.connection.execute(text(sql),{f'p{i}':v for i,v in enumerate(params)}).mappings()

@contextmanager
def db():
    with engine_for(database_url()).connect() as connection:
        try:
            yield Connection(connection)
            connection.commit()
        except Exception:
            connection.rollback()
            raise

def init_db():
    # Schema changes are owned by Alembic; never silently migrate on service boot.
    with db() as con:
        con.execute("INSERT OR IGNORE INTO budgets VALUES ('Engineering', 1500000)")
        con.execute("INSERT OR IGNORE INTO budgets VALUES ('Design', 900000)")
        products = [
            ('LP-101','Atlas 14','laptop',48000,16,512,False,5,12,2,'Northstar IT'),
            ('LP-102','Atlas Pro 14','laptop',68000,32,1024,False,3,8,0,'Circuit Supply'),
            ('LP-103','Canvas Studio 16','laptop',96000,32,1024,True,7,6,1,'Northstar IT'),
            ('LP-104','Everyday 14','laptop',34000,8,256,False,4,20,3,'Circuit Supply'),
            ('LP-105','BudgetBook X','laptop',25000,16,512,False,2,30,0,'Unverified Outlet'),
            ('MN-201','View 24 IPS','monitor',12500,0,0,False,3,25,4,'Northstar IT'),
            ('MN-202','View 27 QHD','monitor',23000,0,0,False,5,12,0,'Circuit Supply'),
            ('KB-301','Type Compact','keyboard',1800,0,0,False,2,40,5,'Circuit Supply'),
            ('KB-302','Type Mechanical','keyboard',4500,0,0,False,4,15,0,'Northstar IT'),
            ('MS-401','Point Wireless','mouse',900,0,0,False,2,40,5,'Circuit Supply'),
            ('MS-402','Point Ergo','mouse',2400,0,0,False,3,20,0,'Northstar IT'),
            ('DK-501','Connect USB-C','dock',6500,0,0,False,4,15,1,'Northstar IT'),
            ('DK-502','Connect Pro','dock',11500,0,0,False,6,10,0,'Circuit Supply'),
        ]
        for pid,name,cat,price,ram,ssd,gpu,days,stock,internal,supplier in products:
            data = dict(id=pid,name=name,category=cat,price=price,ram=ram,ssd=ssd,gpu=gpu,lead_days=days,supplier=supplier)
            con.execute('INSERT OR IGNORE INTO products VALUES (?,?,?,?)', (pid,json.dumps(data),stock,internal))

def catalogue(con):
    return [dict(**json.loads(r['data']), stock=r['stock'], internal=r['internal']) for r in con.execute('SELECT * FROM products ORDER BY id')]

def decode(row):
    if row is None:
        return None
    out = dict(row)
    out['data'] = json.loads(out['data'])
    return out

def get_request(con, rid):
    return decode(con.execute('SELECT * FROM requests WHERE id=?', (rid,)).fetchone())

def save_request(con, req):
    req['updated'] = now()
    con.execute('INSERT OR REPLACE INTO requests VALUES (?,?,?,?,?,?,?)',
                (req['id'],req['owner'],req['department'],req['version'],req['status'],json.dumps(req['data']),req['updated']))

def audit(con, actor, rid, event):
    con.execute('INSERT INTO audit(actor,request_id,event,created) VALUES (?,?,?,?)', (actor,rid,event,now()))
