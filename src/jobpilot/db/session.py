from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from jobpilot.core.config import get_settings


class Base(DeclarativeBase):
    pass


def _engine_url() -> str:
    url = get_settings().database_url
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("sqlite:///") and ":memory:" not in url:
        path = Path(url.removeprefix("sqlite:///"))
        path.parent.mkdir(parents=True, exist_ok=True)
    return url


_DATABASE_URL = _engine_url()
if _DATABASE_URL.startswith("sqlite"):
    _CONNECT_ARGS = {"check_same_thread": False}
elif _DATABASE_URL.startswith("postgresql+psycopg://"):
    # Supabase's serverless transaction pooler cannot keep prepared statements
    # across transactions, so disable psycopg's automatic preparation.
    _CONNECT_ARGS = {"prepare_threshold": None}
else:
    _CONNECT_ARGS = {}

engine = create_engine(
    _DATABASE_URL,
    pool_pre_ping=True,
    connect_args=_CONNECT_ARGS,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def create_schema() -> None:
    from sqlalchemy import text

    from jobpilot.models.account import TrackedApplication, User  # noqa: F401
    from jobpilot.models.job import Job  # noqa: F401

    Base.metadata.create_all(bind=engine)

    if engine.dialect.name != "postgresql":
        return

    # Keep the application's tables private from Supabase's anon/authenticated
    # API roles, while allowing only the server-side database role to use them.
    table_names = ("users", "tracked_applications", "jobs")
    with engine.begin() as connection:
        # Serialize cold-start setup so simultaneous serverless instances do
        # not race while creating the same policies.
        connection.exec_driver_sql(
            "SELECT pg_advisory_xact_lock(hashtext('jobpilot-schema-security'))"
        )
        for table_name in table_names:
            connection.exec_driver_sql(
                f'ALTER TABLE public."{table_name}" ENABLE ROW LEVEL SECURITY'
            )
            connection.exec_driver_sql(
                f'ALTER TABLE public."{table_name}" FORCE ROW LEVEL SECURITY'
            )
            policy_exists = connection.execute(
                text(
                    "SELECT 1 FROM pg_policies "
                    "WHERE schemaname = 'public' "
                    "AND tablename = :table_name "
                    "AND policyname = 'jobpilot_app_access'"
                ),
                {"table_name": table_name},
            ).first()
            if policy_exists is None:
                connection.exec_driver_sql(
                    f'CREATE POLICY "jobpilot_app_access" '
                    f'ON public."{table_name}" FOR ALL TO jobpilot_app '
                    "USING (true) WITH CHECK (true)"
                )
