"""GET-only smoke check of the configured live service; no interpretation calls."""
import os
import sys
import httpx
from app.auth import users
from app.store import ROOT  # Load server configuration without exposing credentials.

def main():
    if '--database-only' in sys.argv:
        from sqlalchemy import text
        from app.store import engine_for, database_url
        assert database_url().startswith('postgresql'), 'Expected configured PostgreSQL'
        with engine_for(database_url()).connect() as con:
            con.execute(text('SET TRANSACTION READ ONLY'))
            row = con.execute(text('SELECT id, status, version FROM requests WHERE id=:rid'), {'rid':'PR-2A76BE48'}).mappings().one()
            assert row['status'] == 'submitted' and row['version'] == 1
            print(row['id'], 'submitted, version 1; PostgreSQL read-only transaction passed')
            con.rollback()
        return
    with httpx.Client(base_url=os.getenv('BACKEND_URL', 'http://127.0.0.1:8000'),
                      timeout=30, trust_env=False) as client:
        secret, _ = users()[0]
        headers = {'Authorization': 'Bearer ' + secret}
        for path in ['/health', '/api/me', '/api/catalogue', '/api/policies', '/api/budget', '/api/requests', '/api/activity', '/api/metrics']:
            response = client.get(path, headers=headers)
            response.raise_for_status()
            print(path, response.status_code)
        response = client.get('/api/requests/PR-2A76BE48', headers=headers)
        response.raise_for_status()
        req = response.json()
        assert req['version'] == 1 and req['status'] == 'submitted', 'Preserved request differs from expected baseline'
        print(req['id'], 'submitted, version 1; GET-only check passed')

if __name__ == '__main__':
    main()
