
import re


def extract_file_references(report: str) -> set[str]:
    """Extract likely repository paths from Markdown backticks."""

    references = set(re.findall(r"`([^`]+)`", report))

    ignored = {
        "10/10 passing",
        "json",
        "python",
        "bash",
        "text",
    }

    return {
        ref.strip()
        for ref in references
        if ref.strip() not in ignored
        and "/" in ref
        and not ref.startswith("http")
    }


def verify_file_references(
    report: str,
    repository_files: list[dict],
) -> dict:
    """
    Verify whether referenced files or directories
    exist in the repository inventory.
    """

    actual_files = {
        item["path"] for item in repository_files
    }

    verified = []
    unverified = []

    for reference in sorted(extract_file_references(report)):

        if reference in actual_files:
            verified.append({
                "reference": reference,
                "type": "file",
            })

        elif any(
            path.startswith(reference.rstrip("/") + "/")
            for path in actual_files
        ):
            verified.append({
                "reference": reference,
                "type": "directory",
            })

        else:
            unverified.append(reference)

    return {
        "total_references": len(verified) + len(unverified),
        "verified_count": len(verified),
        "unverified_count": len(unverified),
        "verified": verified,
        "unverified": unverified,
    }



def resolve_reference(
    reference: str,
    repository_files: list[dict],
) -> dict:
    """Resolve an incorrect path using its filename."""

    actual_files = {
        item["path"] for item in repository_files
    }

    if reference in actual_files:
        return {
            "status": "exact_match",
            "actual_path": reference,
        }

    filename = reference.rstrip("/").split("/")[-1]

    matches = [
        path
        for path in actual_files
        if path.split("/")[-1] == filename
    ]

    if len(matches) == 1:
        return {
            "status": "path_mismatch",
            "reported_path": reference,
            "actual_path": matches[0],
        }

    if len(matches) > 1:
        return {
            "status": "ambiguous",
            "reported_path": reference,
            "possible_paths": matches,
        }

    return {
        "status": "not_found",
        "reported_path": reference,
    }




def retrieve_evidence(
    references: list[str],
    repository_files: list[dict],
    owner: str,
    repo_name: str,
) -> list[dict]:
    """Retrieve the actual contents of referenced repository files."""

    from .github_client import get_file_content

    file_index = {
        item["path"]: item
        for item in repository_files
    }

    evidence = []

    for reference in references:

        resolution = resolve_reference(
            reference,
            repository_files
        )

        actual_path = resolution.get("actual_path")

        if not actual_path:
            evidence.append({
                "reference": reference,
                "status": resolution["status"],
                "content": None,
            })
            continue

        file_info = file_index[actual_path]

        if file_info["size"] > 30000:
            evidence.append({
                "reference": reference,
                "actual_path": actual_path,
                "status": "file_too_large",
                "content": None,
            })
            continue

        try:
            content = get_file_content(
                owner,
                repo_name,
                actual_path
            )

            evidence.append({
                "reference": reference,
                "actual_path": actual_path,
                "status": "retrieved",
                "content": content,
            })

        except Exception as exc:
            evidence.append({
                "reference": reference,
                "actual_path": actual_path,
                "status": "retrieval_failed",
                "error": str(exc),
            })

    return evidence
