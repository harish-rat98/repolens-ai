
import os

from mcp.server.fastmcp import FastMCP

from .github_client import (
    get_repository_files,
    get_file_content,
    get_archive_file_content,
)

mcp = FastMCP("RepoLens GitHub Server")


@mcp.tool()
def list_repository_files(repo_url: str) -> dict:
    """List all files in a public GitHub repository."""

    inventory = get_repository_files(repo_url)

    return {
        "repository": inventory["repository"],
        "default_branch": inventory["default_branch"],
        "total_files": inventory["total_files"],
        "source": inventory.get("source", "github_api"),
        "files": [
            {
                "path": item["path"],
                "size": item["size"]
            }
            for item in inventory["files"]
        ]
    }


@mcp.tool()
def read_repository_file(
    repo_url: str,
    file_path: str
) -> str:
    """Read a supported text file from a public GitHub repository."""

    # 1. Retrieve repository inventory
    inventory = get_repository_files(repo_url)

    # 2. Verify that the requested file exists
    file_info = next(
        (
            item for item in inventory["files"]
            if item["path"] == file_path
        ),
        None
    )

    if file_info is None:
        return (
            f"ERROR: File '{file_path}' does not exist. "
            "Use list_repository_files to retrieve valid paths. "
            "Do not guess or invent file paths."
        )

    # 3. Validate file size
    if file_info["size"] > 20000:
        return "File exceeds the 20 KB reading limit."

    # 4. Validate file extension
    allowed_extensions = {
        ".md", ".py", ".json", ".yaml", ".yml",
        ".toml", ".txt", ".sh", ".js", ".ts",
        ".tsx", ".jsx", ".html", ".css", ".sql",
        ".ipynb"
    }

    extension = os.path.splitext(file_path)[1].lower()

    if extension not in allowed_extensions:
        return "Unsupported file type."

    # 5. Extract repository owner and name
    owner, repo_name = inventory["repository"].split("/", 1)

    # 6. Read from ZIP cache if this inventory came from ZIP
    if inventory.get("source") == "github_zip_archive":
        content = get_archive_file_content(
            repo_url,
            file_path
        )

    else:
        # 7. Otherwise retrieve through raw GitHub
        content = get_file_content(
            owner,
            repo_name,
            file_path,
            branch=inventory["default_branch"],
            repo_url=repo_url
        )

    return content


if __name__ == "__main__":
    mcp.run(transport="stdio")
