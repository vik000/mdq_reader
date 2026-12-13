# Kitchen sink

Everything plain Markdown can do, with no MDQ features at all.

## Second level

### Third level

#### Fourth level

##### Fifth level

###### Sixth level

## Text

Plain, *italic*, **bold**, ***both***, ~~struck~~, `inline code`, and a line
break made with two spaces  
here. Entities: &copy; &amp; &lt;tag&gt; &mdash; and escaped \*stars\*.

Unicode: naïve café, Straße, Ελληνικά, 日本語, emoji 🚀🌊.

Right to left: مرحبا بالعالم — שלום עולם.

## Lists

1. First
2. Second
   - nested bullet
   - another
     1. deeper numbered
     2. and another
3. Third

- [x] done task
- [ ] open task

Term list written as bullets:

- **Root**: the folder a document may read from
- **Package**: one `.mdq` ZIP holding a whole page

## Quotes

> A quote.
>
> > A quote inside a quote.

## Code

```python
def greet(name: str) -> str:
    return f"Hello, {name}"
```

```rust
fn greet(name: &str) -> String {
    format!("Hello, {name}")
}
```

```json
{"key": "value", "list": [1, 2, 3]}
```

```
A fence with no language, and a very long line that should scroll sideways inside its box rather than make the whole page wider than the window.
```

    Indented code block.

## Tables

| Left | Centre | Right |
|:---|:---:|---:|
| a | b | 1 |
| longer text here | `code` | 1 234.50 |
| **bold** | [link](#tables) | -7 |

A wide table:

| Col 1 | Col 2 | Col 3 | Col 4 | Col 5 | Col 6 | Col 7 | Col 8 | Col 9 | Col 10 | Col 11 | Col 12 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| alpha | bravo | charlie | delta | echo | foxtrot | golf | hotel | india | juliett | kilo | lima |

## Images

![Three bars](images/chart.svg)

![A missing image](images/missing.png)

## Rules

Above the line.

---

Below the line.

## Raw HTML

<details><summary>Raw HTML details</summary>Allowed HTML stays; anything unsafe is removed.</details>

<b onclick="alert('x')">Bold, with its onclick removed.</b>
