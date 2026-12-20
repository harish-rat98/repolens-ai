# RepoLens AI

RepoLens AI is an educational AI engineering project that analyzes public GitHub repositories. It combines FastAPI, Streamlit, Google's Gemini API, and the Model Context Protocol (MCP) to retrieve repository evidence and produce an architecture-oriented engineering report.

The project also exposes an observability dashboard for Gemini usage, MCP tool activity, failures, token usage, and analysis duration.

## Features

- Analyze public GitHub repositories by HTTPS URL.
- Ask repository-specific engineering questions.
- Optionally generate a project proposal based on repository findings.
- Use MCP tools to list repository files and read supported text files.
- Fall back to downloading a public repository ZIP archive when GitHub API access is rate-limited.
- Track LLM and MCP usage in a JSONL event log.
- Visualize analysis status and performance in a Streamlit dashboard.

## Architecture

```text
Browser
  |
  v
Streamlit UI (app.py)
  |
  | HTTP POST /analyze
  v
FastAPI backend (src/repolens/api.py)
  |
  v
Repository analysis agent (src/repolens/agent.py)
  |-- Gemini API
  |-- Engineering reviewer
  |-- Project architect
  |
  v
MCP stdio server (src/repolens/mcp_server.py)
  |
  v
GitHub API / repository ZIP archive
```

The FastAPI service provides the application API. The Streamlit frontend communicates with it over HTTP. The analysis agent uses Gemini together with MCP tools to gather repository evidence, while the reviewer and project architect turn that evidence into reports or proposals.

## Project Structure

```text
.
├── app.py                  # Streamlit frontend and observability dashboard
├── docker-compose.yml      # Backend and frontend Docker services
├── Dockerfile              # Shared Python application image
├── main.ipynb              # Learning notebook with API and GitHub experiments
├── requirements.txt        # Python dependencies
├── src/repolens/
│   ├── agent.py            # Gemini and MCP analysis pipeline
│   ├── api.py              # FastAPI application and routes
│   ├── github_client.py    # GitHub API and ZIP archive retrieval
│   ├── mcp_server.py       # MCP tools for listing and reading files
│   ├── reviewer.py         # Engineering review generation
│   ├── project_architect.py # Project proposal generation
│   ├── evidence.py         # Evidence and file-reference handling
│   └── usage_tracker.py    # JSONL usage-event tracking
└── data/                   # Runtime usage log
```

## Prerequisites

- Python 3.11
- A Google Gemini API key
- Docker and Docker Compose for container-based setup
- Internet access for GitHub repository retrieval and Gemini API calls

## Local Setup

1. Clone the repository:

```bash
git clone https://github.com/harish-rat98/repolens-ai.git
cd repolens-ai
```

2. Create and activate a virtual environment:

```bash
python3.11 -m venv venv
source venv/bin/activate
```

3. Install dependencies:

```bash
pip install -r requirements.txt
```

4. Configure the Gemini API key:

```bash
cat > .env <<'EOF'
GEMINI_API_KEY=your_gemini_api_key
EOF
```

Do not commit the `.env` file or share your API key.

5. Start the FastAPI backend:

```bash
PYTHONPATH=src uvicorn repolens.api:app --host 127.0.0.1 --port 8000
```

6. In a second terminal, start the Streamlit frontend:

```bash
source venv/bin/activate
streamlit run app.py --server.address 127.0.0.1 --server.port 8501
```

Open <http://127.0.0.1:8501>.

## Docker Setup

Create a `.env` file containing:

```dotenv
GEMINI_API_KEY=your_gemini_api_key
```

Then run:

```bash
docker compose up --build
```

- Streamlit UI: <http://127.0.0.1:8501>
- FastAPI backend: <http://127.0.0.1:8000>
- API documentation: <http://127.0.0.1:8000/docs>

## API

### `GET /`

Returns basic application status.

### `GET /health`

Returns a backend health check.

### `POST /analyze`

Analyzes a public GitHub repository.

```json
{
  "repo_url": "https://github.com/owner/repository",
  "question": "Explain the architecture and identify the main engineering risks.",
  "generate_project": false
}
```

The response contains a repository report, analysis output, engineering review, and an optional project proposal.

## Configuration

| Variable | Used by | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | Backend analysis agent | Authenticates Gemini API requests |
| `API_URL` | Streamlit frontend | FastAPI backend URL; defaults to `http://127.0.0.1:8000` |
| `REPOLENS_USAGE_LOG` | Usage tracker | JSONL usage-event path; defaults to `data/usage.jsonl` |

## Notebook

The [main.ipynb](main.ipynb) notebook contains the learning experiments that led to the application: Gemini API calls, GitHub REST requests, repository tree retrieval, file inventory extraction, MCP concepts, and repository analysis prompts.

## Scope and Safety

- Repository analysis is intended for public GitHub repositories.
- Only supported text file types are exposed through the MCP file-reading tool.
- Repository files are treated as untrusted content and are summarized rather than executed.
- API keys must remain in environment variables or `.env`, not in source code or committed files.
