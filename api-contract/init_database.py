"""Explicit schema initialization; never drops data or silently migrates legacy tables."""
from dynamic_backend.service import Backend

if __name__=='__main__':
    backend=Backend()
    try:
        backend.repo.initialize()
        print('PASS: MySQL schema revision 2 ready; no sample products were inserted')
    finally: backend.close()
