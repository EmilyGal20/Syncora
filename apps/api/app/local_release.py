"""Record a local release in the local production database. Not a public deploy."""

import asyncio
import sys
from datetime import UTC, datetime

from sqlalchemy import select

from .database import Base, SessionLocal, engine
from .models import ReleaseRecord
from .release_policy import parse_version, valid_sha


async def main() -> None:
    version, sha, title = sys.argv[1], sys.argv[2], sys.argv[3]
    parse_version(version)
    if not valid_sha(sha):
        raise SystemExit("Commit SHA must be 40 hex characters")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with SessionLocal() as db:
        existing = await db.scalar(select(ReleaseRecord).where(ReleaseRecord.version == version))
        if existing:
            raise SystemExit(f"Version {version} already exists")
        previous = (await db.scalars(select(ReleaseRecord).where(ReleaseRecord.status == "published"))).all()
        for item in previous:
            item.status = "rolled_back"
        db.add(
            ReleaseRecord(
                version=version,
                title=title[:200],
                notes="Published from the local Git commit. GitHub did not verify this release.",
                release_type="patch",
                origin="local",
                status="published",
                commit_sha=sha.lower(),
                approved_sha=sha.lower(),
                published_at=datetime.now(UTC),
                created_by="local-operator",
            )
        )
        await db.commit()


if __name__ == "__main__":
    asyncio.run(main())
