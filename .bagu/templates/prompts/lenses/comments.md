## Comments lens: drift between text and code

- **Comment and docstring drift.** A comment, docstring, or message that contradicts the code it
  describes, contradicts another part of the same file or PR, or calls something pending that the
  diff itself just resolved.
- **A body that is only a docstring.** An interface or abstract method whose body is only a
  docstring while its signature promises a value: it reads as a concrete method that silently
  returns nothing.
- **Documentation left behind.** The PR changes what a command, an option, a config key, or an
  output does, and the page that states that behavior still states the old one. Name the page and
  the stale sentence.
- **A statement the code contradicts.** A documented default, key name, or limit that differs
  from the implementation in the same repository state.
- **Comments that narrate.** A comment that records the change that produced the code, or history
  rather than the current reason, is drift waiting to happen; suggest the one line of *why* that
  should replace it.
