- **Roadmap items keep a fixed shape.** The H2 headings of a BE item (`roadmaps/BE-*/*.md` and its
  `*-ja.md` mirror) are fixed in set and order by [`roadmaps/README.md`](../../../roadmaps/README.md)
  and checked by `make check`.
- **Every mention of an item is a link.** Write `[BE-NNNN](<relative path>)`, never a bare id, in
  prose and headings. `make lint-be-refs ARGS="--fix"` links the bare ones.
