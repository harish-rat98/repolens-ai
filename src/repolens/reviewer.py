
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
                agent_name="engineering_reviewer",
                response=response,
                model_name=model
            )

            return response

        except Exception as exc:

            record_llm_error(
                analysis_id=analysis_id,
                agent_name="engineering_reviewer",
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
                f"Gemini Reviewer unavailable. "
                f"Retrying in {delay} seconds..."
            )

            time.sleep(delay)


def review_repository(
    analysis_report,
    client,
    model,
    analysis_id
):

    print("Engineering Reviewer is analysing the repository...")

    start_time = time.perf_counter()
    status = "failed"

    try:

        prompt = f"""
You are a senior software architect and AI engineering reviewer.

Your task is to critically review the engineering quality of an
existing software repository using the technical analysis below.

REPOSITORY ANALYSIS:
{analysis_report}

Evaluate the repository across these dimensions:

1. Architecture and modularity
2. Code quality and maintainability
3. AI/ML implementation quality
4. Data engineering and data management
5. Security and reliability
6. Testing and evaluation
7. Performance and scalability
8. Deployment and observability
9. Documentation and developer experience

IMPORTANT RULES:

- Do not invent implementation details.
- Do not assume something is missing merely because it was not
  mentioned in the analysis.
- Distinguish verified weaknesses from potential improvements.
- If there is insufficient evidence, mark the dimension
  as not_assessed.
- Scores must be integers from 1 to 5 or null.
- Be constructive and technically specific.
- Prioritize improvements based on engineering impact.

Return valid JSON with exactly these top-level keys:

{{
    "overall_assessment": "A concise overall assessment",

    "scorecard": [
        {{
            "dimension": "Architecture",
            "score": 4,
            "status": "assessed",
            "reasoning": "Explanation supported by evidence"
        }}
    ],

    "strengths": [
        {{
            "title": "Strength",
            "explanation": "Why this is a strength"
        }}
    ],

    "findings": [
        {{
            "title": "Finding title",
            "category": "Architecture",
            "severity": "high",
            "evidence": "Evidence from the repository analysis",
            "impact": "Why this matters",
            "recommendation": "Specific improvement",
            "confidence": "high",
            "finding_type": "verified_weakness"
        }}
    ],

    "top_priorities": [
        "Most important improvement"
    ],

    "limitations_of_review": [
        "Areas that could not be assessed"
    ]
}}

Use these values where applicable:
- status: assessed or not_assessed
- severity: critical, high, medium, low
- confidence: high, medium, low
- finding_type: verified_weakness or potential_improvement

Return JSON only. Do not use Markdown code fences.
"""

        response = generate_with_retry(
            client=client,
            model=model,
            prompt=prompt,
            analysis_id=analysis_id,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0
            )
        )

        if not response.text:
            raise ValueError(
                "Engineering Reviewer returned an empty response."
            )

        review = json.loads(response.text)

        print("Engineering review generated successfully.")

        status = "success"

        return review

    finally:

        duration = time.perf_counter() - start_time

        record_agent_execution(
            analysis_id=analysis_id,
            agent_name="engineering_reviewer",
            duration_seconds=duration,
            status=status
        )
