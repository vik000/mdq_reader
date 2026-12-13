# {{document.title}}

A field guide in one file. Press **Plain** (`P`) to see the fallbacks, **Source** (`S`) for what was written.

[[toc]]

## Before you go

> [!NOTE]
> The route is {{distance}} long with {{climb}} of climbing.

> [!TIP]
> Start ==early==: the car park fills by ten.

> [!WARNING]
> The path is closed after heavy rain.

```calc
hours = distance / pace to h
climb_km = climb to km
```

At {{pace}} it takes about {{calc.hours}}, climbing {{calc.climb_km}} in all.

## Route

```mermaid
graph LR
  A[Car park] --> B(Lighthouse)
  B --> C{Tide out?}
  C -->|yes| D[Beach path]
  C -->|no| E[Cliff path]
  D --> F[Cafe]
  E --> F
```

```mermaid
pie title Time on each surface
  "Cliff path" : 55
  "Beach" : 25
  "Road" : 20
```

## The steepest bit

The slope of the last climb, rising $h$ metres over a horizontal $d$:

$$
\theta = \arctan\left(\frac{h}{d}\right), \qquad \text{grade} = 100 \cdot \frac{h}{d}\,\%
$$

With $h = 60$ and $d = 400$ that is a grade of $15\%$.

## What to bring

:::columns
::::column
### Always

- Water
- Waterproof
- Phone
::::
::::column
### In {{season}}

- Binoculars for the puffins[^puffins]
- Sun cream
::::
:::

:::details {title="If you get lost"}
Keep the sea on your left and you will reach the cafe.
:::

:::if {var="season" equals="spring"}
> [!IMPORTANT]
> Nesting season: keep dogs on a lead.
:::

[^puffins]: Puffins nest on the cliffs from April to July.
