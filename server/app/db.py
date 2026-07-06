import os

from sqlmodel import Session, SQLModel, create_engine

from .config import DATABASE_PATH

os.makedirs(os.path.dirname(os.path.abspath(DATABASE_PATH)), exist_ok=True)

engine = create_engine(f'sqlite:///{DATABASE_PATH}', connect_args={'check_same_thread': False})


def init_db():
    SQLModel.metadata.create_all(engine)


def get_session():
    with Session(engine) as session:
        yield session
