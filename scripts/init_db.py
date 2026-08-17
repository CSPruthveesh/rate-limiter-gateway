import asyncio
import os
import sys

# Add project root directory to python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from sqlalchemy import select
from src.db.database import engine, async_session_factory
from src.db.models import Base, Tier, APIKey
from src.services.key_authenticator import APIKeyAuthenticator


async def seed_database():
    """
    Initialize PostgreSQL database schema and seed default rate limit tiers
    and test API keys for local development and integration tests.
    """
    print("[DB Init] Connecting to PostgreSQL control plane...")

    # Step 1: Execute DDL creation for tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("[DB Init] Schema tables created successfully.")

    async with async_session_factory() as session:
        # Step 2: Seed Default Quota Tiers
        default_tiers = [
            {"name": "Free", "capacity": 10, "refill_rate": 10.0 / 60.0, "window_seconds": 60},
            {"name": "Pro", "capacity": 1000, "refill_rate": 1000.0 / 60.0, "window_seconds": 60},
            {"name": "Enterprise", "capacity": 10000, "refill_rate": 10000.0 / 60.0, "window_seconds": 60},
        ]

        tier_objs = {}
        for t_data in default_tiers:
            stmt = select(Tier).where(Tier.name == t_data["name"])
            res = await session.execute(stmt)
            existing_tier = res.scalar_one_or_none()

            if not existing_tier:
                tier = Tier(
                    name=t_data["name"],
                    capacity=t_data["capacity"],
                    refill_rate=t_data["refill_rate"],
                    window_seconds=t_data["window_seconds"]
                )
                session.add(tier)
                await session.flush()
                tier_objs[t_data["name"]] = tier
                print(f"[DB Init] Created Tier: {t_data['name']} (Cap: {t_data['capacity']}, Refill: {t_data['refill_rate']:.4f}/s)")
            else:
                tier_objs[t_data["name"]] = existing_tier
                print(f"[DB Init] Existing Tier found: {t_data['name']}")

        # Step 3: Provision Dev API Keys
        test_keys = [
            ("test_key_free", "Free", "Dev User (Free)"),
            ("test_key_pro", "Pro", "Dev User (Pro)"),
            ("test_key_enterprise", "Enterprise", "Dev User (Enterprise)"),
        ]

        print("\n" + "=" * 60)
        print("[KEYS] PROVISIONED DEV API KEYS FOR TESTING")
        print("=" * 60)


        for raw_key, tier_name, owner in test_keys:
            key_hash = APIKeyAuthenticator.hash_key(raw_key)
            stmt = select(APIKey).where(APIKey.key_hash == key_hash)
            res = await session.execute(stmt)
            existing_key = res.scalar_one_or_none()

            if not existing_key:
                tier_obj = tier_objs[tier_name]
                api_key = APIKey(
                    key_hash=key_hash,
                    owner_name=owner,
                    tier_id=tier_obj.id,
                    is_active=True
                )
                session.add(api_key)
                print(f"  Header: X-API-Key: {raw_key}")
                print(f"  Owner:  {owner}")
                print(f"  Tier:   {tier_name} ({tier_obj.capacity} req / {tier_obj.window_seconds}s)")
                print(f"  Hash:   {key_hash[:16]}...")
                print("-" * 60)
            else:
                print(f"  Existing Key: {raw_key} ({owner})")

        await session.commit()

    await engine.dispose()
    print("[DB Init] Database initialization complete!\n")


if __name__ == "__main__":
    asyncio.run(seed_database())
