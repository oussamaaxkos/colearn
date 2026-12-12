from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from db import connect, init_db


init_db()
app = FastAPI()

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

class CourseIn(BaseModel):
    title: str

@app.get("/health")
def health():
    return {"status":"ok"}

@app.post("/courses")
def create_course(course: CourseIn):
    with connect() as conn:
        return conn.execute(
            "INSERT INTO courses (title) VALUES (%s) RETURNING id, title",
            (course.title,),
        ).fetchone()

@app.get("/courses")
def list_courses():
    with connect() as conn:
        return conn.execute("SELECT id, title FROM courses").fetchall()



if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)