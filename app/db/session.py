# Import the tool that turns a generator function into a "with" block
from contextlib import contextmanager

# Import the function that creates the connection to the database
from sqlalchemy import create_engine

# Import the tool that creates database sessions (a session is one "conversation" with the database)
from sqlalchemy.orm import sessionmaker

# Import our settings object, which holds the database URL from the .env file
from app.core.config import settings


# Create the engine: the main connection point between our app and PostgreSQL
engine = create_engine(
    # The database address, read from our settings
    settings.database_url,
    # Before using a connection, test it first and replace it if it has gone stale
    pool_pre_ping=True,
)

# Create a factory that makes new database sessions whenever we call SessionLocal()
SessionLocal = sessionmaker(
    # Connect every session to the engine we created above
    bind=engine,
    # Don't send changes to the database automatically before each query
    autoflush=False,
    # Don't save changes automatically, we call commit() ourselves
    autocommit=False,
)


# A FastAPI dependency that gives each request its own database session
def get_db():
    # Open a new session
    db = SessionLocal()
    # Try block: the part where the endpoint uses the session
    try:
        # Hand the session to the endpoint, and pause here until it's done
        yield db
    # Finally block: this always runs, even if the endpoint raised an error
    finally:
        # Close the session so the connection goes back to the pool
        db.close()


# A helper for code that runs outside a web request, such as background jobs.
# "with session_scope() as db:" opens a session and always closes it afterwards.
@contextmanager
def session_scope():
    # Open a new session
    db = SessionLocal()
    try:
        # Hand the session to the caller
        yield db
    finally:
        # Close it even if the caller raised an error
        db.close()
