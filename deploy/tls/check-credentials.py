"""Reject malformed token files without exposing their contents to ConfigObj."""

from pathlib import Path
import re
import sys


def main():
    try:
        lines = [line.strip() for line in Path(sys.argv[1]).read_text().splitlines()
                 if line.strip() and not line.lstrip().startswith('#')]
        valid = len(lines) == 1 and re.fullmatch(
            r'dns_cloudflare_api_token[ \t]*=[ \t]*[A-Za-z0-9_-]+', lines[0])
    except (OSError, UnicodeError):
        valid = False
    if not valid:
        sys.exit('visualz install: invalid Cloudflare credentials format')


if __name__ == '__main__':
    main()
