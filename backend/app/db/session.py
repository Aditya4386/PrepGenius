import ssl

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import settings


def connection_options():
    url = make_url(settings.get_database_url())
    if url.get_backend_name() == "sqlite":
        return {"check_same_thread": False}
    args = {"connect_timeout": 10, "read_timeout": 30, "write_timeout": 30}
    if settings.DATABASE_TLS or (url.host or "").endswith(".tidbcloud.com"):
        args["ssl"] = ssl.create_default_context(cafile=settings.DATABASE_CA)
    return args


engine = create_engine(
    settings.get_database_url(),
    pool_pre_ping=True,
    pool_recycle=1800,
    hide_parameters=True,
    connect_args=connection_options(),
)
SessionLocal = sessionmaker(autoflush=False, bind=engine)


def get_db():
    with SessionLocal() as db:
        yield db


def register_models():
    from app.modules.dashboard import models as dashboard
    from app.modules.interview import models as interview
    from app.modules.learning import models as learning
    from app.modules.profile import models as profile
    from app.modules.resume import models as resume
    from app.modules.roadmap import models as roadmap

    return profile, roadmap, resume, learning, interview, dashboard
