## Purpose

<!-- What this pull request does and why, in one or two sentences. -->

## What changed

<!-- Files and behavior. Say what a caller, the designer or an Arm build sees differently, or that nothing changes. -->

## Embedded impact

<!-- What reaches an Arm build and how much, or "nothing does". Give the size delta per object
     (archive, RAM, stack frame) against the ceilings, or "no library object changed". -->

## Golden frames

<!-- "None changed", or each changed golden by name and why the change is meant to change it. -->

## Proof

<!-- Name the head you tested and what ran. Say what each job covered: Windows ran, Linux compiled
     or ran, not run. A new or fixed behavior shows its test failing without the change and passing with it. -->

- Head tested:
- CI run id:
- Counts (ctest, script tests, designer Core / App / Service):
- Test that fails without the change, and the run that shows it:

## Definition of done

See [.github/CONTRIBUTING.md](/.github/CONTRIBUTING.md). Tick only what is true at this head.

- [ ] The body names the purpose, the change, the embedded impact and the proof
- [ ] `Merge gate` is green at this head, or the red is named and not caused by this change
- [ ] Format, complexity and count-down checks are clean on what changed (run locally)
- [ ] New behavior has a test that failed without the change
- [ ] Changed goldens are named above with the reason, or none changed
- [ ] Arm sizes are within the ceilings, and the delta per object is above
- [ ] Every list the change touches is updated here (CONTRIBUTING.md, "Same-PR lists"; the widget registry if a widget changed)
- [ ] No suppression, skipped or retried test, `continue-on-error`, raised ceiling, allow-list entry or count
- [ ] No Actions artifacts and no hosted runner
- [ ] Documentation is current
- [ ] A second session reviewed it and the review is written below

## Not verified

<!-- Anything you did not run or could not check, plainly. -->

## Review

<!-- The second session's review, written here. -->
