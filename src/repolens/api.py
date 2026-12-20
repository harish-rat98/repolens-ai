
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, HttpUrl

from .agent import analyze_repository


app = FastAPI(
    title="RepoLens AI",
    description="AI-powered GitHub repository analysis and engineering review",
    version="0.2.0",
)


class AnalysisRequest(BaseModel):

    repo_url: HttpUrl

    question: str = Field(
        min_length=5,
        max_length=2000
    )

    generate_project: bool = False


@app.get("/")
async def root():
    return {
        "application": "RepoLens AI",
        "status": "running",
        "version": "0.2.0"
    }


@app.get("/health")
async def health():
    return {"status": "healthy"}


@app.post("/analyze")
async def analyze(request: AnalysisRequest):

    try:

        result = await analyze_repository(
            repo_url=str(request.repo_url),
            question=request.question,
            generate_project=request.generate_project
        )

        return {
            "status": "success",
            "repository_url": result["repository_url"],
            "report": result["report"],
            "analysis": result["analysis"],
            "engineering_review": result["engineering_review"],
            "project_proposal": result["project_proposal"],
            "project_generation_requested": (
                result["project_generation_requested"]
            )
        }

    except ValueError as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

    except Exception as exc:

        import traceback

        print("\n========== FULL BACKEND ERROR ==========")
        traceback.print_exception(exc)

        if isinstance(exc, BaseExceptionGroup):
            for i, sub_exc in enumerate(exc.exceptions):
                print(f"\n--- Nested exception {i + 1} ---")
                traceback.print_exception(sub_exc)

        print("========== END BACKEND ERROR ==========\n")

        raise HTTPException(
            status_code=500,
            detail="Repository analysis failed. Check backend logs."
        )
