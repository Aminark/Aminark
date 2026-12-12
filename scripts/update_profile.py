"""Refresh public, merged contributions to repositories owned by others."""

from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

USER = "Aminark"
QUERY = f"is:public is:pr is:merged author:{USER} -user:{USER}"
START = "<!-- contributions:start -->"
END = "<!-- contributions:end -->"
FEATURED = 6
LABELS = {
    "ant-design/pro-components": "Pro Components",
    "umijs/umi": "Umi",
    "aerkalov/ebooklib": "EbookLib",
    "react-hook-form/react-hook-form": "React Hook Form",
    "ant-design/ant-design": "Ant Design",
    "alibaba/hooks": "ahooks",
    "baomidou/mybatis-plus": "MyBatis-Plus",
    "codecentric/spring-boot-admin": "Spring Boot Admin",
    "youzan/vant": "Vant",
    "apache/commons-lang": "Apache Commons Lang",
}


def request_page(page):
    params = urlencode({"q": QUERY, "per_page": 100, "page": page,
                        "sort": "created", "order": "asc"})
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Aminark-profile"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    request = Request("https://api.github.com/search/issues?" + params, headers=headers)
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                data = json.load(response)
            if data.get("incomplete_results"):
                raise RuntimeError("GitHub returned incomplete search results")
            return data
        except (HTTPError, URLError, RuntimeError):
            if attempt == 2:
                raise
            time.sleep(10 * (attempt + 1))


def fetch_contributions(fetch=request_page):
    first = fetch(1)
    total = first["total_count"]
    if first.get("incomplete_results") or total > 1000:
        raise RuntimeError("Search is incomplete; keeping the existing profile")
    items = list(first["items"])
    for page in range(2, (total + 99) // 100 + 1):
        result = fetch(page)
        if result.get("incomplete_results") or result["total_count"] != total:
            raise RuntimeError("Search changed during pagination; try again later")
        items.extend(result["items"])
    if len(items) != total or len({item["id"] for item in items}) != total:
        raise RuntimeError("Search is missing or repeating results")
    counts = Counter()
    for item in items:
        repo = item["repository_url"].removeprefix("https://api.github.com/repos/")
        if (not re.fullmatch(r"[\w.-]+/[\w.-]+", repo)
                or repo.split("/")[0].lower() == USER.lower()
                or item["user"]["login"].lower() != USER.lower()
                or not item.get("pull_request", {}).get("merged_at")):
            raise RuntimeError("Unexpected contribution in search results")
        counts[repo] += 1
    return counts


def pulls_url(repo):
    return f"https://github.com/{repo}/pulls?" + urlencode(
        {"q": f"is:pr is:merged author:{USER}"})


def pull_link(repo, content):
    return (f'<a href="{pulls_url(repo)}" title="Merged PRs in {repo}">'
            f'{content}</a>')


def project_name(repo):
    return LABELS.get(repo, repo.split("/")[1])


def pr_count(value):
    return f"{value} PR" if value == 1 else f"{value} PRs"


def bar(count, peak, width=46):
    # One shared scale with eighth-block precision. A tiny nonzero count stays visible.
    units = max(1, round(count * width * 8 / peak))
    full, fraction = divmod(units, 8)
    return "█" * full + ("▏▎▍▌▋▊▉"[fraction - 1] if fraction else "")


def ranking(repos, counts):
    names = [project_name(repo) for repo in repos]
    label_width = max(map(len, names))
    count_width = max(len(pr_count(counts[repo])) for repo in repos)
    peak = max(counts[repo] for repo in repos)
    rows = []
    for repo, name in zip(repos, names):
        value = pr_count(counts[repo])
        link = pull_link(repo, f"<strong>{value}</strong>")
        padding = " " * (count_width - len(value))
        meter = (f'<a href="https://github.com/{repo}" aria-label="{name} repository" '
                 f'title="{repo}">{bar(counts[repo], peak)}</a>')
        rows.append(f'<strong>{name.ljust(label_width)}</strong>    {padding}{link}    {meter}')
    return "<pre>" + "\n".join(rows) + "</pre>"


def project_grid(repos, counts):
    columns = 2
    rows = ["<table>"]
    for start in range(0, len(repos), columns):
        group = repos[start:start + columns]
        rows.append("  <tr>")
        for repo in group:
            name = (project_name(repo).replace("Components", "Compo&shy;nents")
                    .replace("huggingface.js", "hugging<wbr>face.js"))
            value = pull_link(repo, counts[repo])
            size = 'width="840" colspan="2"' if len(group) == 1 else 'width="420"'
            rows.append(f'    <td {size} valign="top">{name} {value}</td>')
        rows.append("  </tr>")
    rows.append("</table>")
    return "\n".join(rows)


def render_section(counts, day):
    search_url = "https://github.com/search?" + urlencode({"q": QUERY, "type": "pullrequests"})
    ranked = sorted(counts, key=lambda repo: (-counts[repo], repo))
    total = sum(counts.values())
    merged = "merged PR" if total == 1 else "merged PRs"
    projects = "project" if len(ranked) == 1 else "projects"
    blocks = [
        START,
        f"**Open source** · [**{total} {merged}**]({search_url}) · {len(ranked)} {projects}",
    ]
    if ranked:
        blocks.append(ranking(ranked[:FEATURED], counts))
    others = ranked[FEATURED:]
    if others:
        count = sum(counts[repo] for repo in others)
        projects = "project" if len(others) == 1 else "projects"
        blocks.append(
            f"<details>\n<summary>{len(others)} more {projects} · {pr_count(count)}</summary>\n\n"
            + project_grid(others, counts)
            + "\n\n</details>"
        )
    blocks.append(f"<!-- refreshed: {day} -->\n{END}")
    return "\n\n".join(blocks)


def update_readme(path, counts, day):
    original = path.read_text()
    if original.count(START) != 1 or original.count(END) != 1:
        raise RuntimeError("README contribution markers are missing or duplicated")
    start, end = original.index(START), original.index(END)
    if end < start:
        raise RuntimeError("README contribution markers are reversed")
    updated = original[:start] + render_section(counts, day) + original[end + len(END):]
    if updated != original:
        path.write_text(updated)


if __name__ == "__main__":
    counts = fetch_contributions()
    update_readme(Path(__file__).resolve().parents[1] / "README.md", counts,
                  datetime.now(timezone.utc).date().isoformat())
    print(f"{sum(counts.values())} merged PRs across {len(counts)} projects")
