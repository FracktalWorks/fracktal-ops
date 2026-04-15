from fastapi import FastAPI


app = FastAPI()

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
        port=8000,
        reload=True
    )