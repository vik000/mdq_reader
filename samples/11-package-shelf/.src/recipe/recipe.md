# {{document.title}}

A weeknight stew by {{document.author}}, scaled for **{{servings}}** people. Type another number in the
**Data** panel (`D`) and press Apply: every quantity below changes.

![A pot of stew](assets/pot.svg)

## Ingredients

```calc
scale = servings / base_servings
beans_needed = beans * scale
stock_needed = stock * scale
stock_litres = stock_needed to L
tomatoes_needed = tomatoes * scale
tomatoes_kg = tomatoes_needed to kg
```

| Ingredient | Amount |
|---|---:|
| Cooked white beans | {{calc.beans_needed}} |
| Vegetable stock | {{calc.stock_needed}} ({{calc.stock_litres}}) |
| Chopped tomatoes | {{calc.tomatoes_kg}} |
| Smoked paprika | 2 teaspoons |

## Method

1. Soften an onion and two cloves of garlic in olive oil.
2. Add the paprika, then the tomatoes and the stock.
3. Add the beans and simmer for {{simmer}}.
4. Season, and finish with a squeeze of lemon.

- [x] Beans soaked overnight
- [ ] Bread bought

![[parts/notes.md#Storage]]

More in the [cook's notes](parts/notes.md).
