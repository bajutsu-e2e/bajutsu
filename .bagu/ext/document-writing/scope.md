- **Roadmap items are argued prose.** Every BE roadmap item (`roadmaps/BE-*/*.md` and its `*-ja.md`
  mirror) makes a case the reader must be able to follow, and all of this skill applies to it, in
  both languages. Its H2 headings are fixed in set and order by
  [`roadmaps/README.md`](../../../roadmaps/README.md) and checked by `make lint-roadmap`.
- **Every mention of an item is a link.** Write `[BE-NNNN](<relative path>)`, never a bare id, in
  prose and headings. `make lint-be-refs ARGS="--fix"` links the bare ones.
