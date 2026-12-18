"""The Tasteful link: an agent's skills are Tasteful tastes, fetched as raw Markdown into SKILLS.md."""

from __future__ import annotations

import httpx

SKILL_CAP = 64 * 1024


def _get(url: str, path: str, key: str = "", timeout: float = 8) -> httpx.Response:
    headers = {"Authorization": "Bearer " + key} if key else {}
    return httpx.get(url + path, headers=headers, timeout=timeout, follow_redirects=False)


def check(url: str, key: str) -> tuple[bool, str]:
    """Health, then one call with the key."""
    try:
        r = _get(url, "/api/v1/health")
        if r.status_code != 200 or not r.json().get("ok"):
            return False, f"Tasteful answered {r.status_code}."
        r = _get(url, "/api/v1/me", key)
        if r.status_code in (401, 403):
            return False, "Tasteful didn't accept the key."
        if r.status_code != 200:
            return False, f"Tasteful answered {r.status_code} with the key."
        return True, ""
    except (httpx.HTTPError, ValueError, AttributeError) as e:
        return False, f"Can't reach Tasteful: {type(e).__name__}."


def skills_text(url: str, key: str, skills: list[str]) -> str:
    if not skills:
        return "# Skills\n\nNo skills yet. Add Tasteful keys under '## Skills' in AGENT.md.\n"
    parts = []
    for k in skills:
        cat, _, slug = k.partition("/")
        try:
            r = _get(url, f"/api/v1/tastes/{cat}/{slug}/raw", key, timeout=5)
            if r.status_code != 200:
                raise RuntimeError(f"Tasteful answered {r.status_code}")
            body = r.text.strip()
            if len(body) > SKILL_CAP:
                body = body[:SKILL_CAP - 1] + "…"
        except (httpx.HTTPError, RuntimeError) as e:
            reason = str(e) if isinstance(e, RuntimeError) else f"can't reach Tasteful ({type(e).__name__})"
            body = f"Couldn't fetch this skill: {reason}."
        parts.append(f"# {k}\n\n{body}\n")
    return "\n".join(parts)
