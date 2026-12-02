"""Portable startup: psycopg async connections require a Selector loop on Windows."""
import asyncio
import logging
import uvicorn

def main():
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(name)s %(message)s')
    server=uvicorn.Server(uvicorn.Config('app.main:app',host='127.0.0.1',port=8000,loop='asyncio'))
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(server.serve())

if __name__=='__main__': main()
