from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, Numeric
from sqlalchemy.orm import declarative_base

Base = declarative_base()

class Recording(Base):
    __tablename__ = 'recordings'

    id = Column(Integer, primary_key=True)
    title = Column(String (255), nullable=False)
    description = Column(Text)
    original_filename = Column(String(255), nullable=False)
    stored_raw = Column(String(255), nullable=False)
    stored_mp3 = Column(String(255), nullable=False)
    mime = Column(String(100), nullable=False)
    duration_seconds = Column(Numeric(10, 3))
    size_bytes = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)