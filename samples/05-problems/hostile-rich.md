# Hostile rich content

Nothing on this page may run, open a dialog or fetch anything.

Maths with untrusted commands: $\href{javascript:alert(1)}{click me}$ and $\includegraphics{http://example.com/x.png}$.

A macro bomb: $\def\a{\a\a}\a$

```mermaid
%%{init: {"securityLevel": "loose", "themeCSS": "* { background: url(http://example.com/css.png) }"}}%%
graph TD
  A["<img src=http://example.com/label.png onerror=alert(2)>"] --> B["<script>alert(3)</script>"]
  click A href "javascript:alert(4)"
```

```mermaid
this is not a diagram
```

<div class="mdq-callout mdq-callout-note" onclick="alert(5)">Raw HTML may borrow a class, never a handler.</div>
