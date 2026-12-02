"""Run with python -m visualz.recorder; independent of the visuals process."""

import argparse
from functools import partial
from aiohttp import web

from .api import create_app
from .drives import USBDrive
from .capture import NativeCapture
from .service import Recorder
from .sim import SimCapture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5212)
    parser.add_argument("--device", default="visualz_capture")
    parser.add_argument("--channels", type=int)
    parser.add_argument("--rate", type=int)
    parser.add_argument(
        "--record-dir",
        required=True,
        help="Existing directory on an explicitly selected mounted USB drive",
    )
    parser.add_argument(
        "--simulate", action="store_true", help="Simulated capture; USB rules still apply"
    )
    parser.add_argument("--expected-uuid", help="Require this USB filesystem UUID on every take")
    args = parser.parse_args()
    if args.simulate:
        source = SimCapture(args.channels or 18, args.rate or 48000)
    else:
        source = NativeCapture(args.device, args.channels, args.rate)
    recorder = Recorder(
        source, args.record_dir, drive_factory=partial(USBDrive, expected_uuid=args.expected_uuid)
    )
    recorder.start_capture()
    web.run_app(create_app(recorder), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
