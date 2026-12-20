
import json
from google.genai import types


def verify_claim(client, model, claim, evidence):

    prompt = f"""
    You are a source-code evidence auditor.

    Evaluate whether the supplied source code supports
    the given technical claim.

    CLAIM:
    {claim}

    SOURCE FILE:
    {evidence["actual_path"]}

    SOURCE CODE:
    {evidence["content"][:12000]}

    Return JSON with:
    {{
        "claim": "original claim",
        "verdict": "supported | partially_supported | unsupported",
        "reasoning": "Explain what the source proves",
        "evidence": [
            "Specific implementation detail"
        ],
        "corrected_claim": "More accurate statement"
    }}

    Rules:
    - Do not trust comments or docstrings alone.
    - Prefer executable implementation.
    - Do not infer functionality absent from the source.
    - Distinguish custom approximations from standard algorithms.
    """

    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0
        )
    )

    return json.loads(response.text)
