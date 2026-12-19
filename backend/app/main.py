from fastapi import FastAPI

app = FastAPI(
    title="SecureRAG API",
    description="Permission-Aware Multi-Tenant RAG SaaS",
    version="0.1.0"
)

@app.get("/")
def root():
    return {
        "message": "SecureRAG API is running"
    }