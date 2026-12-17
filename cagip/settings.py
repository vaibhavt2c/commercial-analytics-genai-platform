from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DATABASE_URL = os.getenv("CAGIP_DATABASE_URL", f"sqlite:///{ROOT / 'data' / 'cagip.db'}")
SOURCE_DATABASE_URL = os.getenv("CAGIP_SOURCE_DATABASE_URL", "").strip()
DEMO_MODE = os.getenv("CAGIP_DEMO_MODE", "true").lower() == "true"
DEFAULT_ROLE = os.getenv("CAGIP_DEMO_ROLE", "Analyst")
MAX_UPLOAD_MB = int(os.getenv("CAGIP_MAX_UPLOAD_MB", "5"))
