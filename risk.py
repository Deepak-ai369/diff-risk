#!/usr/bin/env python3
"""risk - read a pull-request diff and flag what a reviewer should look at first.

    git diff origin/main...HEAD > pr.diff
    python3 risk.py pr.diff
    python3 risk.py pr.diff --json
    python3 risk.py --selftest

Rules, each with the reason it matters:
  public API change      a removed or renamed public function/class breaks callers
  dependency added       a new line in a manifest pulls in code nobody reviewed
  tests missing          source changed with no test file in the same diff
  big function growth    a hunk that adds more than 40 lines to one file
  error handling removed a deleted except/try or catch block
  secret-shaped string   a token-looking literal in an added line

Standard library only. No model, no network: the checks are deterministic so a
reviewer can argue with them.
"""

import argparse
import json
import re
import sys

RULES = []


def rule(name, weight, reason):
    def wrap(fn):
        RULES.append((name, weight, reason, fn))
        return fn
    return wrap


def files(diff):
    """Split a unified diff into per-file records."""
    out = []
    current = None
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current = {"path": line[6:], "added": [], "removed": [], "hunks": 0}
            out.append(current)
        elif line.startswith("@@") and current:
            current["hunks"] += 1
        elif current and line.startswith("+") and not line.startswith("+++"):
            current["added"].append(line[1:])
        elif current and line.startswith("-") and not line.startswith("---"):
            current["removed"].append(line[1:])
    return out


@rule("public API change", 3, "a removed or renamed public symbol breaks every caller")
def public_api(f):
    pattern = re.compile(r"^\s*(?:public\s+)?(?:def|class|func|interface|public\s+\w+\s+\w+\s*\()")
    hits = [line for line in f["removed"] if pattern.search(line)]
    return hits[:3]


@rule("dependency added", 3, "a new dependency is code nobody on the team reviewed")
def dependency(f):
    manifests = ("package.json", "requirements.txt", "pom.xml", "build.gradle",
                 "go.mod", "Cargo.toml", "pyproject.toml")
    if not f["path"].endswith(manifests):
        return []
    return [line.strip() for line in f["added"] if line.strip() and not line.strip().startswith(("#", "//"))][:3]


@rule("secret-shaped string", 3, "a token in the diff is a token in the history")
def secret(f):
    pattern = re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*[\"'][^\"']{8,}")
    return [line.strip() for line in f["added"] if pattern.search(line)][:3]


@rule("error handling removed", 2, "a deleted catch or except is a failure path that now falls through")
def error_handling(f):
    pattern = re.compile(r"^\s*(except|catch|rescue|finally)\b")
    return [line.strip() for line in f["removed"] if pattern.search(line)][:3]


@rule("big change", 1, "more than 40 added lines in one file is more than a review can hold")
def big_change(f):
    return ["%d lines added" % len(f["added"])] if len(f["added"]) > 40 else []


def tests_missing(parsed):
    """Source changed, no test file in the diff."""
    touched_tests = any("test" in f["path"].lower() or "spec" in f["path"].lower() for f in parsed)
    sources = [f for f in parsed if f["path"].endswith((".py", ".java", ".js", ".ts", ".go"))]
    if sources and not touched_tests:
        return [{"file": f["path"], "rule": "tests missing", "weight": 2,
                 "why": "source changed with no test in the same diff",
                 "detail": ["source changed, no test file in the diff"]}
                for f in sources[:3]]
    return []


def review(diff):
    parsed = files(diff)
    findings = []
    for f in parsed:
        for name, weight, reason, check in RULES:
            hits = check(f)
            if hits:
                findings.append({"file": f["path"], "rule": name, "weight": weight,
                                 "why": reason, "detail": hits})
    findings.extend(tests_missing(parsed))
    findings.sort(key=lambda x: -x["weight"])
    return {"files": len(parsed), "findings": findings,
            "score": sum(f["weight"] for f in findings)}


SAMPLE = """diff --git a/app/api.py b/app/api.py
--- a/app/api.py
+++ b/app/api.py
@@ -1,6 +1,7 @@
+import stripe
+API_KEY = "sk_live_9f8a7b6c5d4e3f2a1b"
 def create_charge(amount):
-    if amount <= 0:
-        raise ValueError("amount")
+    return stripe.Charge.create(amount=amount, api_key=API_KEY)
-    except ValueError as exc:
-        return {"error": str(exc)}
"""


def selftest():
    failures = 0

    def check(name, got, want):
        nonlocal failures
        if got != want:
            failures += 1
            print("FAIL %s: got %r want %r" % (name, got, want))

    result = review(SAMPLE)
    rules = {f["rule"] for f in result["findings"]}
    check("files", result["files"], 1)
    check("api_absent", "public API change" in rules, False)
    check("secret", "secret-shaped string" in rules, True)
    check("tests", any(f["rule"] == "tests missing" for f in result["findings"]), True)
    check("error", "error handling removed" in rules, True)
    check("score_positive", result["score"] > 0, True)
    check("sorted", result["findings"] == sorted(result["findings"], key=lambda f: -f["weight"]), True)
    check("clean_diff", review("").get("score"), 0)
    api_diff = """--- a/api.py
+++ b/api.py
@@ -1,3 +1,3 @@
- def create_charge(amount):
+ def create_charge(amount, currency):
"""
    check("api_flagged", review(api_diff)["findings"][0]["rule"], "public API change")
    print("%d checks failed" % failures if failures else "all checks passed")
    return 1 if failures else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Flag risky changes in a pull-request diff.")
    parser.add_argument("diff", nargs="?", help="unified diff file (or - for stdin)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.diff:
        parser.error("give a diff file, or --selftest")
    text = sys.stdin.read() if args.diff == "-" else open(args.diff, encoding="utf-8").read()
    result = review(text)
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print("%d files, risk score %d" % (result["files"], result["score"]))
    for finding in result["findings"]:
        print("\n%-22s %s" % (finding["rule"], finding["file"]))
        print("  why: %s" % finding["why"])
        for detail in finding["detail"]:
            print("  - %s" % detail)
    return 0


if __name__ == "__main__":
    sys.exit(main())
