from fastapi import FastAPI

from src.routes import notes, tags, auth, users

app = FastAPI()

app.include_router(auth.router, prefix='/api')
app.include_router(tags.router, prefix='/api')
app.include_router(notes.router, prefix='/api')
app.include_router(users.router, prefix='/api')