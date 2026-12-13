# {{document.title}} for {{client}}

Prepared by {{document.author}}. Change the client or the discount in the **Data** panel (`D`), and the
valuation date to see the conversion use another rate.

```calc
design = day_rate * design_days
build = day_rate * build_days
subtotal = design + build
off = subtotal * discount / 100
net = subtotal - off
total = net * (100 + vat) / 100
in_usd = total to USD
in_gbp = total to GBP
hosting_year = hosting * 12
```

| Item | Amount |
|---|---:|
| Design ({{design_days}} days) | {{calc.design}} |
| Build ({{build_days}} days) | {{calc.build}} |
| Discount ({{discount}} %) | -{{calc.off}} |
| **Total incl. VAT** | **{{calc.total}}** |
| in US dollars | {{calc.in_usd}} |
| in pounds | {{calc.in_gbp}} |

Hosting is {{hosting}} a month, {{calc.hosting_year}} a year, billed separately.
