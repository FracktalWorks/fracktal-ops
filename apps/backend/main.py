from dotenv import load_dotenv
load_dotenv()

from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from prisma import Prisma
from app.api.routes import upload

logger = logging.getLogger("uvicorn")
db = Prisma()

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await db.connect()
        logger.info("Successfully connected with database")
    except Exception as e:
        logger.error(f"Failed to connect to database: {e}")
    yield
    if db.is_connected():
        await db.disconnect()

app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Adjust this in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(upload.router, prefix="/api/files", tags=["files"])

def main():
    print("Hello from Backend")

@app.get("/")
async def root():
    return {"message": "Hello, The backend successfully connected with database"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8001,
        reload=True
    )