
import os
import sys
import json
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from repolens.reviewer import review_repository
from repolens.project_architect import design_new_project

from repolens.usage_tracker import (
    start_analysis,
    record_llm_usage,
    record_llm_error,
    record_mcp_call,
    finish_analysis,
)


# ==================================================
# CONFIGURATION
# ==================================================

PROJECT_ROOT = Path(__file__).resolve().parents[2]

load_dotenv(PROJECT_ROOT / ".env")

API_KEY = os.getenv("GEMINI_API_KEY")
MODEL = "gemini-3.5-flash-lite"

if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY not found in .env")

client = genai.Client(api_key=API_KEY)


# ==================================================
# GEMINI RETRY AND USAGE TRACKING
# ==================================================

def retry_on_503(
    api_call,
    analysis_id,
    agent_name,
    max_attempts=3
):
    """Retry Gemini calls and record failed attempts."""

    for attempt in range(max_attempts):
        try:
            return api_call()

        except Exception as exc:

            record_llm_error(
                analysis_id=analysis_id,
                agent_name=agent_name,
                model_name=MODEL,
                error=exc
            )

            status_code = (
                getattr(exc, "code", None)
                or getattr(exc, "status_code", None)
            )

            if status_code != 503 or attempt == max_attempts - 1:
                raise

            delay = 5 * (2 ** attempt)

            print(
                f"Gemini temporarily unavailable. "
                f"Retrying in {delay} seconds..."
            )

            time.sleep(delay)


def send_gemini_message(
    chat,
    message,
    analysis_id,
    agent_name="repository_analyst"
):
    """Send a Gemini chat message and capture token usage."""

    response = retry_on_503(
        lambda: chat.send_message(message),
        analysis_id=analysis_id,
        agent_name=agent_name
    )

    record_llm_usage(
        analysis_id=analysis_id,
        agent_name=agent_name,
        response=response,
        model_name=MODEL
    )

    return response


def generate_gemini_content(
    prompt,
    config,
    analysis_id,
    agent_name="repository_analyst"
):
    """Generate Gemini content and capture token usage."""

    response = retry_on_503(
        lambda: client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config=config
        ),
        analysis_id=analysis_id,
        agent_name=agent_name
    )

    record_llm_usage(
        analysis_id=analysis_id,
        agent_name=agent_name,
        response=response,
        model_name=MODEL
    )

    return response


# ==================================================
# MCP RESULT FORMATTING
# ==================================================

def format_tool_result(result):
    """Convert MCP results into text Gemini can understand."""

    if result.isError:
        return json.dumps({
            "error": True,
            "content": [
                getattr(item, "text", str(item))
                for item in result.content
            ]
        })

    return json.dumps({
        "content": [
            getattr(item, "text", str(item))
            for item in result.content
        ],
        "structured_content": getattr(
            result, "structuredContent", None
        )
    }, default=str)


# ==================================================
# MAIN REPOSITORY ANALYSIS PIPELINE
# ==================================================

async def analyze_repository(
    repo_url: str,
    question: str,
    generate_project: bool = False
):
    """
    Run the RepoLens pipeline:

    1. Repository Analyst
    2. Engineering Reviewer
    3. Project Architect (optional)
    """

    # Start tracking this analysis.
    analysis_id = start_analysis(
        repo_url=repo_url,
        generate_project=generate_project
    )

    analysis_start_time = time.perf_counter()
    analysis_status = "failed"

    print("\n===================================")
    print("Starting RepoLens AI")
    print("===================================")

    print(f"Analysis ID: {analysis_id}")
    print(f"Repository: {repo_url}")
    print(f"Generate project: {generate_project}")

    try:

        # --------------------------------------------------
        # 1. START MCP SERVER
        # --------------------------------------------------

        server_params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "repolens.mcp_server"],
            env={
                **os.environ,
                "PYTHONPATH": str(PROJECT_ROOT / "src"),
            },
            cwd=str(PROJECT_ROOT),
        )

        async with stdio_client(server_params) as (read, write):

            async with ClientSession(read, write) as session:

                # --------------------------------------------------
                # 2. INITIALIZE MCP
                # --------------------------------------------------

                await session.initialize()

                mcp_tools = await session.list_tools()

                print("\nDiscovered MCP tools:")

                for tool in mcp_tools.tools:
                    print(f"- {tool.name}")

                # --------------------------------------------------
                # 3. CONVERT MCP TO GEMINI FUNCTION DECLARATIONS
                # --------------------------------------------------

                function_declarations = [
                    types.FunctionDeclaration(
                        name=tool.name,
                        description=tool.description or "",
                        parameters_json_schema=tool.inputSchema,
                    )
                    for tool in mcp_tools.tools
                ]

                gemini_tools = [
                    types.Tool(
                        function_declarations=function_declarations
                    )
                ]

                # --------------------------------------------------
                # 4. CREATE GEMINI CHAT
                # --------------------------------------------------

                chat = client.chats.create(
                    model=MODEL,
                    config=types.GenerateContentConfig(
                        tools=gemini_tools,
                        system_instruction="""
You are RepoLens AI, an expert software architecture analyst.

Analyse repositories using the available MCP tools.

REPOSITORY EXPLORATION RULES:

1. ALWAYS call list_repository_files first.

2. Only read files whose exact paths appear in the
   repository inventory returned by the tool.

3. NEVER invent or guess repository file paths.

4. If read_repository_file returns an error:
   - Do not retry the same path.
   - Refer to the repository inventory.
   - Select another valid file.

5. Prioritize these files when they exist:
   - README.md
   - ARCHITECTURE.md
   - pyproject.toml
   - requirements.txt
   - package.json
   - Dockerfile
   - configuration files
   - main application entry points
   - important source modules
   - tests and evaluation files

6. Read actual source code before making implementation claims.

7. Distinguish verified facts from documentation claims
   and assumptions.

8. Cite exact repository file paths.

9. Do not invent technologies, features, APIs or
   implementation details.

10. Inspect a focused selection of files. Do not repeatedly
    request files already inspected.

11. Once sufficient evidence has been collected, produce
    the final technical analysis.
"""
                    )
                )

                # --------------------------------------------------
                # 5. INITIAL ANALYSIS REQUEST
                # --------------------------------------------------

                prompt = f"""
Repository URL:
{repo_url}

User request:
{question}

Start by discovering the repository files.

Read the most relevant files using the available tools.

Produce a detailed, evidence-backed technical analysis.

Include relevant architecture, technologies, workflows,
AI/ML implementation, data flow, testing and deployment
where supported by the repository evidence.

Cite exact source file paths.
"""

                print("\nStarting Repository Analyst...")

                response = send_gemini_message(
                    chat,
                    prompt,
                    analysis_id
                )

                # --------------------------------------------------
                # 6. MCP TOOL EXECUTION WITH TRACKING
                # --------------------------------------------------

                async def execute_mcp_tool(tool_name, arguments):
                    """Execute one actual MCP call and record its usage."""

                    started = time.perf_counter()

                    try:
                        result = await session.call_tool(
                            tool_name,
                            arguments
                        )

                        formatted_result = format_tool_result(result)

                        duration_ms = (
                            time.perf_counter() - started
                        ) * 1000

                        record_mcp_call(
                            analysis_id=analysis_id,
                            tool_name=tool_name,
                            duration_ms=duration_ms,
                            success=not result.isError,
                            output_chars=len(formatted_result)
                        )

                        return formatted_result

                    except Exception as exc:

                        duration_ms = (
                            time.perf_counter() - started
                        ) * 1000

                        record_mcp_call(
                            analysis_id=analysis_id,
                            tool_name=tool_name,
                            duration_ms=duration_ms,
                            success=False,
                            error=exc
                        )

                        raise

                max_tool_rounds = 12
                max_unique_file_reads = 10

                read_cache = {}
                tool_evidence = []
                unique_files_read = set()

                analysis_completed = False

                for round_number in range(max_tool_rounds):

                    print(
                        f"\nTool round: "
                        f"{round_number + 1}/{max_tool_rounds}"
                    )

                    if not response.candidates:
                        break

                    candidate = response.candidates[0]
                    parts = candidate.content.parts or []

                    function_calls = [
                        part.function_call
                        for part in parts
                        if part.function_call
                    ]

                    # Gemini has completed its analysis.
                    if not function_calls:
                        analysis_completed = True
                        break

                    function_responses = []

                    for function_call in function_calls:

                        tool_name = function_call.name
                        arguments = dict(function_call.args or {})

                        print(f"Executing MCP tool: {tool_name}")
                        print(f"Arguments: {arguments}")

                        cache_key = (
                            tool_name,
                            arguments.get("file_path", "")
                        )

                        # ------------------------------------------
                        # CACHE IDENTICAL TOOL REQUESTS
                        # ------------------------------------------

                        if cache_key in read_cache:

                            print("Using cached result.")

                            formatted_result = read_cache[cache_key]

                        else:

                            # --------------------------------------
                            # LIMIT UNIQUE FILE READS
                            # --------------------------------------

                            if tool_name == "read_repository_file":

                                file_path = arguments.get("file_path")

                                if not file_path:

                                    formatted_result = json.dumps({
                                        "error": True,
                                        "message": "Missing file_path argument."
                                    })

                                elif file_path in unique_files_read:

                                    formatted_result = read_cache.get(
                                        cache_key,
                                        "Previously inspected file."
                                    )

                                elif len(unique_files_read) >= max_unique_file_reads:

                                    formatted_result = json.dumps({
                                        "error": True,
                                        "message": (
                                            "File inspection budget exhausted. "
                                            "Use the evidence already collected "
                                            "and produce the final analysis."
                                        )
                                    })

                                else:

                                    unique_files_read.add(file_path)

                                    formatted_result = await execute_mcp_tool(
                                        tool_name,
                                        arguments
                                    )

                                    read_cache[cache_key] = formatted_result

                            else:

                                # Other tools, including repository inventory.
                                formatted_result = await execute_mcp_tool(
                                    tool_name,
                                    arguments
                                )

                                read_cache[cache_key] = formatted_result

                        # ------------------------------------------
                        # STORE TOOL EVIDENCE
                        # ------------------------------------------

                        tool_evidence.append({
                            "tool": tool_name,
                            "arguments": arguments,
                            "result": formatted_result
                        })

                        # ------------------------------------------
                        # SEND TOOL RESPONSE TO GEMINI
                        # ------------------------------------------

                        function_responses.append(
                            types.Part.from_function_response(
                                name=tool_name,
                                response={
                                    "result": formatted_result
                                }
                            )
                        )

                    response = send_gemini_message(
                        chat,
                        function_responses,
                        analysis_id
                    )

                print(
                    f"\nUnique repository files inspected: "
                    f"{len(unique_files_read)}"
                )

                # --------------------------------------------------
                # 7. FINALIZE REPOSITORY ANALYSIS
                # --------------------------------------------------

                if analysis_completed and response.text:

                    analysis_report = response.text

                else:

                    print(
                        "\nGenerating final report from collected evidence..."
                    )

                    evidence_text = json.dumps(
                        tool_evidence,
                        indent=2,
                        ensure_ascii=False
                    )

                    fallback_prompt = f"""
You are RepoLens AI, an expert software architecture analyst.

Repository:
{repo_url}

User request:
{question}

Collected repository evidence:
{evidence_text}

Produce a complete technical analysis using the evidence above.

RULES:
- Do not request additional tools.
- Do not invent files or implementation details.
- Distinguish verified implementation from documentation claims.
- Mention limitations where evidence is insufficient.
- Cite exact repository file paths.
- Explain architecture, components, technologies, data flows,
  AI/ML implementation, testing and deployment wherever supported.
"""

                    fallback_response = generate_gemini_content(
                        fallback_prompt,
                        types.GenerateContentConfig(
                            temperature=0.2
                        ),
                        analysis_id
                    )

                    analysis_report = fallback_response.text or ""

                    if not analysis_report:
                        raise RuntimeError(
                            "Gemini could not generate a repository analysis."
                        )

                print("\nRepository analysis completed.")

        # ==================================================
        # 8. ENGINEERING REVIEWER
        # ==================================================

        print("\nStarting Engineering Reviewer...")

        engineering_review = review_repository(
            analysis_report=analysis_report,
            client=client,
            model=MODEL,
            analysis_id=analysis_id
        )
        print("Engineering review completed.")

        # ==================================================
        # 9. PROJECT ARCHITECT — OPTIONAL
        # ==================================================

        project_proposal = None

        if generate_project:
            print("\nStarting Project Architect...")

            project_proposal = design_new_project(
                analysis_report=analysis_report,
                engineering_review=engineering_review,
                client=client,
                model=MODEL,
                analysis_id=analysis_id
            )

            print("New project blueprint generated.")

        else:
            print(
                "\nProject suggestion not selected. "
                "Skipping Project Architect."
            )
        # ==================================================
        # 10. RETURN STRUCTURED RESULTS
        # ==================================================

        print("\n===================================")
        print("RepoLens analysis completed.")
        print("===================================")

        analysis_status = "success"

        return {
            "analysis_id": analysis_id,
            "repository_url": repo_url,
            "report": analysis_report,
            "analysis": analysis_report,
            "engineering_review": engineering_review,
            "project_proposal": project_proposal,
            "project_generation_requested": generate_project
        }

    except Exception:
        analysis_status = "failed"
        raise

    finally:

        duration_seconds = (
            time.perf_counter() - analysis_start_time
        )

        try:
            finish_analysis(
                analysis_id=analysis_id,
                duration_seconds=duration_seconds,
                status=analysis_status
            )

            print("\nUsage tracking completed.")
            print(f"Analysis ID: {analysis_id}")
            print(f"Duration: {duration_seconds:.2f} seconds")
            print(f"Status: {analysis_status}")

        except Exception as tracking_error:
            print(
                f"Warning: Could not finalize usage tracking: "
                f"{tracking_error}"
            )
