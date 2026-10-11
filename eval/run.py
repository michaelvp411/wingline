# SPDX-License-Identifier: AGPL-3.0-or-later
"""Eval entry point (TEST_PLAN §7). The harness lives in wingline.evaluate; flags: --help.

    uv run --directory services/backend python ../../eval/run.py [--smoke] [--fixtures ...]
"""

from wingline.evaluate import main

main()
