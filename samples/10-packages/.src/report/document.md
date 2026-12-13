# {{document.title}}

Prepared by {{document.author}}. This whole report is **one file**, `report.mdq`: a ZIP package holding this
document, two sections, a data file and an image. The reader opens it in place: nothing is extracted to disk.

![Takings by month](assets/takings.svg)

## Summary

```calc
revenue = covers_per_day * average_ticket * open_days
costs = 61200 EUR
margin = revenue - costs
margin_rate = margin / revenue
```

Revenue was {{calc.revenue}} against costs of {{calc.costs}}, a margin of {{calc.margin}}.

## Read on

- [Costs](sections/costs.md): where the money went
- [Team](sections/team.md#who-was-on-shift): who was on shift
- The raw figures: [months.yaml](data/months.yaml)
- The package's [manifest](manifest.yaml)
