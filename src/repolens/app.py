import json
import os
from collections import defaultdict
from pathlib import Path

import pandas as pd
import requests
import streamlit as st


# ==================================================
# CONFIGURATION
# ==================================================

API_URL = os.getenv(
    "API_URL",
    "http://127.0.0.1:8000"
)
PROJECT_ROOT = Path(__file__).resolve().parent
USAGE_LOG_PATH = PROJECT_ROOT / "data" / "usage.jsonl"

st.set_page_config(
    page_title="RepoLens AI",
    page_icon="🔍",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.session_state.setdefault("analysis_data", None)
st.session_state.setdefault("analysis_error", None)


# ==================================================
# STYLING
# ==================================================

st.markdown(
    """
    <style>
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}

    .block-container {
        padding-top: 2rem;
        padding-bottom: 3rem;
        max-width: 1450px;
    }

    [data-testid="stSidebar"] {
        border-right: 1px solid rgba(128,128,128,0.2);
    }

    .hero {
        padding: 28px 30px;
        border-radius: 18px;
        background: linear-gradient(120deg, #172554, #312e81, #4338ca);
        color: white;
        margin-bottom: 28px;
    }

    .hero h1 {
        color: white;
        font-size: 2.25rem;
        font-weight: 750;
        margin-bottom: 8px;
    }

    .hero p {
        color: #dbeafe;
        font-size: 1rem;
        margin-bottom: 0;
    }

    .info-card {
        padding: 20px;
        border: 1px solid rgba(128,128,128,0.25);
        border-radius: 14px;
        margin-bottom: 12px;
    }

    div.stButton > button {
        border-radius: 9px;
        font-weight: 600;
    }

    div[data-testid="stMetric"] {
        padding: 14px;
        border: 1px solid rgba(128,128,128,0.2);
        border-radius: 12px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# ==================================================
# USAGE DATA HELPERS
# ==================================================

def load_usage_events():
    """Read usage events from the JSONL file."""

    if not USAGE_LOG_PATH.exists():
        return []

    events = []

    with USAGE_LOG_PATH.open("r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if not line.strip():
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                st.warning(
                    f"Skipped malformed usage-log line {line_number}."
                )

    return events


def aggregate_analyses(events):
    """Aggregate all event records by analysis_id."""

    analyses = {}

    def get_analysis(analysis_id):
        if analysis_id not in analyses:
            analyses[analysis_id] = {
                "analysis_id": analysis_id,
                "repository_url": "Unknown",
                "started_at": "",
                "status": "in_progress",
                "duration_seconds": 0.0,
                "generate_project": False,
                "llm_calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "cached_tokens": 0,
                "llm_errors": 0,
                "mcp_calls": 0,
                "mcp_failures": 0,
                "mcp_duration_ms": 0.0,
                "agents": defaultdict(
                    lambda: {
                        "calls": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "total_tokens": 0,
                        "cached_tokens": 0,
                        "duration_seconds": 0.0,
                    }
                ),
                "tools": defaultdict(
                    lambda: {
                        "calls": 0,
                        "failures": 0,
                        "duration_ms": 0.0,
                        "output_chars": 0,
                    }
                ),
            }
        return analyses[analysis_id]

    for event in events:
        analysis_id = event.get("analysis_id")
        if not analysis_id:
            continue

        summary = get_analysis(analysis_id)
        event_type = event.get("event")

        if event_type == "analysis_started":
            summary["repository_url"] = event.get(
                "repository_url", "Unknown"
            )
            summary["started_at"] = event.get("timestamp", "")
            summary["generate_project"] = event.get(
                "generate_project", False
            )

        elif event_type == "llm_usage":
            agent_name = event.get("agent", "unknown")
            agent = summary["agents"][agent_name]

            input_tokens = int(event.get("input_tokens", 0) or 0)
            output_tokens = int(event.get("output_tokens", 0) or 0)
            total_tokens = int(event.get("total_tokens", 0) or 0)
            cached_tokens = int(
                event.get("cached_content_tokens", 0) or 0
            )

            summary["llm_calls"] += 1
            summary["input_tokens"] += input_tokens
            summary["output_tokens"] += output_tokens
            summary["total_tokens"] += total_tokens
            summary["cached_tokens"] += cached_tokens

            agent["calls"] += 1
            agent["input_tokens"] += input_tokens
            agent["output_tokens"] += output_tokens
            agent["total_tokens"] += total_tokens
            agent["cached_tokens"] += cached_tokens

        elif event_type == "llm_error":
            summary["llm_errors"] += 1

        elif event_type == "mcp_tool_call":
            tool_name = event.get("tool_name", "unknown")
            tool = summary["tools"][tool_name]

            duration = float(event.get("duration_ms", 0) or 0)
            output_chars = int(event.get("output_chars", 0) or 0)
            success = bool(event.get("success", False))

            summary["mcp_calls"] += 1
            summary["mcp_duration_ms"] += duration

            tool["calls"] += 1
            tool["duration_ms"] += duration
            tool["output_chars"] += output_chars

            if not success:
                summary["mcp_failures"] += 1
                tool["failures"] += 1

        elif event_type == "agent_execution":
            agent_name = event.get("agent", "unknown")
            summary["agents"][agent_name]["duration_seconds"] += float(
                event.get("duration_seconds", 0) or 0
            )

        elif event_type == "analysis_completed":
            summary["status"] = event.get("status", "unknown")
            summary["duration_seconds"] = float(
                event.get("duration_seconds", 0) or 0
            )

    return sorted(
        analyses.values(),
        key=lambda item: item["started_at"],
        reverse=True,
    )


def short_repo_name(url):
    if not url:
        return "Unknown repository"
    return url.rstrip("/").split("/")[-1]


def token_format(value):
    return f"{int(value):,}"


def render_usage_dashboard():
    st.title("Usage & Observability")
    st.caption(
        "Monitor Gemini token consumption, model requests, agent execution, "
        "MCP activity, reliability and estimated API cost."
    )

    refresh_col, path_col = st.columns([1, 4])
    with refresh_col:
        if st.button("🔄 Refresh usage data", use_container_width=True):
            st.rerun()
    with path_col:
        st.caption(f"Usage log: `{USAGE_LOG_PATH}`")

    events = load_usage_events()
    analyses = aggregate_analyses(events)

    if not events or not analyses:
        st.info(
            "No usage records found yet. Run a repository analysis to "
            "populate this dashboard."
        )
        return

    # --------------------------------------------------
    # ALL-TIME OVERVIEW
    # --------------------------------------------------

    st.subheader("Overall usage")

    total_tokens = sum(a["total_tokens"] for a in analyses)
    total_input = sum(a["input_tokens"] for a in analyses)
    total_output = sum(a["output_tokens"] for a in analyses)
    total_llm_calls = sum(a["llm_calls"] for a in analyses)
    total_llm_errors = sum(a["llm_errors"] for a in analyses)
    total_mcp_calls = sum(a["mcp_calls"] for a in analyses)
    total_mcp_failures = sum(a["mcp_failures"] for a in analyses)
    completed_count = sum(a["status"] == "success" for a in analyses)
    failed_count = sum(a["status"] == "failed" for a in analyses)

    cols = st.columns(4)
    cols[0].metric("Analyses recorded", f"{len(analyses):,}")
    cols[1].metric("Total LLM tokens", token_format(total_tokens))
    cols[2].metric("Successful Gemini responses", f"{total_llm_calls:,}")
    cols[3].metric("MCP tool executions", f"{total_mcp_calls:,}")

    cols = st.columns(4)
    cols[0].metric("Input tokens", token_format(total_input))
    cols[1].metric("Output tokens", token_format(total_output))
    cols[2].metric("Gemini failed attempts", f"{total_llm_errors:,}")
    cols[3].metric("MCP failed executions", f"{total_mcp_failures:,}")

    cols = st.columns(3)
    cols[0].metric("Completed analyses", f"{completed_count:,}")
    cols[1].metric("Failed analyses", f"{failed_count:,}")
    cols[2].metric(
        "Overall MCP execution time",
        f"{sum(a['mcp_duration_ms'] for a in analyses) / 1000:.2f} sec",
    )

    st.caption(
        "Gemini response counts include successful responses only. "
        "Failed attempts are counted separately. Token totals are summed "
        "from successful response usage metadata."
    )

    st.divider()

    # --------------------------------------------------
    # ANALYSIS HISTORY
    # --------------------------------------------------

    st.subheader("Analysis history")

    history_rows = []
    for analysis in analyses:
        history_rows.append(
            {
                "Repository": short_repo_name(
                    analysis["repository_url"]
                ),
                "Started": analysis["started_at"],
                "Status": analysis["status"],
                "Project suggestion": (
                    "Yes" if analysis["generate_project"] else "No"
                ),
                "Gemini calls": analysis["llm_calls"],
                "Input tokens": analysis["input_tokens"],
                "Output tokens": analysis["output_tokens"],
                "Total tokens": analysis["total_tokens"],
                "MCP calls": analysis["mcp_calls"],
                "Duration (sec)": analysis["duration_seconds"],
                "Analysis ID": analysis["analysis_id"],
            }
        )

    st.dataframe(
        pd.DataFrame(history_rows),
        use_container_width=True,
        hide_index=True,
    )

    analysis_labels = {}
    for analysis in analyses:
        label = (
            f"{short_repo_name(analysis['repository_url'])} | "
            f"{analysis['started_at'][:19] or 'Unknown time'} | "
            f"{analysis['analysis_id'][:8]}"
        )
        analysis_labels[label] = analysis["analysis_id"]

    selected_label = st.selectbox(
        "Select an analysis for detailed inspection",
        options=list(analysis_labels.keys()),
    )
    selected_id = analysis_labels[selected_label]
    selected = next(
        item for item in analyses
        if item["analysis_id"] == selected_id
    )

    selected_events = [
        event for event in events
        if event.get("analysis_id") == selected_id
    ]

    st.divider()

    # --------------------------------------------------
    # SELECTED ANALYSIS OVERVIEW
    # --------------------------------------------------

    st.subheader("Selected analysis details")
    st.code(selected["analysis_id"], language=None)
    st.write(f"**Repository:** {selected['repository_url']}")

    cols = st.columns(4)
    cols[0].metric("Total tokens", token_format(selected["total_tokens"]))
    cols[1].metric("Gemini responses", selected["llm_calls"])
    cols[2].metric("MCP executions", selected["mcp_calls"])
    cols[3].metric(
        "Analysis duration",
        f"{selected['duration_seconds']:.2f} sec",
    )

    cols = st.columns(4)
    cols[0].metric("Input tokens", token_format(selected["input_tokens"]))
    cols[1].metric("Output tokens", token_format(selected["output_tokens"]))
    cols[2].metric(
        "Cached input tokens",
        token_format(selected["cached_tokens"]),
    )
    cols[3].metric("Gemini errors", selected["llm_errors"])

    st.caption(
        f"Status: {selected['status']} · "
        f"Project Architect requested: "
        f"{'Yes' if selected['generate_project'] else 'No'}"
    )

    st.divider()

    # --------------------------------------------------
    # AGENT-LEVEL USAGE
    # --------------------------------------------------

    st.subheader("Agent-level consumption")

    agent_rows = []
    for agent_name, metrics in selected["agents"].items():
        agent_rows.append(
            {
                "Agent": agent_name.replace("_", " ").title(),
                "Gemini responses": metrics["calls"],
                "Input tokens": metrics["input_tokens"],
                "Output tokens": metrics["output_tokens"],
                "Total tokens": metrics["total_tokens"],
                "Cached input tokens": metrics["cached_tokens"],
                "Execution time (sec)": round(
                    metrics["duration_seconds"], 2
                ),
            }
        )

    if agent_rows:
        agent_df = pd.DataFrame(agent_rows)
        st.dataframe(
            agent_df,
            use_container_width=True,
            hide_index=True,
        )

        token_chart = agent_df.set_index("Agent")[
            ["Input tokens", "Output tokens"]
        ]
        st.caption("Input and output token distribution by agent")
        st.bar_chart(token_chart)
    else:
        st.info("No agent-level usage events were recorded.")

    st.caption(
        "An agent may show zero execution time if its duration event "
        "has not yet been instrumented. Token totals are still shown "
        "when Gemini usage events are available."
    )

    st.divider()

    # --------------------------------------------------
    # GEMINI REQUEST-LEVEL DETAILS
    # --------------------------------------------------

    st.subheader("Gemini request history")

    llm_events = [
        event for event in selected_events
        if event.get("event") == "llm_usage"
    ]

    if llm_events:
        request_rows = []
        for index, event in enumerate(llm_events, start=1):
            request_rows.append(
                {
                    "Response": index,
                    "Agent": event.get("agent", "Unknown"),
                    "Model": event.get("model", "Unknown"),
                    "Timestamp": event.get("timestamp", ""),
                    "Input tokens": event.get("input_tokens", 0),
                    "Output tokens": event.get("output_tokens", 0),
                    "Total tokens": event.get("total_tokens", 0),
                    "Cached tokens": event.get(
                        "cached_content_tokens", 0
                    ),
                    "Thought tokens": event.get("thought_tokens", 0),
                }
            )

        st.dataframe(
            pd.DataFrame(request_rows),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("No successful Gemini responses were recorded.")

    st.divider()

    # --------------------------------------------------
    # MCP TOOL PERFORMANCE
    # --------------------------------------------------

    st.subheader("MCP tool performance")

    if selected["tools"]:
        tool_rows = []

        for tool_name, metrics in selected["tools"].items():
            calls = metrics["calls"]
            average_duration = (
                metrics["duration_ms"] / calls if calls else 0
            )

            tool_rows.append(
                {
                    "Tool": tool_name,
                    "Calls": calls,
                    "Failures": metrics["failures"],
                    "Total time (ms)": round(
                        metrics["duration_ms"], 2
                    ),
                    "Average time (ms)": round(
                        average_duration, 2
                    ),
                    "Returned characters": metrics["output_chars"],
                }
            )

        st.dataframe(
            pd.DataFrame(tool_rows),
            use_container_width=True,
            hide_index=True,
        )

        cols = st.columns(3)
        cols[0].metric(
            "Total MCP execution",
            f"{selected['mcp_duration_ms'] / 1000:.2f} sec",
        )
        average_mcp = (
            selected["mcp_duration_ms"] / selected["mcp_calls"]
            if selected["mcp_calls"] else 0
        )
        cols[1].metric(
            "Average tool execution",
            f"{average_mcp:.0f} ms",
        )
        cols[2].metric(
            "MCP failures",
            selected["mcp_failures"],
        )
    else:
        st.info("No MCP tool execution records for this analysis.")

    st.caption(
        "MCP output characters are a payload-size indicator, not a "
        "token count. Cached MCP results are not counted as new tool "
        "executions by the current instrumentation."
    )

    st.divider()

    # --------------------------------------------------
    # COST ESTIMATION
    # --------------------------------------------------

    st.subheader("Estimated Gemini API cost")

    st.caption(
        "Enter the current prices for the model and billing tier used "
        "by your API key. Rates are in USD per one million tokens."
    )

    with st.expander("Configure Gemini model pricing", expanded=True):
        price_cols = st.columns(3)

        with price_cols[0]:
            input_price = st.number_input(
                "Regular input ($ / 1M tokens)",
                min_value=0.0,
                value=0.0,
                step=0.01,
                format="%.6f",
                key="usage_regular_input_price",
            )

        with price_cols[1]:
            output_price = st.number_input(
                "Output ($ / 1M tokens)",
                min_value=0.0,
                value=0.0,
                step=0.01,
                format="%.6f",
                key="usage_output_price",
            )

        with price_cols[2]:
            cached_price = st.number_input(
                "Cached input ($ / 1M tokens)",
                min_value=0.0,
                value=0.0,
                step=0.01,
                format="%.6f",
                key="usage_cached_input_price",
            )

    # Cached tokens are a subset of input tokens, not additional tokens.
    cached_input = min(
        selected["cached_tokens"],
        selected["input_tokens"],
    )
    regular_input = max(
        selected["input_tokens"] - cached_input,
        0,
    )

    regular_input_cost = regular_input * input_price / 1_000_000
    cached_input_cost = cached_input * cached_price / 1_000_000
    output_cost = selected["output_tokens"] * output_price / 1_000_000
    estimated_cost = (
        regular_input_cost + cached_input_cost + output_cost
    )

    cost_cols = st.columns(4)
    cost_cols[0].metric(
        "Regular input cost",
        f"${regular_input_cost:.6f}",
    )
    cost_cols[1].metric(
        "Cached input cost",
        f"${cached_input_cost:.6f}",
    )
    cost_cols[2].metric(
        "Output cost",
        f"${output_cost:.6f}",
    )
    cost_cols[3].metric(
        "Estimated total",
        f"${estimated_cost:.6f}",
    )

    st.caption(
        "This is an estimate, not a billing statement. Actual charges "
        "depend on the model's current pricing, billing tier and any "
        "model-specific pricing rules. It excludes hosting and other "
        "infrastructure costs. Pricing values entered here are for the "
        "current Streamlit session."
    )

    st.divider()

    # --------------------------------------------------
    # ERRORS AND RELIABILITY
    # --------------------------------------------------

    st.subheader("Errors and reliability")

    llm_errors = [
        event for event in selected_events
        if event.get("event") == "llm_error"
    ]
    mcp_errors = [
        event for event in selected_events
        if event.get("event") == "mcp_tool_call"
        and not event.get("success", False)
    ]

    cols = st.columns(3)
    cols[0].metric("Gemini failed attempts", len(llm_errors))
    cols[1].metric("MCP failed executions", len(mcp_errors))
    cols[2].metric(
        "Analysis status",
        selected["status"].replace("_", " ").title(),
    )

    if llm_errors:
        with st.expander("Gemini errors and retries"):
            for error in llm_errors:
                st.markdown(
                    f"**{error.get('agent', 'Unknown')}** · "
                    f"{error.get('timestamp', '')}"
                )
                st.error(error.get("error", "Unknown Gemini error"))

    if mcp_errors:
        with st.expander("MCP tool errors"):
            for error in mcp_errors:
                st.markdown(
                    f"**{error.get('tool_name', 'Unknown')}** · "
                    f"{error.get('timestamp', '')}"
                )
                st.error(error.get("error") or "MCP tool failed")

    if not llm_errors and not mcp_errors:
        st.success("No Gemini or MCP errors were recorded for this analysis.")

    st.divider()

    # --------------------------------------------------
    # RAW EVENT LOG AND EXPORTS
    # --------------------------------------------------

    st.subheader("Detailed event log")

    st.dataframe(
        pd.DataFrame(selected_events),
        use_container_width=True,
        hide_index=True,
    )

    st.download_button(
        "⬇️ Download selected analysis log",
        data="\n".join(
            json.dumps(event, ensure_ascii=False)
            for event in selected_events
        ),
        file_name=f"repolens_usage_{selected_id}.jsonl",
        mime="application/x-ndjson",
    )

    st.download_button(
        "⬇️ Download all usage records",
        data="\n".join(
            json.dumps(event, ensure_ascii=False)
            for event in events
        ),
        file_name="repolens_all_usage.jsonl",
        mime="application/x-ndjson",
    )


# ==================================================
# SIDEBAR — REPOSITORY SUBMISSION
# ==================================================

with st.sidebar:
    st.markdown("## 🔍 RepoLens AI")
    st.caption("Your AI-powered open-source research coworker")
    st.divider()

    st.markdown("### Repository")

    with st.form("repository_form"):
        repo_url = st.text_input(
            "GitHub repository URL",
            placeholder="https://github.com/owner/repository",
        )

        question = st.text_area(
            "What would you like to understand?",
            placeholder=(
                "Example: Explain the architecture, how the AI agent "
                "works, and how data flows through the application."
            ),
            height=130,
        )

        st.markdown("### Project discovery")

        generate_choice = st.radio(
            "Would you also like a new project suggestion?",
            options=["No", "Yes"],
            index=0,
            horizontal=True,
        )

        submit = st.form_submit_button(
            "🚀 Analyse repository",
            use_container_width=True,
            type="primary",
        )

    if submit:
        if not repo_url.strip():
            st.error("Please enter a GitHub repository URL.")
        elif not question.strip():
            st.error("Please tell us what you would like to understand.")
        else:
            payload = {
                "repo_url": repo_url.strip(),
                "question": question.strip(),
                "generate_project": generate_choice == "Yes",
            }

            try:
                with st.spinner(
                    "RepoLens is exploring the repository. "
                    "This may take a few minutes..."
                ):
                    response = requests.post(
                        f"{API_URL}/analyze",
                        json=payload,
                        timeout=900,
                    )
                    response.raise_for_status()

                    st.session_state.analysis_data = response.json()
                    st.session_state.analysis_error = None

                st.success("Repository analysis completed!")

            except requests.exceptions.ConnectionError:
                st.session_state.analysis_error = (
                    "Cannot connect to the RepoLens backend. "
                    "Check that FastAPI is running on port 8000."
                )

            except requests.exceptions.Timeout:
                st.session_state.analysis_error = (
                    "The analysis took too long. "
                    "Please check the backend logs."
                )

            except requests.exceptions.HTTPError:
                try:
                    error_detail = response.json().get(
                        "detail",
                        response.text,
                    )
                except Exception:
                    error_detail = response.text

                st.session_state.analysis_error = str(error_detail)

            except Exception as exc:
                st.session_state.analysis_error = str(exc)

    st.divider()
    st.caption("Built with Gemini, MCP, FastAPI and Streamlit")


# ==================================================
# HEADER AND NAVIGATION
# ==================================================

st.markdown(
    """
    <div class="hero">
        <h1>Understand repositories. Build better software.</h1>
        <p>
            Explore architecture, evaluate engineering quality,
            and discover what you could build next.
        </p>
    </div>
    """,
    unsafe_allow_html=True,
)

page = st.radio(
    "Workspace",
    [
        "📄 Technical Report",
        "🛡️ Engineering Review",
        "💡 New Project Blueprint",
        "📊 Usage & Observability",
    ],
    horizontal=True,
    label_visibility="collapsed",
    key="workspace_page",
)

st.divider()

if st.session_state.analysis_error:
    st.error(st.session_state.analysis_error)

data = st.session_state.analysis_data


# ==================================================
# PAGE 4 — USAGE & OBSERVABILITY
# ==================================================

if page == "📊 Usage & Observability":
    render_usage_dashboard()


# ==================================================
# OTHER PAGES REQUIRE ANALYSIS DATA
# ==================================================

else:
    if data is None:
        st.info(
            "👈 Enter a GitHub repository and your analysis question "
            "in the sidebar to get started."
        )

        st.markdown("### What RepoLens can do")

        col1, col2, col3 = st.columns(3)

        with col1:
            st.markdown(
                """
                <div class="info-card">
                    <h4>📄 Understand</h4>
                    Explore architecture, technologies, workflows,
                    AI components and implementation details.
                </div>
                """,
                unsafe_allow_html=True,
            )

        with col2:
            st.markdown(
                """
                <div class="info-card">
                    <h4>🛡️ Evaluate</h4>
                    Identify engineering strengths, risks,
                    weaknesses and improvement opportunities.
                </div>
                """,
                unsafe_allow_html=True,
            )

        with col3:
            st.markdown(
                """
                <div class="info-card">
                    <h4>💡 Innovate</h4>
                    Discover a differentiated project idea
                    with a practical architecture and roadmap.
                </div>
                """,
                unsafe_allow_html=True,
            )

        st.stop()

    repository_url = data.get("repository_url", "")
    st.caption(f"ANALYSED REPOSITORY · {repository_url}")

    # --------------------------------------------------
    # PAGE 1 — TECHNICAL REPORT
    # --------------------------------------------------

    if page == "📄 Technical Report":
        st.title("Technical Report")
        st.caption(
            "Understand how the repository is structured "
            "and how its components work together."
        )

        report = data.get("analysis") or data.get("report", "")

        if report:
            st.download_button(
                label="⬇️ Download technical report",
                data=report,
                file_name="repolens_technical_report.md",
                mime="text/markdown",
            )
            st.divider()
            st.markdown(report)
        else:
            st.warning("No technical report was returned.")

    # --------------------------------------------------
    # PAGE 2 — ENGINEERING REVIEW
    # --------------------------------------------------

    elif page == "🛡️ Engineering Review":
        st.title("Engineering Review")
        st.caption(
            "A critical assessment of engineering quality "
            "and improvement opportunities."
        )

        review = data.get("engineering_review")

        if not review:
            st.warning("Engineering review is not available.")
        else:
            st.markdown("### Overall assessment")
            st.markdown(
                review.get(
                    "overall_assessment",
                    "No overall assessment available.",
                )
            )

            st.divider()
            st.markdown("### Engineering scorecard")

            scorecard = review.get("scorecard", [])
            if scorecard:
                columns = st.columns(3)

                for index, item in enumerate(scorecard):
                    score = item.get("score")

                    with columns[index % 3]:
                        st.metric(
                            label=item.get("dimension", "Dimension"),
                            value=(
                                f"{score}/5"
                                if score is not None
                                else "Not assessed"
                            ),
                        )
                        st.caption(item.get("reasoning", ""))
            else:
                st.info("No scorecard was returned.")

            st.divider()
            st.markdown("### 💪 Engineering strengths")

            strengths = review.get("strengths", [])
            if strengths:
                for item in strengths:
                    with st.expander(
                        item.get("title", "Strength"),
                        expanded=False,
                    ):
                        st.write(item.get("explanation", ""))
            else:
                st.info("No strengths were returned.")

            st.divider()
            st.markdown("### 🔧 Improvement opportunities")

            findings = review.get("findings", [])
            if findings:
                for item in findings:
                    severity = item.get("severity", "unknown").upper()

                    with st.expander(
                        f"{severity} · {item.get('title', 'Finding')}",
                        expanded=False,
                    ):
                        st.markdown(
                            f"**Category:** {item.get('category', 'N/A')}"
                        )
                        st.markdown(
                            f"**Finding type:** "
                            f"{item.get('finding_type', 'N/A')}"
                        )
                        st.markdown("**Evidence**")
                        st.write(item.get("evidence", "N/A"))
                        st.markdown("**Impact**")
                        st.write(item.get("impact", "N/A"))
                        st.markdown("**Recommendation**")
                        st.write(item.get("recommendation", "N/A"))
                        st.caption(
                            f"Confidence: {item.get('confidence', 'N/A')}"
                        )
            else:
                st.info("No improvement findings were returned.")

            st.divider()
            st.markdown("### 🎯 Top priorities")

            for index, item in enumerate(
                review.get("top_priorities", []),
                start=1,
            ):
                st.markdown(f"**{index}.** {item}")

            limitations = review.get("limitations_of_review", [])
            if limitations:
                with st.expander("Limitations of this review"):
                    for item in limitations:
                        st.write(f"- {item}")

    # --------------------------------------------------
    # PAGE 3 — NEW PROJECT BLUEPRINT
    # --------------------------------------------------

    elif page == "💡 New Project Blueprint":
        st.title("New Project Blueprint")
        st.caption(
            "Turn what you learned from an existing repository "
            "into an opportunity to build something better."
        )

        project_requested = data.get(
            "project_generation_requested",
            False,
        )
        project = data.get("project_proposal")

        if not project_requested or project is None:
            st.info("New project suggestion not selected.")
            st.write(
                "You chose not to generate a new project suggestion "
                "during this repository analysis."
            )
            st.write(
                "To generate one, submit the repository again from "
                "the sidebar and select **Yes**."
            )
        else:
            st.markdown(
                "## " + project.get("project_title", "New Project")
            )
            st.markdown(f"*{project.get('tagline', '')}*")
            st.divider()

            st.markdown("### Problem statement")
            st.write(project.get("problem_statement", ""))

            st.markdown("### Target users")
            for item in project.get("target_users", []):
                st.markdown(f"- {item}")

            st.divider()
            st.markdown("### How it improves on the original")

            for item in project.get("how_it_improves_on_original", []):
                with st.expander(
                    item.get("original_limitation", "Opportunity")
                ):
                    st.markdown("**Proposed improvement**")
                    st.write(item.get("proposed_improvement", ""))
                    st.markdown("**Expected benefit**")
                    st.write(item.get("benefit", ""))

            st.divider()
            st.markdown("### Proposed architecture")

            for item in project.get("proposed_architecture", []):
                with st.container(border=True):
                    st.markdown(
                        f"**{item.get('component', 'Component')}**"
                    )
                    st.write(item.get("responsibility", ""))
                    st.caption(
                        "Suggested technology: "
                        + item.get("suggested_technology", "Not specified")
                    )

            st.divider()
            st.markdown("### Key features")

            for item in project.get("key_features", []):
                priority = item.get("priority", "N/A")
                st.markdown(
                    f"**{item.get('feature', 'Feature')}** `{priority}`"
                )
                st.write(item.get("description", ""))

            st.divider()
            st.markdown("### Implementation roadmap")

            roadmap = project.get("implementation_roadmap", [])
            for index, item in enumerate(roadmap):
                with st.expander(
                    item.get("phase", f"Phase {index + 1}"),
                    expanded=(index == 0),
                ):
                    for deliverable in item.get("deliverables", []):
                        st.markdown(f"- {deliverable}")

                    st.markdown("**Success criteria**")
                    st.write(item.get("success_criteria", ""))

            st.divider()
            st.markdown("### Evaluation strategy")
            for item in project.get("evaluation_strategy", []):
                st.markdown(f"- {item}")

            st.markdown("### Portfolio value")
            for item in project.get("portfolio_value", []):
                st.markdown(f"- {item}")

            st.divider()
            st.metric(
                "Estimated complexity",
                project.get("estimated_complexity", "Not specified"),
            )

            st.download_button(
                label="⬇️ Download project blueprint",
                data=json.dumps(project, indent=2, ensure_ascii=False),
                file_name="repolens_project_blueprint.json",
                mime="application/json",
            )
