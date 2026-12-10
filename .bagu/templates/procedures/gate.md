**Run the gate.**

```bash
@@commands.gate@@
```

The gate is the only verdict on the change; no AI review replaces it. It must be green before you
call the work done and before every push.

- **Never push red.** When the gate fails, fix the cause and run it again.
- **Never use `git push --no-verify`**, with no exception. When a hook fails on what looks like a
  false positive, fix the root cause or verify from a clean worktree.
@@if commands.format@@
- A formatting failure is fixed by `@@commands.format@@`, then the gate again.
@@endif@@
- Fix a failure with a real change, not by loosening a check, raising a threshold, or skipping a
  test.
