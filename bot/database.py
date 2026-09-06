from sqlalchemy import create_engine, Column, Integer, String, DateTime, Boolean, ForeignKey, Text
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from datetime import datetime
from config import DB_PATH

engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
Base = declarative_base()


class Member(Base):
    __tablename__ = "members"
    id             = Column(Integer, primary_key=True, index=True)
    name           = Column(String, nullable=False)
    surname        = Column(String, nullable=False)
    phone          = Column(String, unique=True, nullable=False)
    telegram_id    = Column(String, unique=True, nullable=True)
    whatsapp_number= Column(String, unique=True, nullable=True)
    gates          = Column(String, default="gate_se")   # comma-separated gate IDs
    active         = Column(Boolean, default=True)
    created_at     = Column(DateTime, default=datetime.utcnow)
    logs           = relationship("AccessLog", back_populates="member")


class AccessLog(Base):
    __tablename__ = "access_logs"
    id           = Column(Integer, primary_key=True, index=True)
    member_id    = Column(Integer, ForeignKey("members.id"), nullable=True)
    member       = relationship("Member", back_populates="logs")
    identifier   = Column(String)          # telegram_id or phone used
    gate_id      = Column(String)
    gate_name    = Column(String)
    raw_command  = Column(String)
    success      = Column(Boolean)
    ack_received = Column(Boolean, default=False)
    channel      = Column(String)          # "telegram" / "whatsapp"
    timestamp    = Column(DateTime, default=datetime.utcnow)
    note         = Column(Text, nullable=True)


def init_db():
    Base.metadata.create_all(engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
