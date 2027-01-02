"""release.py's fork anchor is a commit SHA, so a history rewrite moves it, and a stale one fails silently.

`PRODUCTS[...]["since"]` is the commit the nightlies count from and the boundary `after_fork()` uses to tell this fork's
tags from upstream's. Nothing in the code notices when that SHA stops being an ancestor of `main`: `git rev-list --count`
still answers, it just counts the whole upstream history instead of the fork's, and `after_fork()` answers False for every
real release. So the nightly number jumps (233 became 2299 in the 2026-11-15 rewrite) and `next_tag` no longer sees the
published release, offering a version that is already out.

Both are silent: no error, no warning, just a wrong number and a duplicate release. This is the check that was missing.

  python -I -B tests/test_release_anchor.py
"""
import importlib.util
import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

spec = importlib.util.spec_from_file_location("release", ROOT / "scripts" / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def git(*args):
    """Run git in the repository, or "" when it fails (release.git() answers None, which reads the same here)."""
    done = subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def is_ancestor(commit, of="HEAD"):
    return git("merge-base", "--is-ancestor", commit, of) is not None and \
        subprocess.run(["git", "merge-base", "--is-ancestor", commit, of], cwd=ROOT).returncode == 0


def needs_history(test):
    """Skip on a contributor's `git clone --depth 1` (CONTRIBUTING.md), which cannot hold the anchor. Never in CI, which
    checks out the whole history: a shallow checkout there is a mistake, and fails"""
    shallow = git("rev-parse", "--is-shallow-repository") == "true"
    return unittest.skipIf(shallow and not os.environ.get("CI"),
                           "a shallow clone: git fetch --unshallow --tags to check the anchor")(test)


class Anchor(unittest.TestCase):
    @needs_history
    def test_the_anchor_is_a_commit_that_exists(self):
        since = release.PRODUCTS["timeLink"]["since"]
        self.assertRegex(since, r"^[0-9a-f]{40}$", "the anchor is a full commit SHA")
        self.assertTrue(git("cat-file", "-t", since) == "commit", "the anchor names a commit that is here")

    @needs_history
    def test_the_anchor_is_an_ancestor_of_main(self):
        """A rewrite moves it. A stale anchor does not fail loudly: it counts all of upstream and hides every release."""
        since = release.PRODUCTS["timeLink"]["since"]
        self.assertTrue(is_ancestor(since, "HEAD"),
                        "the anchor %s is no longer an ancestor of HEAD: a history rewrite moved it, so the nightly "
                        "number counts upstream history and after_fork() rejects every real release. Find the rewritten "
                        "commit with the same tree and subject and update PRODUCTS['timeLink']['since']." % since[:8])

    @needs_history
    def test_the_nightly_number_matches_the_last_published_tag(self):
        """The number is commits since the anchor, so it only makes sense while the anchor is right."""
        since = release.PRODUCTS["timeLink"]["since"]
        counted = int(git("rev-list", "--count", "%s..HEAD" % since) or 0)
        self.assertGreater(counted, 0, "the anchor is behind HEAD, so the count is real")

        # A nightly tag names its own number: nightly-<n>-<short sha>, the commits from the anchor to its commit. With a stale
        # anchor that count is far from every real number, so the two stop agreeing. Counted at the tag, not at HEAD: a hundred
        # commits merged together after the last nightly (#51) are no sign of a stale anchor.
        #
        # Only tags whose commit is on this fork's main count. A clone that ran `git fetch --tags` also carries
        # upstream's nightlies, which number from upstream's own first commit and run far ahead of ours (324-363
        # against our 240); comparing against those fails on a correct anchor. `after_fork()` is not enough to tell
        # them apart - upstream's tags are *after* the fork anchor, so it accepts them too - but their commits are not
        # ancestors of this fork's main, and ours are.
        #
        # (One tag is excluded even then: `nightly-2300-*`, published by CI while the anchor was stale. Its commit is
        # on main, so it passes the ancestor test, and its number is nonsense. Deleting a published release is not this
        # test's business, so it is ignored rather than compared against - the same reason the check is a broad band
        # and not an equality.)
        nights = []
        for tag in git("tag", "-l", "nightly-*").split():
            parts = tag.split("-")
            if len(parts) != 3 or not parts[1].isdigit():
                continue
            commit = git("rev-list", "-n", "1", tag)
            if not commit or not is_ancestor(commit, "HEAD"):
                continue   # (upstream's: not on this fork's main)
            nights.append((int(parts[1]), commit))
        if not nights:
            self.skipTest("no nightly tag on this fork's main to compare against")
        recent = [n for n in nights if n[0] < 1000] or nights   # (see above: 2300 is the rewrite's leftover)
        last, commit = max(recent)
        at_tag = int(git("rev-list", "--count", "%s..%s" % (since, commit)) or 0)
        self.assertEqual(at_tag, last, "nightly %d has %d commits since the anchor: the anchor is probably stale after a "
                                       "rewrite" % (last, at_tag))
        self.assertGreaterEqual(counted, last, "HEAD holds the last nightly, so its own number is no lower")

    def published_stables(self):
        """This fork's stable releases (vX.Y.Z whose commit is on this fork's main), as published_rcs reads its candidates"""
        stables = []
        for tag in git("tag", "-l", "v*").split():
            if "-" in tag or not release.is_version(tag, 0):
                continue
            commit = git("rev-list", "-n", "1", tag)
            if commit and is_ancestor(commit, "HEAD"):
                stables.append(tag)
        return stables

    def published_rcs(self):
        """This fork's release candidates, newest first. Read from the tags rather than named, so publishing a new
        candidate does not break the test that guards the anchor.

        Only tags whose commit is on this fork's main count: a clone that ran `git fetch --tags` also carries
        upstream's candidates (v2.0.8-rc.*, v3.0.0-rc.*), which sort above ours and are not this fork's releases.
        """
        rcs = []
        for tag in git("tag", "-l", "v*-rc.*").split():
            if not release.is_version(tag, 0):
                continue
            commit = git("rev-list", "-n", "1", tag)
            if commit and is_ancestor(commit, "HEAD"):
                rcs.append(tag)
        return sorted(rcs, key=release.version_key, reverse=True)

    def test_after_fork_accepts_a_real_release(self):
        """The predicate the tag logic leans on: a published release must be this fork's."""
        rcs = self.published_rcs()
        if not rcs:
            self.skipTest("no release candidate here (git fetch --tags)")
        self.assertTrue(release.after_fork(rcs[0]),
                        "after_fork() rejects %s, which this fork published: a stale anchor" % rcs[0])

    def test_next_tag_does_not_offer_a_version_already_published(self):
        """The consequence of a stale anchor: a duplicate release of a version that is already out."""
        existing = [t for t in git("tag", "-l").split() if t]
        rcs = self.published_rcs()
        if not rcs:
            self.skipTest("no release candidate here (git fetch --tags)")
        newest = rcs[0]
        offered = release.next_tag(existing, 0)
        self.assertNotEqual(offered, newest,
                            "next_tag offers %s again, which is already published" % newest)
        self.assertNotIn(offered, existing, "next_tag offers %s, which is already tagged" % offered)
        base, _, n = newest.partition("-rc.")
        released = [t for t in self.published_stables() if release.version_key(t) >= release.version_key(base)]
        if released:
            # (a stable at or above the newest candidate's version is out, v0.5.0 after v0.3.0-rc.1: the series is over,
            # and the next candidate is the first of the version the commits since that stable call for)
            self.assertEqual(offered, release.required(0)[0] + "-rc.1",
                             "after %s, the next candidate starts the next version's series" % max(released, key=release.version_key))
        else:
            # (the next candidate is the one after the newest that is out: rc.2 published means rc.3 is next)
            self.assertEqual(offered, "%s-rc.%d" % (base, int(n) + 1),
                             "the next candidate follows %s, the newest that is out" % newest)

    def test_the_launcher_has_no_anchor(self):
        """The launcher counts from its repository's first commit, so it has nothing to go stale."""
        self.assertIsNone(release.PRODUCTS["launcher"]["since"])


if __name__ == "__main__":
    unittest.main()
