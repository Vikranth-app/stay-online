"""Zero-dependency GitHub Releases update checker for Stay Online."""

from __future__ import annotations

from dataclasses import dataclass
import json
import urllib.error
import urllib.request


@dataclass(frozen=True)
class UpdateInfo:
    """Result of checking GitHub Releases for a newer version."""

    available: bool
    current_version: str
    latest_version: str
    download_url: str
    release_notes: str = ""


def parse_version(tag: str) -> tuple[int, ...]:
    """Parse a semantic version string like 'v1.2.3' into a comparable integer tuple."""
    cleaned = tag.strip().lstrip("vV")
    parts: list[int] = []
    for segment in cleaned.split("."):
        digits = ""
        for ch in segment:
            if ch.isdigit():
                digits += ch
            else:
                break
        parts.append(int(digits) if digits else 0)
    return tuple(parts) if parts else (0,)


def check_latest_release(
    repo: str,
    current_version: str,
    timeout: float = 5.0,
) -> UpdateInfo:
    """Query GitHub's latest release API for `repo` ('owner/name')."""
    repo = repo.strip().strip("/")
    if not repo or "/" not in repo:
        raise ValueError("GITHUB_REPO is not configured (expected 'owner/repo').")

    api_url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"StayOnline/{current_version}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    latest_tag = str(payload.get("tag_name", current_version))
    html_url = str(payload.get("html_url", f"https://github.com/{repo}/releases/latest"))
    notes = str(payload.get("body", "")).strip()

    # Prefer direct .exe asset link if attached to the release
    download_url = html_url
    for asset in payload.get("assets", []):
        name = str(asset.get("name", "")).lower()
        if name.endswith(".exe"):
            download_url = str(asset.get("browser_download_url", html_url))
            break

    is_newer = parse_version(latest_tag) > parse_version(current_version)
    return UpdateInfo(
        available=is_newer,
        current_version=current_version,
        latest_version=latest_tag.lstrip("vV"),
        download_url=download_url,
        release_notes=notes,
    )
