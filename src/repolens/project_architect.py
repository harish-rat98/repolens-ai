
import json
import time

from google.genai import types

from repolens.usage_tracker import (
    record_llm_usage,
    record_llm_error,
    record_agent_execution,
)


def generate_with_retry(
    client,
    model,
    prompt,
    config,
    analysis_id,
    max_attempts=3
):
    """Generate Gemini content with retries and usage tracking."""

    for attempt in range(max_attempts):

        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=config
            )

            # Record successful Gemini response.
            record_llm_usage(
                analysis_id=analysis_id,
                agent_name="project_architect",
                response=response,
                model_name=model
            )

            return response

        except Exception as exc:

            record_llm_error(
                analysis_id=analysis_id,
                agent_name="project_architect",
                model_name=model,
                error=exc
            )

            status = (
                getattr(exc, "code", None)
                or getattr(exc, "status_code", None)
            )

            if status != 503 or attempt == max_attempts - 1:
                raise

            delay = 5 * (2 ** attempt)

            print(
                f"Gemini Project Architect unavailable. "
                f"Retrying in {delay} seconds..."
            )

            time.sleep(delay)


def design_new_project(
    analysis_report,
    engineering_review,
    client,
    model,
    analysis_id
):

    print("Project Architect is designing a new project...")

    start_time = time.perf_counter()
    status = "failed"

    try:

        prompt = f"""
You are a principal AI architect, product engineer,
and technical project mentor.

Your task is to propose a NEW software project inspired by an
existing repository, incorporating the engineering review.

The goal is to help a developer build a technically stronger,
differentiated project that demonstrates practical engineering
and AI capabilities.

EXISTING REPOSITORY ANALYSIS:
{analysis_report}

ENGINEERING REVIEW:
{json.dumps(engineering_review, indent=2)}

DESIGN REQUIREMENTS:

1. Propose a project inspired by the original, not a direct copy.
2. Identify opportunities to improve its architecture.
3. Recommend practical technologies and tools.
4. Avoid unnecessary microservices and overengineering.
5. Design something achievable by an individual developer.
6. Include a phased implementation roadmap.
7. Include measurable evaluation criteria.
8. Explain the portfolio and learning value.
9. Clearly distinguish verified limitations of the original
   from opportunities for differentiation.

The proposal should be ambitious but realistic.

Return valid JSON with exactly these top-level keys:

{{
    "project_title": "Project name",

    "tagline": "One-line description",

    "problem_statement": "Problem this project solves",

    "target_users": [
        "Target user"
    ],

    "how_it_improves_on_original": [
        {{
            "original_limitation": "Limitation or opportunity",
            "proposed_improvement": "How the new project improves it",
            "benefit": "Expected benefit"
        }}
    ],

    "proposed_architecture": [
        {{
            "component": "Component name",
            "responsibility": "What it does",
            "suggested_technology": "Technology recommendation"
        }}
    ],

    "key_features": [
        {{
            "feature": "Feature name",
            "priority": "MVP",
            "description": "Feature explanation"
        }}
    ],

    "implementation_roadmap": [
        {{
            "phase": "Phase 1",
            "deliverables": [
                "Deliverable 1",
                "Deliverable 2"
            ],
            "success_criteria": "How completion is measured"
        }}
    ],

    "evaluation_strategy": [
        "Evaluation metric or testing approach"
    ],

    "portfolio_value": [
        "Skill or engineering capability demonstrated"
    ],

    "estimated_complexity": "Intermediate"
}}

Keep the project focused and practical.

Return JSON only. Do not use Markdown code fences.
"""

        response = generate_with_retry(
            client=client,
            model=model,
            prompt=prompt,
            analysis_id=analysis_id,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.3
            )
        )

        if not response.text:
            raise ValueError(
                "Project Architect returned an empty response."
            )

        proposal = json.loads(response.text)

        print("Project blueprint generated successfully.")

        status = "success"

        return proposal

    finally:

        duration = time.perf_counter() - start_time

        record_agent_execution(
            analysis_id=analysis_id,
            agent_name="project_architect",
            duration_seconds=duration,
            status=status
        )
