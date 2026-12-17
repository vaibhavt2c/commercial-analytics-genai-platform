from __future__ import annotations

import argparse

from cagip.synthetic import seed_database


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed CAGIP's local synthetic commercial dataset.")
    parser.add_argument("--force", action="store_true", help="Replace the existing demo datasets.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42).")
    args = parser.parse_args()
    counts = seed_database(force=args.force, seed=args.seed)
    print("Synthetic dataset ready:")
    for dataset, count in counts.items():
        print(f"  {dataset}: {count:,} rows")


if __name__ == "__main__":
    main()
