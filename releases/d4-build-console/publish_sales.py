"""Release the two sales dashboard files with the existing locked D4 publisher."""
import hashlib
import importlib.util
import sys
from pathlib import Path

PRIOR = Path('/var/lib/fs-navigation-staging/d4-dashboard-3h-20261203/publish.py')
if hashlib.sha256(PRIOR.read_bytes()).hexdigest() != '209500c71532df53644cee76d84b3b5b2d53e480d0feeb45471d0e9d1b358179':
    raise RuntimeError('D4 dashboard publisher changed')
spec = importlib.util.spec_from_file_location('d4_release', PRIOR)
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)
publisher.here = Path(__file__).resolve().parent
publisher.backup = Path('/var/backups/fs-navigation-20261006/d4-completed-sales-20261209')
publisher.targets = {
    'index.html': ('/var/www/dashboard/modules/arpg/d4-build/index.html',
                   'd5c71376acea32ccc62f61dc480b20c089833f956a95f98aa015b5ac67be69db'),
    'reconcile.py': ('/opt/d4-build-console/reconcile.py',
                     'cea393e2abd0ce66e8063d4c2a534e4b40a85969dd67acd678893f942956db3d'),
}
if __name__ == '__main__':
    publisher.main(sys.argv[1],sys.argv[2] if len(sys.argv)>2 else None)
