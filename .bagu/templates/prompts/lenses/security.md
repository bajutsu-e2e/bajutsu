## Security lens: what pattern rules cannot follow

Linters match fixed shapes (a hardcoded secret, an unsafe loader, a shell-enabled subprocess) and
the gate already blocks on them. What they cannot follow is data flow and semantics:

- **Untrusted input reaching a sink.** Trace a value that originates outside the process (an HTTP
  request, a file the user supplies, an environment value, a filename, a webhook payload) into a
  file path, a subprocess argument, a query, a rendered response, or a template. Flag path
  traversal, argument injection, and untrusted text reflected back unescaped.
- **Missing authorization or information disclosure** on a network surface: a state-changing or
  file-reading endpoint with no check, or a response that leaks absolute paths, tokens, or raw
  internal errors.
- **Unsafe deserialization or dynamic execution** driven by untrusted data: `pickle`, `eval`,
  `exec`, dynamic import, or their equivalents in other languages.
- **Unescaped structured-data interpolation.** String concatenation that builds YAML, JSON, HTML,
  SQL, or shell text from a variable without escaping, so a value holding a quote or a delimiter
  silently produces invalid or hostile output.
- **CI and automation.** A workflow that checks out untrusted code in a privileged context, a
  secret reachable from a step that runs PR-authored code, or a token with more scope than its
  step needs.
