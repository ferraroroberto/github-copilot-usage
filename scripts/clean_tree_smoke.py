"""A disposable start of the real server, for the clean tree ratchet.

``[clean_tree_ratchet].smoke`` in ``.fleet.toml`` runs this with a free port and a scratch folder. It is the
``python -m app`` start path under ``isolated_machine``: no Copilot log, config.json, .env, token, runtime
data or app password of this PC is read or written, and outbound connections are blocked. The ratchet stops
the process once ``/health`` has answered.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from design_review_synthetic import isolated_machine

from app import __main__ as server
from app.health_check_run import block_network


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True, help="a free loopback port")
    parser.add_argument("--data-dir", type=Path, required=True, help="an empty scratch folder")
    args = parser.parse_args()

    with isolated_machine(args.data_dir):
        block_network()
        sys.argv = ["app", "--port", str(args.port)]
        server.main()


if __name__ == "__main__":
    main()
