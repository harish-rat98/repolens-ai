
import base64
import io
import re
import zipfile
import requests

from urllib.parse import urlparse, quote


GITHUB_API = "https://api.github.com"
TIMEOUT = 30

# Cache downloaded repository contents
_REPOSITORY_CACHE = {}


def parse_repository_url(repo_url):
    """Validate and extract owner and repository name."""

    parsed_url = urlparse(repo_url.strip())

    if (
        parsed_url.scheme != "https"
        or parsed_url.netloc != "github.com"
    ):
        raise ValueError(
            "Please provide a valid HTTPS GitHub repository URL."
        )

    parts = [
        p for p in parsed_url.path.strip("/").split("/") if p
    ]

    if len(parts) != 2:
        raise ValueError(
            "Expected URL format: https://github.com/owner/repo"
        )

    owner, repo = parts
    repo = repo.removesuffix(".git")

    return owner, repo


def download_repository_archive(repo_url):
    """
    Download and extract a public GitHub repository ZIP archive.
    Used as a fallback when GitHub API access is rate-limited.
    """

    owner, repo = parse_repository_url(repo_url)

    session = requests.Session()
    session.headers.update({
        "User-Agent": "RepoLens-AI"
    })

    # Discover the default branch from the repository webpage.
    page_url = f"https://github.com/{owner}/{repo}"
    page_response = session.get(page_url, timeout=TIMEOUT)
    page_response.raise_for_status()

    branch_match = re.search(
        r'"defaultBranch"\s*:\s*"([^"]+)"',
        page_response.text
    )

    branches = (
        [branch_match.group(1)]
        if branch_match
        else ["main", "master"]
    )

    last_error = None

    for branch in branches:

        archive_url = (
            f"https://codeload.github.com/"
            f"{owner}/{repo}/zip/refs/heads/{quote(branch, safe='')}"
        )

        try:
            response = session.get(
                archive_url,
                timeout=120
            )
            response.raise_for_status()

            # Protect against excessively large archives.
            if len(response.content) > 100 * 1024 * 1024:
                raise ValueError(
                    "Repository archive exceeds 100 MB limit."
                )

            files = {}

            with zipfile.ZipFile(
                io.BytesIO(response.content)
            ) as archive:

                for item in archive.infolist():

                    if item.is_dir():
                        continue

                    if item.file_size > 30_000 or item.file_size == 0:
                        continue

                    parts = item.filename.split("/", 1)

                    if len(parts) != 2:
                        continue

                    file_path = parts[1]

                    try:
                        content = archive.read(item.filename).decode(
                            "utf-8"
                        )
                    except UnicodeDecodeError:
                        continue

                    files[file_path] = content

            result = {
                "repository": f"{owner}/{repo}",
                "default_branch": branch,
                "total_files": len(files),
                "files": [
                    {
                        "path": path,
                        "sha": None,
                        "size": len(content.encode("utf-8")),
                        "url": None
                    }
                    for path, content in files.items()
                ],
                "contents": files,
                "source": "github_zip_archive"
            }

            _REPOSITORY_CACHE[repo_url] = result

            session.close()
            return result

        except Exception as exc:
            last_error = exc

    session.close()

    raise RuntimeError(
        f"Could not download repository archive: {last_error}"
    )


def get_archive_file_content(repo_url, file_path):
    """Retrieve a file from the cached ZIP archive."""

    if repo_url not in _REPOSITORY_CACHE:
        download_repository_archive(repo_url)

    files = _REPOSITORY_CACHE[repo_url]["contents"]

    if file_path not in files:
        raise FileNotFoundError(
            f"File not found: {file_path}"
        )

    return files[file_path]


def get_repository_files(repo_url):
    """
    Retrieve metadata and file inventory from GitHub.

    Falls back to ZIP archive download if API rate limits
    are encountered.
    """

    owner, repo = parse_repository_url(repo_url)

    session = requests.Session()
    session.headers.update({
        "Accept": "application/vnd.github+json",
        "User-Agent": "RepoLens-AI"
    })

    try:
        # 1. Repository metadata
        repo_api_url = f"{GITHUB_API}/repos/{owner}/{repo}"

        response = session.get(
            repo_api_url,
            timeout=TIMEOUT
        )
        response.raise_for_status()

        repo_data = response.json()
        default_branch = repo_data["default_branch"]

        # 2. Branch reference
        branch_url = (
            f"{GITHUB_API}/repos/{owner}/{repo}/git/ref/heads/"
            f"{quote(default_branch, safe='')}"
        )

        branch_response = session.get(
            branch_url,
            timeout=TIMEOUT
        )
        branch_response.raise_for_status()

        commit_sha = branch_response.json()["object"]["sha"]

        # 3. Commit details
        commit_url = (
            f"{GITHUB_API}/repos/{owner}/{repo}/git/commits/"
            f"{commit_sha}"
        )

        commit_response = session.get(
            commit_url,
            timeout=TIMEOUT
        )
        commit_response.raise_for_status()

        tree_sha = commit_response.json()["tree"]["sha"]

        # 4. Complete repository tree
        tree_url = (
            f"{GITHUB_API}/repos/{owner}/{repo}/git/trees/"
            f"{tree_sha}"
        )

        tree_response = session.get(
            tree_url,
            params={"recursive": "1"},
            timeout=TIMEOUT
        )
        tree_response.raise_for_status()

        tree_data = tree_response.json()

        if tree_data.get("truncated"):
            raise RuntimeError(
                "GitHub returned a truncated repository tree."
            )

        # 5. Extract files
        files = []

        for item in tree_data["tree"]:

            if item["type"] == "blob":

                files.append({
                    "path": item["path"],
                    "sha": item["sha"],
                    "size": item["size"],
                    "url": item["url"]
                })

        return {
            "repository": repo_data["full_name"],
            "description": repo_data.get("description"),
            "default_branch": default_branch,
            "commit_sha": commit_sha,
            "tree_sha": tree_sha,
            "total_files": len(files),
            "files": files,
            "source": "github_api"
        }

    except requests.exceptions.HTTPError as exc:

        if (
            exc.response is not None
            and exc.response.status_code in (403, 429)
        ):
            print(
                "GitHub API rate limit reached. "
                "Switching to ZIP archive retrieval..."
            )

            return download_repository_archive(repo_url)

        raise

    finally:
        session.close()


def get_file_content(
    owner,
    repo,
    file_path,
    branch="main",
    repo_url=None
):
    """
    Retrieve a public GitHub file using raw.githubusercontent.com.

    Falls back to the ZIP archive if raw file retrieval
    encounters a rate limit.
    """

    encoded_path = quote(file_path, safe="/")
    encoded_branch = quote(branch, safe="/")

    url = (
        f"https://raw.githubusercontent.com/"
        f"{owner}/{repo}/{encoded_branch}/{encoded_path}"
    )

    try:
        response = requests.get(
            url,
            timeout=TIMEOUT
        )
        response.raise_for_status()

        return response.text

    except requests.exceptions.HTTPError as exc:

        if (
            exc.response is not None
            and exc.response.status_code in (403, 429)
        ):
            if repo_url is None:
                repo_url = f"https://github.com/{owner}/{repo}"

            print(
                "Raw GitHub retrieval failed. "
                "Switching to ZIP archive..."
            )

            return get_archive_file_content(
                repo_url,
                file_path
            )

        raise


import io
import re
import zipfile
import requests

# In-memory cache: repository URL -> extracted files
_REPOSITORY_CACHE = {}


def download_repository_archive(repo_url):
    """
    Download a public GitHub repository as a ZIP archive.
    Does not require GitHub API authentication.
    """

    match = re.match(
        r"https://github\.com/([^/]+)/([^/]+)/?$",
        repo_url.strip()
    )

    if not match:
        raise ValueError("Invalid GitHub repository URL")

    owner, repo = match.groups()
    repo = repo.removesuffix(".git")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "RepoLens-AI"
    })

    # Discover the default branch from the public repository page.
    page_url = f"https://github.com/{owner}/{repo}"
    page_response = session.get(page_url, timeout=30)
    page_response.raise_for_status()

    branch_match = re.search(
        r'"defaultBranch"\s*:\s*"([^"]+)"',
        page_response.text
    )

    branches = (
        [branch_match.group(1)]
        if branch_match
        else ["main", "master"]
    )

    last_error = None

    for branch in branches:
        archive_url = (
            f"https://codeload.github.com/"
            f"{owner}/{repo}/zip/refs/heads/{branch}"
        )

        try:
            response = session.get(
                archive_url,
                timeout=120
            )
            response.raise_for_status()

            if len(response.content) > 100 * 1024 * 1024:
                raise ValueError("Repository archive exceeds 100 MB limit")

            with zipfile.ZipFile(
                io.BytesIO(response.content)
            ) as archive:

                files = {}

                for item in archive.infolist():

                    if item.is_dir():
                        continue

                    # Avoid unsafe paths and excessively large files.
                    if (
                        item.file_size > 30_000
                        or item.file_size == 0
                    ):
                        continue

                    parts = item.filename.split("/", 1)

                    if len(parts) != 2:
                        continue

                    file_path = parts[1]

                    if not file_path:
                        continue

                    files[file_path] = archive.read(
                        item.filename
                    ).decode("utf-8", errors="replace")

            result = {
                "repository": f"{owner}/{repo}",
                "default_branch": branch,
                "total_files": len(files),
                "files": [
                    {
                        "path": path,
                        "size": len(content.encode("utf-8"))
                    }
                    for path, content in files.items()
                ],
                "contents": files,
                "source": "github_zip_archive"
            }

            _REPOSITORY_CACHE[repo_url] = result

            return result

        except Exception as exc:
            last_error = exc

    raise RuntimeError(
        f"Could not download repository archive: {last_error}"
    )


def get_archive_file_content(repo_url, file_path):
    """Read a file from the cached repository archive."""

    if repo_url not in _REPOSITORY_CACHE:
        download_repository_archive(repo_url)

    files = _REPOSITORY_CACHE[repo_url]["contents"]

    if file_path not in files:
        raise FileNotFoundError(
            f"File not found in repository: {file_path}"
        )

    return files[file_path]
