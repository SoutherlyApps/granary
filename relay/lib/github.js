// Files the issue. Needs GITHUB_TOKEN (fine-grained: Issues read/write on the
// one repository) and GITHUB_REPO ("owner/name").

const API = process.env.GITHUB_API_URL || "https://api.github.com";

export async function createIssue({ title, body, labels }) {
  const repo = process.env.GITHUB_REPO;
  const token = process.env.GITHUB_TOKEN;
  if (!repo || !token) throw Object.assign(new Error("Reporting is not configured yet (GITHUB_REPO / GITHUB_TOKEN)."), { status: 503 });
  const res = await fetch(`${API}/repos/${repo}/issues`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
      "User-Agent": "granary-report",
    },
    body: JSON.stringify({ title, body, labels }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw Object.assign(new Error(`GitHub refused the issue (${res.status}): ${data.message || "unknown error"}`), { status: 502 });
  }
  return { number: data.number, url: data.html_url };
}
