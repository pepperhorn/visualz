"""Bind the dedicated Visualz lineage to its checked credentials before certbot runs."""

import configparser
from io import StringIO
import os
from pathlib import Path
import sys
import tempfile


def main():
    path, credentials = map(Path, sys.argv[1:])
    if not path.exists():
        return
    temporary = None
    try:
        config = configparser.ConfigParser(interpolation=None)
        config.read_string('[lineage]\n' + path.read_text())
        config.set('renewalparams', 'authenticator', 'dns-cloudflare')
        config.set('renewalparams', 'dns_cloudflare_credentials', str(credentials))
        output = StringIO()
        config.write(output)
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as staged:
            temporary = Path(staged.name)
            staged.write(output.getvalue().removeprefix('[lineage]\n'))
        os.replace(temporary, path)
    except (OSError, UnicodeError, configparser.Error):
        sys.exit('visualz: cannot configure the Visualz certificate lineage')
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
