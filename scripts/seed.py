"""Create demo users (one per role) and index the sample documents.

Run it after the database is migrated:

    uv run python -m scripts.seed                 # on your machine
    docker compose exec api python -m scripts.seed   # inside Docker

Safe to run more than once: existing users and documents are left alone.
Set SEED_PASSWORD to choose the demo password. It is required when
ENVIRONMENT=production, so demo accounts never get a well-known password.
"""

import argparse
import hashlib
import logging
import os
import sys

from sqlalchemy import select

from app.core.cache import bump_corpus_version
from app.core.config import settings
from app.core.permissions import allowed_categories
from app.core.providers import get_embedder, get_storage, get_vector_store
from app.core.redis import get_redis
from app.core.roles import UserRole
from app.core.security import hash_password
from app.db.models import Document, User
from app.db.session import SessionLocal
from app.evaluation.dataset import DEFAULT_DOCS_DIR, load_corpus
from app.ingestion.pipeline import ingest_document


logger = logging.getLogger("seed")

DEFAULT_PASSWORD = "VaultIQ-demo-2026"

MIME_TYPES = {".md": "text/markdown", ".txt": "text/plain"}


def seed_users(db, password: str, *, reset_passwords: bool = False) -> dict[str, User]:
    """One account per role, named after the role: executive@example.com.

    Existing users keep their password unless reset_passwords is True.
    """

    users: dict[str, User] = {}

    for role in UserRole:
        email = f"{role.value}@example.com"
        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()

        if user is None:
            user = User(email=email, password_hash=hash_password(password), role=role.value)
            db.add(user)
            db.flush()
            logger.info("Created user %s (%s)", email, role.value)
        elif reset_passwords:
            user.password_hash = hash_password(password)
            user.is_active = True
            logger.info("Reset password for %s", email)
        else:
            logger.info("User %s already exists", email)

        users[role.value] = user

    db.commit()
    return users


def seed_documents(db, uploader: User, *, reindex: bool = False) -> int:
    """Store and index each sample document that is not already present.

    "Present" is decided from Postgres, which cannot tell whether the vectors
    still exist in Qdrant (for example after its volume was deleted). Pass
    reindex=True to rebuild the vectors of documents that are already there.
    Returns how many documents were indexed or re-indexed.
    """

    storage = get_storage()
    embedder = get_embedder()
    vector_store = get_vector_store()
    vector_store.ensure_collection(embedder.dimension)

    added = 0

    for item in load_corpus(DEFAULT_DOCS_DIR):
        data = item.path.read_bytes()
        content_hash = hashlib.sha256(data).hexdigest()

        existing = db.execute(
            select(Document).where(
                Document.content_hash == content_hash,
                Document.category == item.category.value,
                Document.is_active.is_(True),
            )
        ).scalar_one_or_none()

        if existing is not None and not reindex:
            logger.info("Document %s already indexed", item.filename)
            continue

        if existing is not None:
            document = existing
        else:
            mime_type = MIME_TYPES.get(item.path.suffix.lower(), "text/plain")
            key = f"seed/{item.category.value}/{content_hash[:12]}-{item.filename}"
            storage.save(key, data, mime_type)

            document = Document(
                title=item.title,
                category=item.category.value,
                storage_key=key,
                original_filename=item.filename,
                mime_type=mime_type,
                file_size_bytes=len(data),
                uploaded_by_id=uploader.id,
                content_hash=content_hash,
            )
            db.add(document)
            db.commit()

        ingest_document(
            db,
            document.id,
            storage=storage,
            embedder=embedder,
            vector_store=vector_store,
        )
        db.refresh(document)

        logger.info(
            "Indexed %s -> %s (%s chunks, %s)",
            item.filename,
            item.category.value,
            document.chunk_count,
            document.ingestion_status,
        )
        added += 1

    return added


def resolve_password(environ, *, production: bool) -> str | None:
    """The demo password: SEED_PASSWORD, or the default outside production.

    Docker Compose passes an unset variable as an empty string, so blank counts
    as missing. Otherwise the accounts would be created with no password.
    Returns None when production has no password set.
    """

    password = (environ.get("SEED_PASSWORD") or "").strip()

    if password:
        return password

    return None if production else DEFAULT_PASSWORD


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed demo users and sample documents.")
    parser.add_argument("--users-only", action="store_true", help="skip document indexing")
    parser.add_argument(
        "--reindex",
        action="store_true",
        help="rebuild the search index for sample documents that already exist",
    )
    parser.add_argument(
        "--reset-passwords",
        action="store_true",
        help="set the demo password on demo users that already exist",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    password = resolve_password(os.environ, production=settings.environment == "production")

    if password is None:
        logger.error("Set SEED_PASSWORD before seeding a production database.")
        return 1

    with SessionLocal() as db:
        users = seed_users(db, password, reset_passwords=args.reset_passwords)

        if not args.users_only:
            added = seed_documents(db, users[UserRole.EXECUTIVE.value], reindex=args.reindex)

            # Cached answers may predate these documents.
            if added:
                try:
                    bump_corpus_version(get_redis())
                except Exception:
                    logger.warning("Could not clear the answer cache", exc_info=True)

    print()
    print("Demo accounts (password shown once):")

    for role in UserRole:
        print(f"  {role.value}@example.com")

    print(f"  password: {password}")
    print("Categories each role can read:")

    for role in UserRole:
        names = ", ".join(c.value for c in allowed_categories(role.value))
        print(f"  {role.value:<10} {names}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
