"""Sanitized evidence and explicitly authorized disposable PostgreSQL isolation."""
import hashlib
import json
import os
import subprocess
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from app.store import ROOT, database_url, metadata


def evidence(kind):
    sources=sorted({p for pattern in ['app/*.py','scripts/*.py','data/*.json','frontend/e2e-live/*.mjs'] for p in ROOT.glob(pattern)})
    digest=hashlib.sha256()
    for path in sources:
        digest.update(str(path.relative_to(ROOT)).replace('\\','/').encode()); digest.update(path.read_bytes())
    return dict(kind=kind, date=datetime.now(ZoneInfo('Asia/Kolkata')).isoformat(),
                commit=subprocess.check_output(['git','rev-parse','HEAD'], cwd=ROOT, text=True).strip(),
                working_tree_dirty=bool(subprocess.check_output(['git','status','--porcelain'], cwd=ROOT, text=True).strip()),
                source_sha256=digest.hexdigest(),
                provider=os.getenv('LLM_MODE','demo'), model=os.getenv('LLM_MODEL') if os.getenv('LLM_MODE') != 'demo' else None,
                retrieval_mode=os.getenv('RETRIEVAL_MODE','local'),
                database_mode='not accessed', provider_token_usage='unavailable')


def safe_error(exc):
    # Never serialize exception strings: connection URLs/keys/provider bodies can occur there.
    result = {'error_type':type(exc).__name__}
    cause = exc
    while cause.__cause__ is not None: cause = cause.__cause__
    result['cause_type'] = type(cause).__name__
    if isinstance(cause, httpx.HTTPStatusError): result['http_status'] = cause.response.status_code
    if isinstance(exc, (ValueError, AssertionError)) and exc.args:
        # Only callers' fixed assertion labels are emitted by runners, not arbitrary errors.
        result['error_code'] = 'validation_failed'
    return result


def write_report(path, report):
    target = Path(path); target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    print(json.dumps(report, indent=2, ensure_ascii=False))


def require_live():
    provider = os.getenv('LLM_MODE')
    if provider not in ('gemini','groq') or not os.getenv('LLM_MODEL'):
        raise ValueError('Configured Gemini/Groq model required')
    if not os.getenv('GEMINI_API_KEY' if provider == 'gemini' else 'GROQ_API_KEY'):
        raise ValueError('Configured provider credential required')
    if os.getenv('RETRIEVAL_MODE') != 'elasticsearch':
        raise ValueError('Real Elasticsearch retrieval required')


def fingerprint(engine):
    """Read only application records; publish only whether they remained identical."""
    digest = hashlib.sha256()
    with engine.connect() as con:
        for table in sorted(set(metadata.tables) | {'checkpoints','checkpoint_blobs','checkpoint_writes','checkpoint_migrations'}):
            exists = con.execute(text('SELECT to_regclass(:name)'), {'name':table}).scalar()
            if exists:
                rows = con.execute(text(f'SELECT * FROM "{table}"')).mappings()
                values = sorted(json.dumps(dict(r), sort_keys=True, default=str) for r in rows)
                digest.update(json.dumps([table,values]).encode())
    return digest.hexdigest()


@contextmanager
def isolated_postgres(authorized=False):
    """A fresh random search_path used by BOTH SQLAlchemy and psycopg checkpointers.

    No existing namespace is accepted, seeded, migrated, or dropped. CREATE failure
    leaves the normal database untouched; callers must not fall back to SQLite.
    """
    if not authorized: raise ValueError('Explicit --allow-create-test-schema is required')
    original = database_url()
    parsed = make_url(original)
    if parsed.get_backend_name() != 'postgresql': raise ValueError('Configured DATABASE_URL must be PostgreSQL')
    schema = 'pf_validation_'+uuid.uuid4().hex
    admin = create_engine(original)
    before = fingerprint(admin)
    created = False
    old = os.environ.get('DATABASE_URL')
    report = {'database_mode':'PostgreSQL isolated schema', 'schema':schema, 'application_records_preserved':None, 'cleaned_up':False}
    try:
        with admin.begin() as con:
            con.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        # Explicit schema only, no public fallback; applies to every new connection.
        url = parsed.set(drivername='postgresql+psycopg').update_query_dict({'options':f'-csearch_path={schema}'})
        isolated = url.render_as_string(hide_password=False)
        probe = create_engine(isolated)
        try:
            with probe.connect() as con:
                if con.execute(text('SELECT current_schema()')).scalar() != schema:
                    raise ValueError('Unable to establish isolated search_path')
                if con.execute(text('SELECT count(*) FROM information_schema.tables WHERE table_schema=:schema'), {'schema':schema}).scalar() != 0:
                    raise ValueError('Validation schema must be empty')
        finally: probe.dispose()
        os.environ['DATABASE_URL'] = isolated
        yield report
    finally:
        if old is None: os.environ.pop('DATABASE_URL',None)
        else: os.environ['DATABASE_URL'] = old
        if created:
            with admin.begin() as con: con.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            report['cleaned_up'] = True
        report['application_records_preserved'] = fingerprint(admin) == before
        admin.dispose()
        if report['application_records_preserved'] is False:
            raise AssertionError('Application records changed during validation (possibly concurrent activity)')
