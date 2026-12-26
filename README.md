# risk

Read a pull-request diff and say what a reviewer should look at first.

AI review tools are good at the parts of a change that need judgement. The parts that do not need judgement are cheaper to catch with rules, and a rule can be argued with. This is the rules half: it reads a unified diff and flags the handful of things that make a change expensive to get wrong.

```
git diff origin/main...HEAD > pr.diff
python3 risk.py pr.diff
python3 risk.py pr.diff --json
python3 risk.py --selftest
```

Standard library only. No model, no network.

## What it flags

| rule | weight | why it matters |
| --- | --- | --- |
| public API change | 3 | a removed or renamed public function or class breaks every caller |
| dependency added | 3 | a new dependency is code nobody on the team reviewed |
| secret-shaped string | 3 | a token in the diff is a token in the history |
| error handling removed | 2 | a deleted catch or except is a failure path that now falls through |
| tests missing | 2 | source changed with no test file in the same diff |
| big change | 1 | more than 40 added lines in one file is more than a review can hold |

## On a real diff

A Java change that renames a public method, adds a key literal and drops a catch:

```
$ python3 risk.py pr.diff
1 files, risk score 8

public API change      src/main/java/com/x/Api.java
  why: a removed or renamed public symbol breaks every caller
  -     public String charge(int amount) {

secret-shaped string   src/main/java/com/x/Api.java
  why: a token in the diff is a token in the history
  - String apiKey = "sk_live_9f8a7b6c5d4e3f2a1b";

tests missing          src/main/java/com/x/Api.java
  why: source changed with no test in the same diff
  - source changed, no test file in the diff
```

`--json` returns the same findings with a score, so a CI job can fail the build above a threshold instead of a human reading it.

## What it is not

- It does not understand the change. It is the floor, not the reviewer: everything here is a fact about the diff text, and the interesting bugs are not.
- The public-API rule reads the shape of a definition, not a language grammar. It will miss a change spelled unusually and it does not know your module's real public surface.
- No blame, no history, no tests run. Just the diff.
