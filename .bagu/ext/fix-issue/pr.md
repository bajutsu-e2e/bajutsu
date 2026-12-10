The fix carries no roadmap item, so:

- Touch no file under `roadmaps/`, and change no `Status`.
- The title is a plain scoped subject with no `[BE-NNNN]` prefix. The title check reads a roadmap
  id from the branch name, so a `be-NNNN` segment in the topic would demand a prefix this fix has
  no id to supply: keep `be-` out of the topic name from step 4 on.
- `Closes #<N>` closes the loop here, in place of the `Implementing PR` row a roadmap item records.
