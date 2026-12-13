"""Import real operator answers from chats as AI learning examples.

Usage (inside backend, with the project venv):
    python -m scripts.import_dialog_training --dry-run
    python -m scripts.import_dialog_training --department 5 --approve
"""

from __future__ import annotations

import argparse
import asyncio
import json

from app.ai.training import import_dialog_examples
from app.db import SessionLocal


async def _run(args: argparse.Namespace) -> None:
    async with SessionLocal() as session:
        stats = await import_dialog_examples(
            session,
            department_id=args.department,
            approve=args.approve,
            limit_examples=args.limit,
            dry_run=args.dry_run,
        )
    print(json.dumps(stats.as_dict(), ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--department", type=int, default=None, help="ID отдела")
    parser.add_argument(
        "--approve",
        action="store_true",
        help="Сразу одобрить примеры (иначе попадут в очередь проверки)",
    )
    parser.add_argument("--limit", type=int, default=3000, help="Максимум примеров")
    parser.add_argument(
        "--dry-run", action="store_true", help="Только посчитать, ничего не записывать"
    )
    asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    main()
